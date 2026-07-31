from __future__ import annotations

import argparse
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from maixcam_recorder import __version__
from maixcam_recorder.config import AppConfig, ConfigStore, StateStore
from maixcam_recorder.controller import RecorderController
from maixcam_recorder.discovery import DeviceDiscovery, list_network_interfaces
from maixcam_recorder.gui import MainWindow
from maixcam_recorder.logging_setup import setup_logging
from maixcam_recorder.media import MediaTools
from maixcam_recorder.platform_utils import (
    SingleInstance,
    app_root,
    set_windows_dpi_awareness,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MaixCAM automatic discovery, preview, and recorder"
    )
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="print network/media diagnostics and perform one discovery scan",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="use an alternative config.json path",
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser.parse_args(argv)


def _load_config(store: ConfigStore) -> AppConfig:
    try:
        return store.load()
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"无法读取配置文件 {store.path}：{exc}") from exc


def run_diagnostics(root: Path, config: AppConfig) -> int:
    print(f"MaixCAM AutoRecorder {__version__}")
    print(f"Application root: {root}")
    tools = MediaTools.locate(root)
    print(f"FFmpeg: {tools.ffmpeg or 'NOT FOUND'}")
    print(f"FFplay: {tools.ffplay or 'NOT FOUND'}")

    interfaces = list_network_interfaces()
    if not interfaces:
        print("Network interfaces: NONE")
        return 2
    print("Network interfaces:")
    for interface in interfaces:
        print(
            f"  - {interface.name}: {interface.address}/"
            f"{interface.prefix_length}, gateway={interface.gateway or '-'}, "
            f"score={interface.score}"
        )

    scanner = DeviceDiscovery(
        port=config.stream_port,
        path=config.stream_path,
        connect_timeout=config.connect_timeout_seconds,
        probe_timeout=config.probe_timeout_seconds,
        workers=config.scan_workers,
        max_hosts=config.max_scan_hosts,
    )
    stop = threading.Event()
    print("Scanning for MaixCAM...")
    result = scanner.discover(
        interfaces,
        manual_ip=config.manual_ip,
        stop_event=stop,
        status_callback=lambda message: print("  " + message),
    )
    if result is None:
        print("Result: MaixCAM not found")
        return 3
    print(f"Result: {result.stream_url}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root_path = app_root()
    config_path = args.config or (root_path / "config.json")
    if not config_path.is_absolute():
        config_path = root_path / config_path
    config_store = ConfigStore(config_path)
    try:
        config = _load_config(config_store)
    except RuntimeError as exc:
        if args.diagnose:
            print(exc, file=sys.stderr)
        else:
            try:
                messagebox.showerror("配置错误", str(exc))
            except tk.TclError:
                print(exc, file=sys.stderr)
        return 1

    if args.diagnose:
        return run_diagnostics(root_path, config)

    set_windows_dpi_awareness()
    single_instance = SingleInstance(
        root_path / ".instance.lock",
        "Local\\MaixCAM_AutoRecorder_2026",
    )
    if not single_instance.acquire():
        try:
            messagebox.showinfo("程序已在运行", "MaixCAM 自动图传录像已经启动。")
        except tk.TclError:
            pass
        return 0

    logger = setup_logging(root_path / "logs")
    event_queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
    controller = RecorderController(
        root=root_path,
        config=config,
        state_store=StateStore(root_path / "state.json"),
        logger=logger,
        log_callback=lambda level, message: event_queue.put((level, message)),
    )

    try:
        root = tk.Tk()
        MainWindow(
            root=root,
            controller=controller,
            config_store=config_store,
            log_queue=event_queue,
        )
        controller.start()
        root.mainloop()
    except tk.TclError as exc:
        logger.exception("Tkinter failed")
        print(f"无法启动图形界面：{exc}", file=sys.stderr)
        return 1
    finally:
        controller.stop(wait=True, timeout=25.0)
        single_instance.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
