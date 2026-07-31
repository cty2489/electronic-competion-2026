import json
import tempfile
import unittest
from pathlib import Path

from maixcam_recorder.config import AppConfig, ConfigStore, StateStore


class AppConfigTests(unittest.TestCase):
    def test_defaults_round_trip(self):
        config = AppConfig.from_mapping(AppConfig().to_mapping())
        self.assertEqual(config.stream_port, 8000)
        self.assertEqual(config.segment_minutes, 5)
        self.assertTrue(config.auto_open_preview)

    def test_boolean_strings_are_parsed_without_truthiness_surprises(self):
        values = AppConfig().to_mapping()
        values["auto_open_preview"] = "false"
        self.assertFalse(AppConfig.from_mapping(values).auto_open_preview)

        values["auto_open_preview"] = "not-a-boolean"
        with self.assertRaises(ValueError):
            AppConfig.from_mapping(values)

    def test_relative_recording_directory_is_portable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = AppConfig(recording_dir="Recordings")
            self.assertEqual(
                config.resolved_recording_dir(root), root / "Recordings"
            )

    def test_invalid_manual_ip_is_rejected(self):
        with self.assertRaises(ValueError):
            AppConfig(manual_ip="not-an-ip").validate()

    def test_config_store_creates_default_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            loaded = ConfigStore(path).load()
            self.assertTrue(path.exists())
            self.assertEqual(loaded.stream_path, "/stream")
            self.assertIsInstance(json.loads(path.read_text()), dict)

    def test_state_store_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(Path(directory) / "state.json")
            store.save_last_ip("192.168.10.25")
            self.assertEqual(store.load_last_ip(), "192.168.10.25")


if __name__ == "__main__":
    unittest.main()
