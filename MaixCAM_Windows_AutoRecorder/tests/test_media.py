import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from maixcam_recorder.config import AppConfig
from maixcam_recorder.controller import create_session_directory
from maixcam_recorder.media import (
    PREVIEW_RELAY_INPUT_URL,
    PREVIEW_RELAY_OUTPUT_URL,
    PreviewProcess,
    build_ffmpeg_command,
    build_ffplay_command,
)


class MediaCommandTests(unittest.TestCase):
    def test_ffmpeg_records_segments_and_publishes_local_preview_relay(self):
        config = AppConfig(
            segment_minutes=5,
            output_fps=10,
            preview_width=961,
            preview_height=541,
        )
        stream_url = "http://192.168.1.10:8000/stream"
        command = build_ffmpeg_command(
            Path("ffmpeg.exe"),
            stream_url,
            Path("C:/Recordings/session"),
            config,
        )

        self.assertIn("libx264", command)
        self.assertIn("segment", command)
        self.assertEqual(command[command.index("-segment_time") + 1], "300")
        self.assertTrue(
            any(item.endswith("MaixCAM_%03d.mp4") for item in command)
        )
        self.assertIn("5000000", command)

        self.assertEqual(command.count(stream_url), 1)
        self.assertEqual(command[command.index("-i") + 1], stream_url)
        self.assertIn(PREVIEW_RELAY_OUTPUT_URL, command)
        self.assertIn("mpegts", command)
        self.assertIn("repeat-headers=1", command)
        self.assertIn("fps=10,scale=960:540", command)

    def test_ffplay_direct_input_is_low_latency_and_sized(self):
        config = AppConfig(preview_width=960, preview_height=540)
        stream_url = "http://192.168.1.10:8000/stream"
        command = build_ffplay_command(
            Path("ffplay.exe"),
            stream_url,
            config,
        )
        self.assertIn("nobuffer", command)
        self.assertIn("-framedrop", command)
        self.assertEqual(command[command.index("-x") + 1], "960")
        self.assertEqual(command[command.index("-y") + 1], "540")
        self.assertIn("-alwaysontop", command)
        self.assertEqual(command[command.index("-left") + 1], "40")
        self.assertEqual(command[command.index("-top") + 1], "40")
        self.assertNotIn("-i", command)
        self.assertNotIn("mpegts", command)
        self.assertEqual(command[-1], stream_url)

    def test_ffplay_local_relay_forces_mpegts_demuxer(self):
        command = build_ffplay_command(
            Path("ffplay.exe"),
            PREVIEW_RELAY_INPUT_URL,
            AppConfig(),
        )
        self.assertEqual(
            command[-3:],
            ["-f", "mpegts", PREVIEW_RELAY_INPUT_URL],
        )

    def test_preview_process_allows_its_video_window_to_be_visible(self):
        stream_url = "http://192.168.1.10:8000/stream"
        process = PreviewProcess(
            Path("ffplay.exe"),
            stream_url,
            AppConfig(),
            Path("logs/ffplay.log"),
        )
        self.assertTrue(process.allow_gui_window)
        self.assertEqual(process.stream_url, stream_url)

    def test_session_directories_never_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            now = datetime(2026, 7, 31, 14, 35, 12)
            first = create_session_directory(root, now)
            second = create_session_directory(root, now)
            self.assertNotEqual(first, second)
            self.assertTrue(first.is_dir())
            self.assertTrue(second.is_dir())


if __name__ == "__main__":
    unittest.main()
