import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from maixcam_recorder.config import AppConfig, StateStore
from maixcam_recorder.controller import RecorderController
from maixcam_recorder.discovery import DiscoveryResult, NetworkInterface
from maixcam_recorder.media import PREVIEW_RELAY_INPUT_URL, MediaTools


class _DeadPreview:
    running = False

    def __init__(self):
        self.stopped = False

    def stop(self, graceful_timeout=8.0):
        self.stopped = True


class _StartedPreview:
    def __init__(self, stream_url="", events=None):
        self.stream_url = stream_url
        self.events = events
        self.running = True
        self.started = False
        self.started_at = time.monotonic() - 10.0
        self.log_path = Path("logs/fake-ffplay.log")

    def start(self):
        self.started = True

    def poll(self):
        return None if self.running else 0

    def stop(self, graceful_timeout=8.0):
        if self.events is not None:
            self.events.append("stop_preview")
        self.running = False


class _RunningRecorder:
    def __init__(self, events=None):
        self.events = events
        self.running = True
        self.started_at = time.monotonic()
        self.stopped = False

    def poll(self):
        return None if self.running else 0

    def stop(self, graceful_timeout=8.0):
        if self.events is not None:
            self.events.append("stop_recorder")
        self.running = False
        self.stopped = True


class _ExitedRecorder:
    running = False

    def __init__(self):
        self.started_at = time.monotonic() - 1.0
        self.stopped = False

    def poll(self):
        return 1

    def stop(self, graceful_timeout=8.0):
        self.stopped = True


class ControllerTests(unittest.TestCase):
    def _controller(self, root: Path) -> RecorderController:
        logger = logging.getLogger(f"controller-test-{id(root)}")
        logger.handlers.clear()
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        return RecorderController(
            root=root,
            config=AppConfig(),
            state_store=StateStore(root / "state.json"),
            logger=logger,
        )

    @staticmethod
    def _result() -> DiscoveryResult:
        return DiscoveryResult(
            address="192.168.43.20",
            interface=NetworkInterface(
                name="Wi-Fi",
                index=1,
                address="192.168.43.10",
                prefix_length=24,
            ),
            stream_url="http://192.168.43.20:8000/stream",
        )

    def test_unexpected_controller_failure_remains_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            with patch(
                "maixcam_recorder.controller.MediaTools.locate",
                side_effect=RuntimeError("simulated failure"),
            ):
                controller._run()
            snapshot = controller.snapshot()
            self.assertEqual(snapshot.state, "ERROR")
            self.assertIn("simulated failure", snapshot.last_error)

    def test_reopening_preview_cleans_up_dead_process_object(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            dead_preview = _DeadPreview()
            new_preview = _StartedPreview()
            controller._preview = dead_preview
            tools = MediaTools(ffmpeg=Path("ffmpeg"), ffplay=Path("ffplay"))
            with patch(
                "maixcam_recorder.controller.PreviewProcess",
                return_value=new_preview,
            ):
                controller._start_preview(
                    tools,
                    "http://192.168.43.20:8000/stream",
                    AppConfig(),
                )
            self.assertTrue(dead_preview.stopped)
            self.assertTrue(new_preview.started)
            self.assertIs(controller._preview, new_preview)
            self.assertTrue(controller.snapshot().preview_active)
            self.assertIn("独立画面窗口", controller.snapshot().preview_status)

    def test_preview_source_change_restarts_running_process(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            old_preview = _StartedPreview(
                "http://192.168.43.20:8000/stream"
            )
            new_preview = _StartedPreview(PREVIEW_RELAY_INPUT_URL)
            controller._preview = old_preview
            tools = MediaTools(ffmpeg=Path("ffmpeg"), ffplay=Path("ffplay"))
            with patch(
                "maixcam_recorder.controller.PreviewProcess",
                return_value=new_preview,
            ):
                controller._start_preview(
                    tools,
                    PREVIEW_RELAY_INPUT_URL,
                    AppConfig(),
                )
            self.assertFalse(old_preview.running)
            self.assertTrue(new_preview.started)
            self.assertIs(controller._preview, new_preview)

    def test_manual_preview_request_force_restarts_running_process(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            stream_url = "http://192.168.43.20:8000/stream"
            old_preview = _StartedPreview(stream_url)
            new_preview = _StartedPreview(stream_url)
            controller._preview = old_preview
            tools = MediaTools(ffmpeg=Path("ffmpeg"), ffplay=Path("ffplay"))
            with patch(
                "maixcam_recorder.controller.PreviewProcess",
                return_value=new_preview,
            ):
                controller._start_preview(
                    tools,
                    stream_url,
                    AppConfig(),
                    force_restart=True,
                )
            self.assertFalse(old_preview.running)
            self.assertTrue(new_preview.started)
            self.assertIs(controller._preview, new_preview)

    def test_initial_recording_opens_preview_from_local_relay(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            result = self._result()
            events = []

            def start_recorder(_tools, stream_url, _config):
                events.append(("start_recorder", stream_url))
                controller._recorder = _RunningRecorder()
                return True

            def start_preview(_tools, stream_url, _config, **_kwargs):
                events.append(("start_preview", stream_url))
                return True

            def stop_after_iteration(_seconds):
                controller._stop_event.set()
                return False

            with patch.object(
                controller, "_start_recorder", side_effect=start_recorder
            ), patch.object(
                controller, "_start_preview", side_effect=start_preview
            ), patch.object(
                controller, "_wait", side_effect=stop_after_iteration
            ):
                controller._connected_loop(
                    result,
                    MediaTools(ffmpeg=Path("ffmpeg"), ffplay=Path("ffplay")),
                )

            self.assertEqual(
                events[:2],
                [
                    ("start_recorder", result.stream_url),
                    ("start_preview", PREVIEW_RELAY_INPUT_URL),
                ],
            )

    def test_resuming_recording_stops_direct_preview_before_relay(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = self._controller(Path(directory))
            result = self._result()
            events = []
            direct_preview = _StartedPreview(result.stream_url, events)
            controller._preview = direct_preview

            def start_recorder(_tools, stream_url, _config):
                events.append("start_recorder")
                self.assertEqual(stream_url, result.stream_url)
                controller._recorder = _RunningRecorder(events)
                return True

            def start_preview(_tools, stream_url, _config, **_kwargs):
                events.append(("start_preview", stream_url))
                return True

            def stop_after_iteration(_seconds):
                controller._stop_event.set()
                return False

            with patch.object(
                controller, "_start_recorder", side_effect=start_recorder
            ), patch.object(
                controller, "_start_preview", side_effect=start_preview
            ), patch.object(
                controller, "_wait", side_effect=stop_after_iteration
            ):
                controller._connected_loop(
                    result,
                    MediaTools(ffmpeg=Path("ffmpeg"), ffplay=Path("ffplay")),
                )

            self.assertEqual(events[0], "stop_preview")
            self.assertEqual(events[1], "start_recorder")
            self.assertEqual(
                events[2],
                ("start_preview", PREVIEW_RELAY_INPUT_URL),
            )

    def test_low_disk_prevents_recording_session_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            controller = self._controller(root)
            tools = MediaTools(ffmpeg=Path("ffmpeg"), ffplay=None)
            with patch(
                "maixcam_recorder.controller.disk_free_bytes", return_value=0
            ):
                started = controller._start_recorder(
                    tools,
                    "http://192.168.43.20:8000/stream",
                    AppConfig(recording_dir="Recordings", min_free_gb=2.0),
                )
            self.assertFalse(started)
            self.assertEqual(controller.snapshot().state, "LOW_DISK")
            self.assertFalse((root / "Recordings").exists())

    def test_ffmpeg_exit_checks_stream_and_backs_off_without_reconnect_loop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            controller = self._controller(root)
            controller._config = AppConfig(auto_open_preview=False)
            recorder = _ExitedRecorder()
            controller._recorder = recorder
            controller._recording_storage_path = root / "Recordings" / "session"
            result = self._result()

            def stop_after_iteration(_seconds):
                controller._stop_event.set()
                return False

            with patch(
                "maixcam_recorder.controller.verify_stream", return_value=True
            ) as verifier, patch.object(
                controller, "_wait", side_effect=stop_after_iteration
            ):
                controller._connected_loop(
                    result,
                    MediaTools(ffmpeg=Path("ffmpeg"), ffplay=None),
                )

            self.assertTrue(recorder.stopped)
            verifier.assert_called_once()
            self.assertIsNone(controller._recording_storage_path)
            self.assertEqual(controller.snapshot().state, "RECORD_ERROR")


if __name__ == "__main__":
    unittest.main()
