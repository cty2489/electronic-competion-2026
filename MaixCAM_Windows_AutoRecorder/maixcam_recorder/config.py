from __future__ import annotations

import ipaddress
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .platform_utils import app_root, atomic_write_json, read_json


def _parse_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    raise ValueError(f"{field_name} 必须是 true 或 false")


@dataclass(frozen=True)
class AppConfig:
    stream_port: int = 8000
    stream_path: str = "/stream"
    manual_ip: str = ""
    recording_dir: str = ""
    segment_minutes: int = 5
    output_fps: int = 10
    preview_width: int = 960
    preview_height: int = 540
    auto_open_preview: bool = True
    scan_interval_seconds: float = 3.0
    connect_timeout_seconds: float = 0.4
    probe_timeout_seconds: float = 2.0
    scan_workers: int = 32
    max_scan_hosts: int = 512
    ffmpeg_io_timeout_seconds: float = 5.0
    disk_check_seconds: float = 30.0
    min_free_gb: float = 2.0

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> "AppConfig":
        known = {field: values.get(field, default) for field, default in asdict(cls()).items()}
        config = cls(
            stream_port=int(known["stream_port"]),
            stream_path=str(known["stream_path"]).strip(),
            manual_ip=str(known["manual_ip"]).strip(),
            recording_dir=str(known["recording_dir"]).strip(),
            segment_minutes=int(known["segment_minutes"]),
            output_fps=int(known["output_fps"]),
            preview_width=int(known["preview_width"]),
            preview_height=int(known["preview_height"]),
            auto_open_preview=_parse_bool(
                known["auto_open_preview"], "auto_open_preview"
            ),
            scan_interval_seconds=float(known["scan_interval_seconds"]),
            connect_timeout_seconds=float(known["connect_timeout_seconds"]),
            probe_timeout_seconds=float(known["probe_timeout_seconds"]),
            scan_workers=int(known["scan_workers"]),
            max_scan_hosts=int(known["max_scan_hosts"]),
            ffmpeg_io_timeout_seconds=float(known["ffmpeg_io_timeout_seconds"]),
            disk_check_seconds=float(known["disk_check_seconds"]),
            min_free_gb=float(known["min_free_gb"]),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if not 1 <= self.stream_port <= 65535:
            raise ValueError("stream_port 必须在 1..65535")
        if not self.stream_path.startswith("/"):
            raise ValueError("stream_path 必须以 / 开头")
        if self.manual_ip:
            ipaddress.IPv4Address(self.manual_ip)
        if not 1 <= self.segment_minutes <= 120:
            raise ValueError("segment_minutes 必须在 1..120")
        if not 1 <= self.output_fps <= 60:
            raise ValueError("output_fps 必须在 1..60")
        if not 320 <= self.preview_width <= 3840:
            raise ValueError("preview_width 必须在 320..3840")
        if not 180 <= self.preview_height <= 2160:
            raise ValueError("preview_height 必须在 180..2160")
        if not 0.5 <= self.scan_interval_seconds <= 60:
            raise ValueError("scan_interval_seconds 必须在 0.5..60")
        if not 0.1 <= self.connect_timeout_seconds <= 5:
            raise ValueError("connect_timeout_seconds 必须在 0.1..5")
        if not 0.5 <= self.probe_timeout_seconds <= 10:
            raise ValueError("probe_timeout_seconds 必须在 0.5..10")
        if not 1 <= self.scan_workers <= 64:
            raise ValueError("scan_workers 必须在 1..64")
        if not 16 <= self.max_scan_hosts <= 2048:
            raise ValueError("max_scan_hosts 必须在 16..2048")
        if not 1 <= self.ffmpeg_io_timeout_seconds <= 60:
            raise ValueError("ffmpeg_io_timeout_seconds 必须在 1..60")
        if not 5 <= self.disk_check_seconds <= 600:
            raise ValueError("disk_check_seconds 必须在 5..600")
        if not 0.1 <= self.min_free_gb <= 1000:
            raise ValueError("min_free_gb 必须在 0.1..1000")

    def to_mapping(self) -> dict[str, Any]:
        return asdict(self)

    def resolved_recording_dir(self, root: Path | None = None) -> Path:
        root = root or app_root()
        if self.recording_dir:
            configured = Path(os.path.expandvars(self.recording_dir)).expanduser()
            if not configured.is_absolute():
                configured = root / configured
            return configured

        if os.name == "nt":
            d_drive = Path("D:/")
            if d_drive.exists():
                return d_drive / "MaixCAM_Record"
            videos = Path.home() / "Videos"
            return videos / "MaixCAM_Record"
        return root / "Recordings"


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> AppConfig:
        if not self.path.exists():
            config = AppConfig()
            self.save(config)
            return config
        return AppConfig.from_mapping(read_json(self.path))

    def save(self, config: AppConfig) -> None:
        config.validate()
        atomic_write_json(self.path, config.to_mapping())


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load_last_ip(self) -> str:
        try:
            value = str(read_json(self.path).get("last_device_ip", "")).strip()
            if value:
                ipaddress.IPv4Address(value)
            return value
        except (OSError, ValueError, TypeError):
            return ""

    def save_last_ip(self, address: str) -> None:
        ipaddress.IPv4Address(address)
        atomic_write_json(self.path, {"last_device_ip": address})
