import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from maixcam_recorder.platform_utils import (
    SingleInstance,
    format_bytes,
    subprocess_options,
)


class PlatformUtilsTests(unittest.TestCase):
    def test_format_bytes(self):
        self.assertEqual(format_bytes(None), "--")
        self.assertEqual(format_bytes(2 * 1024**3), "2.0 GB")

    def test_ffplay_gui_window_is_not_marked_hidden_on_windows(self):
        class FakeStartupInfo:
            def __init__(self):
                self.dwFlags = 0

        with patch("maixcam_recorder.platform_utils.os.name", "nt"), patch(
            "maixcam_recorder.platform_utils.subprocess.STARTUPINFO",
            FakeStartupInfo,
            create=True,
        ), patch(
            "maixcam_recorder.platform_utils.subprocess.STARTF_USESHOWWINDOW",
            1,
            create=True,
        ):
            background = subprocess_options()
            visible_gui = subprocess_options(allow_gui_window=True)

        self.assertIn("startupinfo", background)
        self.assertNotIn("startupinfo", visible_gui)
        self.assertNotIn("creationflags", visible_gui)

    def test_single_instance_lock_can_be_reacquired_after_release(self):
        with tempfile.TemporaryDirectory() as directory:
            lock_path = Path(directory) / "app.lock"
            name = "Local\\MaixCAM_Test_" + uuid.uuid4().hex
            first = SingleInstance(lock_path, name)
            second = SingleInstance(lock_path, name)
            try:
                self.assertTrue(first.acquire())
                self.assertFalse(second.acquire())
                first.release()
                self.assertTrue(second.acquire())
            finally:
                first.release()
                second.release()


if __name__ == "__main__":
    unittest.main()
