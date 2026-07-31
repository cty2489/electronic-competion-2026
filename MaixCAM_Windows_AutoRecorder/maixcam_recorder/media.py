from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Optional, Sequence

from .config import AppConfig
from .platform_utils import subprocess_options


PREVIEW_RELAY_PORT = 23888
PREVIEW_RELAY_OUTPUT_URL = (
    f"udp://127.0.0.1:{PREVIEW_RELAY_PORT}?pkt_size=1316"
)
PREVIEW_RELAY_INPUT_URL = (
    f"udp://127.0.0.1:{PREVIEW_RELAY_PORT}"
    "?fifo_size=1000000&overrun_nonfatal=1"
)


@dataclass(frozen=True)
class MediaTools:
    ffmpeg: Optional[Path]
    ffplay: Optional[Path]

    @classmethod
    def locate(cls, root: Path) -> "MediaTools":
        return cls(
            ffmpeg=_find_binary(root, "ffmpeg"),
            ffplay=_find_binary(root, "ffplay"),
        )


def _find_binary(root: Path, name: str) -> Optional[Path]:
    filename = name + (".exe" if os.name == "nt" else "")
    bundled = root / "bin" / filename
    if bundled.is_file():
        return bundled.resolve()
    found = shutil.which(filename) or shutil.which(name)
    return Path(found).resolve() if found else None


def build_ffmpeg_command(
    ffmpeg: Path,
    stream_url: str,
    session_dir: Path,
    config: AppConfig,
) -> list[str]:
    segment_seconds = int(config.segment_minutes * 60)
    io_timeout_us = int(config.ffmpeg_io_timeout_seconds * 1_000_000)
    keyframe_interval = max(1, int(config.output_fps * 2))
    output_pattern = session_dir / "MaixCAM_%03d.mp4"
    return [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "info",
        "-rw_timeout",
        str(io_timeout_us),
        "-thread_queue_size",
        "128",
        "-use_wallclock_as_timestamps",
        "1",
        "-fflags",
        "+genpts",
        "-i",
        stream_url,
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"fps={config.output_fps}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-fps_mode",
        "cfr",
        "-g",
        str(keyframe_interval),
        "-keyint_min",
        str(keyframe_interval),
        "-sc_threshold",
        "0",
        "-force_key_frames",
        f"expr:gte(t,n_forced*{segment_seconds})",
        "-avoid_negative_ts",
        "make_zero",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-segment_time_delta",
        "0.05",
        "-reset_timestamps",
        "1",
        "-segment_format",
        "mp4",
        "-segment_format_options",
        "movflags=+faststart",
        str(output_pattern),
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        (
            f"fps={config.output_fps},"
            f"scale={config.preview_width // 2 * 2}:"
            f"{config.preview_height // 2 * 2}"
        ),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(max(1, config.output_fps)),
        "-keyint_min",
        str(max(1, config.output_fps)),
        "-sc_threshold",
        "0",
        "-x264-params",
        "repeat-headers=1",
        "-f",
        "mpegts",
        "-mpegts_flags",
        "+resend_headers",
        "-flush_packets",
        "1",
        PREVIEW_RELAY_OUTPUT_URL,
    ]


def build_ffplay_command(
    ffplay: Path,
    stream_url: str,
    config: AppConfig,
) -> list[str]:
    io_timeout_us = int(config.ffmpeg_io_timeout_seconds * 1_000_000)
    return [
        str(ffplay),
        "-hide_banner",
        "-loglevel",
        "warning",
        "-rw_timeout",
        str(io_timeout_us),
        "-fflags",
        "nobuffer",
        "-flags",
        "low_delay",
        "-framedrop",
        "-probesize",
        "131072",
        "-analyzeduration",
        "500000",
        "-alwaysontop",
        "-left",
        "40",
        "-top",
        "40",
        "-window_title",
        "MaixCAM 实时图传",
        "-x",
        str(config.preview_width),
        "-y",
        str(config.preview_height),
        "-autoexit",
        "-an",
    ] + (
        ["-f", "mpegts"]
        if stream_url == PREVIEW_RELAY_INPUT_URL
        else []
    ) + [stream_url]


class ManagedMediaProcess:
    def __init__(
        self,
        command: Sequence[str],
        log_path: Path,
        *,
        accepts_quit: bool,
        allow_gui_window: bool = False,
    ) -> None:
        self.command = list(command)
        self.log_path = log_path
        self.accepts_quit = accepts_quit
        self.allow_gui_window = allow_gui_window
        self.process: Optional[subprocess.Popen[bytes]] = None
        self.started_at = 0.0
        self._log_file: Optional[IO[bytes]] = None

    def start(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_file = self.log_path.open("ab", buffering=0)
        self._log_file.write(
            ("\n\n=== START %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S")).encode(
                "utf-8"
            )
        )
        self._log_file.write(
            ("COMMAND: " + " ".join(self.command) + "\n").encode(
                "utf-8", errors="replace"
            )
        )
        try:
            self.process = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE if self.accepts_quit else subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=self._log_file,
                cwd=str(self.log_path.parent.parent),
                **subprocess_options(allow_gui_window=self.allow_gui_window),
            )
            self.started_at = time.monotonic()
        except Exception:
            self._close_log()
            raise

    def poll(self) -> Optional[int]:
        if self.process is None:
            return None
        code = self.process.poll()
        if code is not None:
            self._close_log()
        return code

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self, graceful_timeout: float = 8.0) -> None:
        process = self.process
        if process is None:
            self._close_log()
            return
        if process.poll() is None and self.accepts_quit and process.stdin is not None:
            try:
                process.stdin.write(b"q\n")
                process.stdin.flush()
                process.wait(timeout=graceful_timeout)
            except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        self.process = None
        self._close_log()

    def _close_log(self) -> None:
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None


class RecorderProcess(ManagedMediaProcess):
    def __init__(
        self,
        ffmpeg: Path,
        stream_url: str,
        session_dir: Path,
        config: AppConfig,
        log_path: Path,
    ) -> None:
        super().__init__(
            build_ffmpeg_command(ffmpeg, stream_url, session_dir, config),
            log_path,
            accepts_quit=True,
        )


class PreviewProcess(ManagedMediaProcess):
    def __init__(
        self,
        ffplay: Path,
        stream_url: str,
        config: AppConfig,
        log_path: Path,
    ) -> None:
        self.stream_url = stream_url
        super().__init__(
            build_ffplay_command(ffplay, stream_url, config),
            log_path,
            accepts_quit=False,
            allow_gui_window=True,
        )
