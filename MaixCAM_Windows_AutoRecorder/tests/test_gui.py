import unittest

from maixcam_recorder.config import AppConfig
from maixcam_recorder.gui import SettingsDialog


class _Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _DialogStub:
    def __init__(self, save_result: bool):
        config = AppConfig()
        self._base_config = config
        self.recording_dir = _Value(config.recording_dir)
        self.segment_minutes = _Value(str(config.segment_minutes))
        self.output_fps = _Value(str(config.output_fps))
        self.min_free_gb = _Value(str(config.min_free_gb))
        self.manual_ip = _Value(config.manual_ip)
        self.auto_preview = _Value(config.auto_open_preview)
        self.destroyed = False
        self.saved_config = None
        self._save_result = save_result

    def on_save(self, config):
        self.saved_config = config
        return self._save_result

    def destroy(self):
        self.destroyed = True


class SettingsDialogTests(unittest.TestCase):
    def test_dialog_stays_open_when_config_save_fails(self):
        dialog = _DialogStub(save_result=False)
        SettingsDialog._save(dialog)
        self.assertIsNotNone(dialog.saved_config)
        self.assertFalse(dialog.destroyed)

    def test_dialog_closes_after_config_save_succeeds(self):
        dialog = _DialogStub(save_result=True)
        SettingsDialog._save(dialog)
        self.assertTrue(dialog.destroyed)


if __name__ == "__main__":
    unittest.main()
