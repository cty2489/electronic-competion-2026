from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional


def app_root() -> Path:
    """Return the portable application root beside the executable/main.py."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def subprocess_options(
    *,
    hide_console: bool = True,
    allow_gui_window: bool = False,
) -> dict[str, Any]:
    """Build Windows child-process options without hiding an intended GUI.

    FFmpeg and PowerShell should stay completely hidden. FFplay creates its
    own SDL video window, so visible GUI children must not receive any Windows
    console/window hiding flags.
    """
    options: dict[str, Any] = {}
    if os.name == "nt" and hide_console and not allow_gui_window:
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        options["startupinfo"] = startupinfo
    return options


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def format_bytes(value: Optional[int]) -> str:
    if value is None:
        return "--"
    size = float(value)
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if abs(size) < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def existing_parent(path: Path) -> Optional[Path]:
    candidate = path.expanduser()
    while not candidate.exists():
        parent = candidate.parent
        if parent == candidate:
            return None
        candidate = parent
    return candidate


def disk_free_bytes(path: Path) -> Optional[int]:
    parent = existing_parent(path)
    if parent is None:
        return None
    try:
        return int(shutil.disk_usage(parent).free)
    except OSError:
        return None


def open_in_file_manager(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def set_windows_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class SingleInstance:
    """Best-effort one-process guard for the portable application."""

    def __init__(self, lock_path: Path, windows_name: str) -> None:
        self.lock_path = lock_path
        self.windows_name = windows_name
        self._handle: Any = None
        self._file: Any = None

    def acquire(self) -> bool:
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            create_mutex = kernel32.CreateMutexW
            create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            create_mutex.restype = ctypes.c_void_p
            self._handle = create_mutex(None, False, self.windows_name)
            if not self._handle:
                return False
            if ctypes.get_last_error() == 183:
                close_handle = kernel32.CloseHandle
                close_handle.argtypes = [ctypes.c_void_p]
                close_handle.restype = ctypes.c_bool
                close_handle(self._handle)
                self._handle = None
                return False
            return True

        try:
            import fcntl
        except ImportError:
            return self._acquire_socket_fallback()

        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.lock_path.open("a+")
            fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if self._file is not None:
                self._file.close()
                self._file = None
            return False

    def _acquire_socket_fallback(self) -> bool:
        sock: Optional[socket.socket] = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 43981))
            sock.listen(1)
            self._handle = sock
            return True
        except OSError:
            if sock is not None:
                sock.close()
            return False

    def release(self) -> None:
        if os.name == "nt" and self._handle is not None:
            try:
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                close_handle = kernel32.CloseHandle
                close_handle.argtypes = [ctypes.c_void_p]
                close_handle.restype = ctypes.c_bool
                close_handle(self._handle)
            except Exception:
                pass
            self._handle = None
        elif isinstance(self._handle, socket.socket):
            self._handle.close()
            self._handle = None

        if self._file is not None:
            try:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
            except (ImportError, OSError):
                pass
            self._file.close()
            self._file = None

    def __enter__(self) -> "SingleInstance":
        if not self.acquire():
            raise RuntimeError("another instance is already running")
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
