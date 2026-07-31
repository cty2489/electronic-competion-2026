from __future__ import annotations

import queue
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from . import __version__
from .config import AppConfig, ConfigStore
from .controller import RecorderController, RuntimeSnapshot
from .platform_utils import format_bytes, open_in_file_manager


_STATE_COLORS = {
    "RECORDING": "#177245",
    "CONNECTED": "#1f6aa5",
    "SCANNING": "#9a6700",
    "RECONNECTING": "#9a6700",
    "WAITING_NETWORK": "#9a6700",
    "NOT_FOUND": "#9a6700",
    "PAUSED": "#6b5b00",
    "LOW_DISK": "#b42318",
    "STORAGE_ERROR": "#b42318",
    "RECORD_ERROR": "#b42318",
    "MISSING_MEDIA": "#b42318",
    "ERROR": "#b42318",
    "STOPPED": "#555555",
}


def _format_duration(seconds: int) -> str:
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class SettingsDialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Misc,
        config: AppConfig,
        on_save: Callable[[AppConfig], bool],
    ) -> None:
        super().__init__(parent)
        self.title("设置")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.on_save = on_save

        self.recording_dir = tk.StringVar(value=config.recording_dir)
        self.segment_minutes = tk.StringVar(value=str(config.segment_minutes))
        self.output_fps = tk.StringVar(value=str(config.output_fps))
        self.min_free_gb = tk.StringVar(value=str(config.min_free_gb))
        self.manual_ip = tk.StringVar(value=config.manual_ip)
        self.auto_preview = tk.BooleanVar(value=config.auto_open_preview)
        self._base_config = config

        frame = ttk.Frame(self, padding=16)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="录像保存目录").grid(
            row=0, column=0, sticky="w", pady=5
        )
        ttk.Entry(frame, textvariable=self.recording_dir, width=48).grid(
            row=0, column=1, sticky="ew", padx=(10, 6), pady=5
        )
        ttk.Button(frame, text="选择…", command=self._browse).grid(
            row=0, column=2, pady=5
        )
        ttk.Label(
            frame,
            text="留空时：Windows 优先使用 D:\\MaixCAM_Record，否则使用“视频”目录。",
            foreground="#666666",
        ).grid(row=1, column=1, columnspan=2, sticky="w", pady=(0, 8))

        ttk.Label(frame, text="每段时长（分钟）").grid(
            row=2, column=0, sticky="w", pady=5
        )
        ttk.Entry(frame, textvariable=self.segment_minutes, width=12).grid(
            row=2, column=1, sticky="w", padx=(10, 0), pady=5
        )

        ttk.Label(frame, text="录像帧率（fps）").grid(
            row=3, column=0, sticky="w", pady=5
        )
        ttk.Entry(frame, textvariable=self.output_fps, width=12).grid(
            row=3, column=1, sticky="w", padx=(10, 0), pady=5
        )

        ttk.Label(frame, text="最低剩余空间（GB）").grid(
            row=4, column=0, sticky="w", pady=5
        )
        ttk.Entry(frame, textvariable=self.min_free_gb, width=12).grid(
            row=4, column=1, sticky="w", padx=(10, 0), pady=5
        )

        ttk.Label(frame, text="备用手动 IP").grid(
            row=5, column=0, sticky="w", pady=5
        )
        ttk.Entry(frame, textvariable=self.manual_ip, width=20).grid(
            row=5, column=1, sticky="w", padx=(10, 0), pady=5
        )
        ttk.Label(
            frame,
            text="通常留空；自动扫描失败时才填写。",
            foreground="#666666",
        ).grid(row=6, column=1, columnspan=2, sticky="w", pady=(0, 8))

        ttk.Checkbutton(
            frame,
            text="连接后自动打开实时预览",
            variable=self.auto_preview,
        ).grid(row=7, column=1, columnspan=2, sticky="w", pady=5)

        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="取消", command=self.destroy).pack(
            side="right", padx=(8, 0)
        )
        ttk.Button(buttons, text="保存", command=self._save).pack(side="right")

        self.bind("<Escape>", lambda _: self.destroy())
        self.bind("<Return>", lambda _: self._save())
        self.wait_visibility()
        self.focus_set()

    def _browse(self) -> None:
        initial = self.recording_dir.get().strip() or str(Path.home())
        selected = filedialog.askdirectory(parent=self, initialdir=initial)
        if selected:
            self.recording_dir.set(selected)

    def _save(self) -> None:
        try:
            updated = replace(
                self._base_config,
                recording_dir=self.recording_dir.get().strip(),
                segment_minutes=int(self.segment_minutes.get().strip()),
                output_fps=int(self.output_fps.get().strip()),
                min_free_gb=float(self.min_free_gb.get().strip()),
                manual_ip=self.manual_ip.get().strip(),
                auto_open_preview=bool(self.auto_preview.get()),
            )
            updated.validate()
        except (ValueError, TypeError) as exc:
            messagebox.showerror("设置无效", str(exc), parent=self)
            return
        if not self.on_save(updated):
            return
        self.destroy()


class MainWindow:
    def __init__(
        self,
        *,
        root: tk.Tk,
        controller: RecorderController,
        config_store: ConfigStore,
        log_queue: "queue.Queue[tuple[str, str]]",
    ) -> None:
        self.root = root
        self.controller = controller
        self.config_store = config_store
        self.log_queue = log_queue
        self._closing = False
        self._last_snapshot: Optional[RuntimeSnapshot] = None

        root.title(f"MaixCAM 自动图传录像 v{__version__}")
        root.geometry("760x560")
        root.minsize(700, 500)
        root.protocol("WM_DELETE_WINDOW", self._request_close)

        self.status_var = tk.StringVar(value="正在启动")
        self.interface_var = tk.StringVar(value="--")
        self.ip_var = tk.StringVar(value="--")
        self.session_var = tk.StringVar(value="--")
        self.preview_var = tk.StringVar(value="未打开")
        self.elapsed_var = tk.StringVar(value="00:00:00")
        self.disk_var = tk.StringVar(value="--")
        self.save_dir_var = tk.StringVar(value="--")

        self._build_ui()
        self._refresh()

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(3, weight=1)

        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(
            header,
            text=f"MaixCAM 自动图传录像 v{__version__}",
            font=("TkDefaultFont", 17, "bold"),
        ).pack(side="left")
        ttk.Label(
            header,
            text="自动发现 IP · 实时预览 · 5 分钟分段",
            foreground="#666666",
        ).pack(side="right")

        status_card = ttk.LabelFrame(outer, text="运行状态", padding=12)
        status_card.grid(row=1, column=0, sticky="ew", pady=(14, 10))
        status_card.columnconfigure(1, weight=1)
        self.status_label = tk.Label(
            status_card,
            textvariable=self.status_var,
            anchor="w",
            font=("TkDefaultFont", 13, "bold"),
            fg="#1f6aa5",
        )
        self.status_label.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 10))

        fields = (
            ("网络接口", self.interface_var),
            ("设备 IP", self.ip_var),
            ("预览状态", self.preview_var),
            ("当前会话", self.session_var),
            ("录像时长", self.elapsed_var),
            ("磁盘剩余", self.disk_var),
            ("保存位置", self.save_dir_var),
        )
        for row, (label, variable) in enumerate(fields, start=1):
            ttk.Label(status_card, text=label, width=10).grid(
                row=row, column=0, sticky="nw", pady=3
            )
            ttk.Label(status_card, textvariable=variable).grid(
                row=row, column=1, columnspan=3, sticky="nw", pady=3
            )

        buttons = ttk.Frame(outer)
        buttons.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.record_button = ttk.Button(
            buttons, text="暂停录像", command=self._toggle_recording
        )
        self.record_button.pack(side="left")
        self.preview_button = ttk.Button(
            buttons, text="打开/重新打开预览", command=self.controller.request_preview
        )
        self.preview_button.pack(side="left", padx=(8, 0))
        ttk.Button(
            buttons, text="打开录像目录", command=self._open_recording_dir
        ).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="设置", command=self._open_settings).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(buttons, text="退出", command=self._request_close).pack(
            side="right"
        )

        log_frame = ttk.LabelFrame(outer, text="事件日志", padding=8)
        log_frame.grid(row=3, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_frame,
            height=10,
            wrap="word",
            state="disabled",
            font=("TkFixedFont", 10),
        )
        scrollbar = ttk.Scrollbar(
            log_frame, orient="vertical", command=self.log_text.yview
        )
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        ttk.Label(
            outer,
            text="关闭预览窗口不会停止录像；关闭本程序时会安全结束当前 MP4。",
            foreground="#666666",
        ).grid(row=4, column=0, sticky="w", pady=(10, 0))

    def _refresh(self) -> None:
        self._drain_logs()
        snapshot = self.controller.snapshot()
        self._last_snapshot = snapshot
        self.status_var.set(snapshot.status)
        self.interface_var.set(snapshot.network_interface)
        self.ip_var.set(snapshot.device_ip)
        self.session_var.set(snapshot.session_dir)
        self.preview_var.set(snapshot.preview_status)
        self.elapsed_var.set(_format_duration(snapshot.elapsed_seconds))
        self.disk_var.set(format_bytes(snapshot.disk_free_bytes))
        self.save_dir_var.set(
            str(self.controller.get_config().resolved_recording_dir())
        )
        self.status_label.configure(
            fg=_STATE_COLORS.get(snapshot.state, "#1f6aa5")
        )
        self.record_button.configure(
            text="暂停录像" if snapshot.recording_enabled else "恢复录像"
        )
        if self._closing:
            if not self.controller.is_alive:
                self.root.destroy()
                return
            self.status_var.set("正在安全结束录像，请稍候…")
        self.root.after(300, self._refresh)

    def _drain_logs(self) -> None:
        messages: list[tuple[str, str]] = []
        while True:
            try:
                messages.append(self.log_queue.get_nowait())
            except queue.Empty:
                break
        if not messages:
            return
        self.log_text.configure(state="normal")
        for level, message in messages:
            prefix = {
                "warning": "[警告] ",
                "error": "[错误] ",
            }.get(level, "")
            self.log_text.insert("end", prefix + message + "\n")
        line_count = int(self.log_text.index("end-1c").split(".")[0])
        if line_count > 250:
            self.log_text.delete("1.0", f"{line_count - 200}.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _toggle_recording(self) -> None:
        snapshot = self.controller.snapshot()
        self.controller.set_recording_enabled(not snapshot.recording_enabled)

    def _open_recording_dir(self) -> None:
        path = self.controller.get_config().resolved_recording_dir()
        try:
            open_in_file_manager(path)
        except OSError as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=self.root)

    def _open_settings(self) -> None:
        if self._closing:
            return

        def save(config: AppConfig) -> bool:
            try:
                self.config_store.save(config)
                self.controller.update_config(config)
            except (OSError, ValueError, TypeError) as exc:
                messagebox.showerror("保存失败", str(exc), parent=self.root)
                return False
            return True

        SettingsDialog(self.root, self.controller.get_config(), save)

    def _request_close(self) -> None:
        if self._closing:
            return
        if not messagebox.askyesno(
            "退出程序",
            "退出会安全结束当前录像分段，并关闭预览窗口。确定退出吗？",
            parent=self.root,
        ):
            return
        self._closing = True
        self.record_button.configure(state="disabled")
        self.preview_button.configure(state="disabled")
        self.controller.stop(wait=False)
