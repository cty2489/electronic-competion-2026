from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .config import AppConfig, StateStore
from .discovery import (
    DeviceDiscovery,
    DiscoveryResult,
    list_network_interfaces,
    verify_stream,
)
from .media import (
    PREVIEW_RELAY_INPUT_URL,
    MediaTools,
    PreviewProcess,
    RecorderProcess,
)
from .platform_utils import atomic_write_json, disk_free_bytes


LogCallback = Callable[[str, str], None]


@dataclass(frozen=True)
class RuntimeSnapshot:
    state: str = "STARTING"
    status: str = "正在启动"
    network_interface: str = "--"
    device_ip: str = "--"
    stream_url: str = "--"
    session_dir: str = "--"
    recording_active: bool = False
    recording_enabled: bool = True
    preview_active: bool = False
    preview_status: str = "未打开"
    elapsed_seconds: int = 0
    disk_free_bytes: Optional[int] = None
    last_error: str = ""
    ffmpeg_path: str = "--"
    ffplay_path: str = "--"


def create_session_directory(base_dir: Path, now: datetime) -> Path:
    date_dir = base_dir / now.strftime("%Y-%m-%d")
    date_dir.mkdir(parents=True, exist_ok=True)
    stem = "Session_" + now.strftime("%H%M%S")
    candidate = date_dir / stem
    suffix = 1
    while candidate.exists():
        candidate = date_dir / f"{stem}_{suffix:02d}"
        suffix += 1
    candidate.mkdir(parents=False)
    return candidate


class RecorderController:
    def __init__(
        self,
        *,
        root: Path,
        config: AppConfig,
        state_store: StateStore,
        logger: logging.Logger,
        log_callback: Optional[LogCallback] = None,
    ) -> None:
        self.root = root
        self.state_store = state_store
        self.logger = logger
        self.log_callback = log_callback

        self._config = config
        self._config_lock = threading.Lock()
        self._snapshot = RuntimeSnapshot()
        self._snapshot_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._recording_enabled = threading.Event()
        self._recording_enabled.set()
        self._preview_request = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._recording_started_at = 0.0
        self._recording_storage_path: Optional[Path] = None

        self._recorder: Optional[RecorderProcess] = None
        self._preview: Optional[PreviewProcess] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run,
            name="recorder-controller",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, wait: bool = False, timeout: float = 15.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=timeout)

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def snapshot(self) -> RuntimeSnapshot:
        with self._snapshot_lock:
            snapshot = self._snapshot
        if snapshot.recording_active and self._recording_started_at:
            snapshot = replace(
                snapshot,
                elapsed_seconds=max(
                    0, int(time.monotonic() - self._recording_started_at)
                ),
            )
        return snapshot

    def get_config(self) -> AppConfig:
        with self._config_lock:
            return self._config

    def update_config(self, config: AppConfig) -> None:
        config.validate()
        with self._config_lock:
            self._config = config
        self._wake_event.set()
        self._log("设置已保存；正在录像的分段保持原配置，下次会话应用新配置")

    def set_recording_enabled(self, enabled: bool) -> None:
        if enabled:
            self._recording_enabled.set()
            self._log("已请求恢复录像")
        else:
            self._recording_enabled.clear()
            self._log("已请求暂停录像")
        self._set_snapshot(recording_enabled=enabled)
        self._wake_event.set()

    def request_preview(self) -> None:
        self._preview_request.set()
        self._wake_event.set()
        self._log("已请求打开实时预览")

    def _set_snapshot(self, **changes: object) -> None:
        with self._snapshot_lock:
            self._snapshot = replace(self._snapshot, **changes)

    def _log(self, message: str, level: str = "info") -> None:
        log_method = getattr(self.logger, level, self.logger.info)
        log_method(message)
        if self.log_callback is not None:
            try:
                self.log_callback(level, message)
            except Exception:
                self.logger.exception("GUI log callback failed")

    def _wait(self, seconds: float) -> bool:
        self._wake_event.wait(max(0.0, seconds))
        self._wake_event.clear()
        return not self._stop_event.is_set()

    def _run(self) -> None:
        self._log("MaixCAM 自动图传录像程序启动")
        failed = False
        try:
            while not self._stop_event.is_set():
                config = self.get_config()
                tools = MediaTools.locate(self.root)
                self._set_snapshot(
                    ffmpeg_path=str(tools.ffmpeg) if tools.ffmpeg else "未找到",
                    ffplay_path=str(tools.ffplay) if tools.ffplay else "未找到",
                    recording_enabled=self._recording_enabled.is_set(),
                )
                if tools.ffmpeg is None:
                    self._set_snapshot(
                        state="MISSING_MEDIA",
                        status="未找到 FFmpeg，请运行 Windows 构建/准备脚本",
                        recording_active=False,
                        preview_active=False,
                        preview_status="不可用：缺少 FFplay/FFmpeg 工具",
                        last_error="缺少 ffmpeg.exe",
                    )
                    if not self._wait(3.0):
                        break
                    continue

                interfaces = list_network_interfaces()
                if not interfaces:
                    self._set_snapshot(
                        state="WAITING_NETWORK",
                        status="等待网络：请让电脑连接手机热点",
                        network_interface="--",
                        device_ip="--",
                        stream_url="--",
                        recording_active=False,
                        preview_active=False,
                        preview_status="等待网络和图传",
                    )
                    if not self._wait(config.scan_interval_seconds):
                        break
                    continue

                scanner = DeviceDiscovery(
                    port=config.stream_port,
                    path=config.stream_path,
                    connect_timeout=config.connect_timeout_seconds,
                    probe_timeout=config.probe_timeout_seconds,
                    workers=config.scan_workers,
                    max_hosts=config.max_scan_hosts,
                )
                last_ip = self.state_store.load_last_ip()

                def on_scan_status(message: str) -> None:
                    self._set_snapshot(
                        state="SCANNING",
                        status=message,
                        recording_active=False,
                        preview_active=False,
                        preview_status="等待发现设备",
                    )

                result = scanner.discover(
                    interfaces,
                    manual_ip=config.manual_ip,
                    last_ip=last_ip,
                    stop_event=self._stop_event,
                    status_callback=on_scan_status,
                )
                if self._stop_event.is_set():
                    break
                if result is None:
                    names = "、".join(
                        f"{item.name} {item.address}" for item in interfaces[:3]
                    )
                    self._set_snapshot(
                        state="NOT_FOUND",
                        status=f"未发现 MaixCAM，{config.scan_interval_seconds:g} 秒后重试",
                        network_interface=names or "--",
                        device_ip="--",
                        stream_url="--",
                    )
                    if not self._wait(config.scan_interval_seconds):
                        break
                    continue

                try:
                    self.state_store.save_last_ip(result.address)
                except OSError as exc:
                    self._log(f"无法保存上次设备地址：{exc}", "warning")
                self._log(
                    f"已发现 MaixCAM：{result.address}，接口："
                    f"{result.interface.name} {result.interface.address}"
                )
                self._connected_loop(result, tools)
                if not self._stop_event.is_set():
                    self._set_snapshot(
                        state="RECONNECTING",
                        status="图传已断开，正在重新发现设备",
                        recording_active=False,
                        preview_active=False,
                        preview_status="图传已断开",
                    )
                    self._wait(1.0)
        except Exception as exc:
            failed = True
            self.logger.exception("controller crashed")
            self._log(f"控制程序异常：{exc}", "error")
            self._set_snapshot(
                state="ERROR",
                status="程序发生异常，请查看 logs/app.log",
                recording_active=False,
                preview_active=False,
                preview_status="程序异常，预览已停止",
                last_error=str(exc),
            )
        finally:
            self._stop_media()
            if failed:
                self._set_snapshot(
                    recording_active=False,
                    preview_active=False,
                    preview_status="已关闭",
                )
            else:
                self._set_snapshot(
                    state="STOPPED",
                    status="已停止",
                    recording_active=False,
                    preview_active=False,
                    preview_status="已关闭",
                )
                self._log("程序已停止")

    def _start_preview(
        self,
        tools: MediaTools,
        stream_url: str,
        config: AppConfig,
        *,
        force_restart: bool = False,
    ) -> bool:
        self._preview_request.clear()
        if self._preview is not None:
            same_source = (
                getattr(self._preview, "stream_url", stream_url) == stream_url
            )
            if self._preview.running and not force_restart and same_source:
                self._set_snapshot(
                    preview_active=True,
                    preview_status="正在运行（独立画面窗口）",
                )
                return True
            if self._preview.running:
                if force_restart:
                    self._log("正在强制重启实时预览窗口")
                else:
                    self._log("录像状态已变化，正在切换实时预览来源")
            self._preview.stop(graceful_timeout=1.0)
            self._preview = None
        if tools.ffplay is None:
            self._log("未找到 FFplay：录像可继续，但无法打开预览", "warning")
            self._set_snapshot(
                preview_active=False,
                preview_status="打开失败：缺少 ffplay.exe",
                last_error="缺少 ffplay.exe",
            )
            return False
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        preview = PreviewProcess(
            tools.ffplay,
            stream_url,
            config,
            self.root / "logs" / f"ffplay_{stamp}.log",
        )
        try:
            preview.start()
        except OSError as exc:
            self._log(f"启动 FFplay 失败：{exc}", "error")
            self._set_snapshot(
                preview_active=False,
                preview_status="打开失败，请查看事件日志",
                last_error=str(exc),
            )
            return False
        self._preview = preview
        self._set_snapshot(
            preview_active=True,
            preview_status="正在运行（独立画面窗口）",
        )
        source = "本机录像中继" if stream_url == PREVIEW_RELAY_INPUT_URL else "MaixCAM 直连"
        self._log(
            f"实时预览窗口已启动（{source}）；画面会显示在独立 FFplay 窗口中"
        )
        return True

    def _start_recorder(
        self,
        tools: MediaTools,
        stream_url: str,
        config: AppConfig,
    ) -> bool:
        assert tools.ffmpeg is not None
        base_dir = config.resolved_recording_dir(self.root)
        free = disk_free_bytes(base_dir)
        self._set_snapshot(disk_free_bytes=free)
        minimum = int(config.min_free_gb * 1024**3)
        if free is None:
            self._set_snapshot(
                state="STORAGE_ERROR",
                status=f"录像位置不可用：{base_dir}",
                last_error="录像磁盘不可用",
            )
            self._log(f"录像位置不可用：{base_dir}", "error")
            return False
        if free < minimum:
            self._set_snapshot(
                state="LOW_DISK",
                status=f"剩余空间低于 {config.min_free_gb:g} GB，录像已暂停",
                last_error="磁盘空间不足",
            )
            self._log("磁盘空间不足，暂不开始录像", "warning")
            return False

        try:
            session_dir = create_session_directory(base_dir, datetime.now())
        except OSError as exc:
            self._set_snapshot(
                state="STORAGE_ERROR",
                status=f"无法创建录像目录：{exc}",
                last_error=str(exc),
            )
            self._log(f"无法创建录像目录：{exc}", "error")
            return False

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        recorder = RecorderProcess(
            tools.ffmpeg,
            stream_url,
            session_dir,
            config,
            self.root / "logs" / f"ffmpeg_{stamp}.log",
        )
        try:
            recorder.start()
        except OSError as exc:
            self._set_snapshot(
                state="RECORD_ERROR",
                status=f"启动 FFmpeg 失败：{exc}",
                last_error=str(exc),
            )
            self._log(f"启动 FFmpeg 失败：{exc}", "error")
            try:
                session_dir.rmdir()
            except OSError:
                pass
            return False

        metadata = {
            "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "stream_url": stream_url,
            "segment_minutes": config.segment_minutes,
            "output_fps": config.output_fps,
        }
        try:
            atomic_write_json(session_dir / "session.json", metadata)
        except OSError as exc:
            self._log(f"无法写入会话信息：{exc}", "warning")

        self._recorder = recorder
        self._recording_started_at = time.monotonic()
        self._recording_storage_path = session_dir
        self._set_snapshot(
            session_dir=str(session_dir),
            recording_active=True,
            last_error="",
        )
        self._log(f"录像已开始：{session_dir}")
        return True

    def _connected_loop(
        self,
        result: DiscoveryResult,
        tools: MediaTools,
    ) -> None:
        self._set_snapshot(
            state="CONNECTED",
            status="已连接 MaixCAM",
            network_interface=(
                f"{result.interface.name} | 本机 {result.interface.address}"
            ),
            device_ip=result.address,
            stream_url=result.stream_url,
            recording_active=False,
            preview_active=False,
            preview_status="正在准备",
            last_error="",
        )
        config = self.get_config()
        auto_preview_pending = config.auto_open_preview
        retry_preview_on_quick_exit = False
        next_preview_attempt = 0.0
        next_record_attempt = 0.0
        next_disk_check = 0.0
        next_health_probe = time.monotonic() + 5.0

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                config = self.get_config()
                manual_preview_request = self._preview_request.is_set()
                wants_recording = self._recording_enabled.is_set()

                if self._recorder is not None:
                    return_code = self._recorder.poll()
                    if return_code is not None:
                        runtime = time.monotonic() - self._recorder.started_at
                        self._recorder.stop()
                        self._recorder = None
                        self._recording_started_at = 0.0
                        self._recording_storage_path = None
                        next_record_attempt = now + (
                            10.0 if runtime < 15.0 else 2.0
                        )
                        next_health_probe = now
                        self._set_snapshot(
                            state="RECORD_ERROR",
                            status=(
                                "FFmpeg 已退出，正在检查图传，随后自动重试录像"
                            ),
                            recording_active=False,
                            last_error=f"FFmpeg 退出码 {return_code}",
                        )
                        self._log(
                            f"FFmpeg 已退出（代码 {return_code}，运行 {runtime:.1f} 秒），"
                            "正在检查图传并自动重试录像",
                            "warning",
                        )
                    elif now >= next_disk_check:
                        storage_path = (
                            self._recording_storage_path
                            or config.resolved_recording_dir(self.root)
                        )
                        free = disk_free_bytes(storage_path)
                        self._set_snapshot(disk_free_bytes=free)
                        minimum = int(config.min_free_gb * 1024**3)
                        if free is None or free < minimum:
                            self._log(
                                "录像磁盘不可用或空间不足，正在安全结束当前分段",
                                "warning",
                            )
                            self._recorder.stop()
                            self._recorder = None
                            self._recording_started_at = 0.0
                            self._recording_storage_path = None
                            self._set_snapshot(
                                state="LOW_DISK",
                                status=(
                                    f"剩余空间低于 {config.min_free_gb:g} GB，"
                                    "录像已暂停，预览继续"
                                ),
                                recording_active=False,
                                last_error="磁盘空间不足或磁盘不可用",
                            )
                            next_record_attempt = now + 10.0
                            next_health_probe = now
                        next_disk_check = now + config.disk_check_seconds

                if self._preview is not None:
                    return_code = self._preview.poll()
                    if return_code is not None:
                        runtime = time.monotonic() - self._preview.started_at
                        log_path = self._preview.log_path
                        self._preview.stop()
                        self._preview = None
                        quick_exit = runtime < 5.0
                        if quick_exit and retry_preview_on_quick_exit:
                            next_preview_attempt = now + 3.0
                            self._set_snapshot(
                                preview_active=False,
                                preview_status="启动失败，3 秒后自动重试",
                                last_error=f"FFplay 退出码 {return_code}",
                            )
                            self._log(
                                f"FFplay 启动后 {runtime:.1f} 秒即退出（代码 "
                                f"{return_code}），3 秒后自动重试；日志：{log_path}",
                                "warning",
                            )
                        else:
                            retry_preview_on_quick_exit = False
                            self._set_snapshot(
                                preview_active=False,
                                preview_status="已关闭，可点击按钮重新打开",
                            )
                            self._log(
                                "预览窗口已关闭；如果录像仍在运行，录像不会停止"
                            )

                if not wants_recording and self._recorder is not None:
                    self._log("正在结束当前录像分段")
                    self._recorder.stop()
                    self._recorder = None
                    self._recording_started_at = 0.0
                    self._recording_storage_path = None
                    self._set_snapshot(recording_active=False)
                    next_health_probe = now

                if (
                    wants_recording
                    and self._recorder is None
                    and now >= next_record_attempt
                ):
                    if (
                        self._preview is not None
                        and self._preview.running
                        and getattr(
                            self._preview, "stream_url", result.stream_url
                        )
                        == result.stream_url
                    ):
                        self._log("恢复录像前先切断预览直连，避免占用第二个板端连接")
                        self._preview.stop(graceful_timeout=1.0)
                        self._preview = None
                        auto_preview_pending = True
                        self._set_snapshot(preview_active=False)
                    if not self._start_recorder(
                        tools, result.stream_url, config
                    ):
                        next_record_attempt = now + 10.0
                    else:
                        next_disk_check = now + config.disk_check_seconds

                recording_active = bool(
                    self._recorder is not None and self._recorder.running
                )
                desired_preview_url = (
                    PREVIEW_RELAY_INPUT_URL
                    if recording_active
                    else result.stream_url
                )
                if (
                    self._preview is not None
                    and self._preview.running
                    and getattr(
                        self._preview, "stream_url", desired_preview_url
                    )
                    != desired_preview_url
                ):
                    self._preview.stop(graceful_timeout=1.0)
                    self._preview = None
                    auto_preview_pending = True
                    self._set_snapshot(preview_active=False)

                retry_preview_now = (
                    retry_preview_on_quick_exit
                    and self._preview is None
                    and now >= next_preview_attempt
                )
                if auto_preview_pending or manual_preview_request or retry_preview_now:
                    auto_preview_pending = False
                    retry_preview_on_quick_exit = (
                        retry_preview_on_quick_exit
                        or manual_preview_request
                        or config.auto_open_preview
                    )
                    if not self._start_preview(
                        tools,
                        desired_preview_url,
                        config,
                        force_restart=manual_preview_request,
                    ):
                        next_preview_attempt = now + 3.0

                direct_preview_active = bool(
                    self._preview is not None
                    and self._preview.running
                    and getattr(
                        self._preview, "stream_url", result.stream_url
                    )
                    == result.stream_url
                )
                if (
                    self._recorder is None
                    and not direct_preview_active
                    and now >= next_health_probe
                ):
                    alive = verify_stream(
                        result.address,
                        config.stream_port,
                        config.stream_path,
                        config.probe_timeout_seconds,
                        result.interface.address,
                    )
                    if not alive:
                        self._log("图传健康检查失败，准备重新扫描", "warning")
                        return
                    next_health_probe = now + 10.0

                recording_active = bool(
                    self._recorder is not None and self._recorder.running
                )
                preview_active = bool(
                    self._preview is not None and self._preview.running
                )
                if recording_active and preview_active:
                    state, status = "RECORDING", "正在实时预览并分段录像"
                elif recording_active:
                    state, status = "RECORDING", "正在录像；预览窗口已关闭"
                elif not wants_recording and preview_active:
                    state, status = "PAUSED", "正在实时预览，录像已暂停"
                elif not wants_recording:
                    state, status = "PAUSED", "图传已连接，录像已暂停"
                elif self.snapshot().state in {
                    "LOW_DISK",
                    "STORAGE_ERROR",
                    "RECORD_ERROR",
                }:
                    state, status = self.snapshot().state, self.snapshot().status
                else:
                    state, status = "CONNECTED", "图传已连接，正在准备录像"

                self._set_snapshot(
                    state=state,
                    status=status,
                    recording_active=recording_active,
                    recording_enabled=wants_recording,
                    preview_active=preview_active,
                )
                if not self._wait(0.5):
                    break
        finally:
            self._stop_media()

    def _stop_media(self) -> None:
        if self._recorder is not None:
            self._log("正在安全结束 FFmpeg 录像")
            self._recorder.stop()
            self._recorder = None
        self._recording_storage_path = None
        if self._preview is not None:
            self._preview.stop(graceful_timeout=1.0)
            self._preview = None
        self._recording_started_at = 0.0
        self._set_snapshot(
            recording_active=False,
            preview_active=False,
            preview_status="已关闭",
        )
