import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from build_standalone import render


LOCAL_MODULES = ("config", "protocol", "calibration", "tracker", "vision")


class StandaloneDeploymentTests(unittest.TestCase):
    def test_generated_main_matches_current_module_sources(self):
        project_dir = Path(__file__).resolve().parents[1]
        generated_main = project_dir / "main.py"
        self.assertEqual(
            generated_main.read_text(encoding="utf-8"),
            render(),
            "main.py is stale; run python3 build_standalone.py",
        )
        self.assertIn("config.STREAM = STREAM", render())

    def test_generated_main_runs_without_companion_files(self):
        project_dir = Path(__file__).resolve().parents[1]
        generated_main = project_dir / "main.py"
        created_cameras = []

        class FakeCamera:
            def __init__(self):
                self.closed = False

            def hmirror(self, _value):
                pass

            def vflip(self, _value):
                pass

            def skip_frames(self, _count):
                pass

            def close(self):
                self.closed = True

        class CameraModule:
            @staticmethod
            def Camera(*_args, **_kwargs):
                camera = FakeCamera()
                created_cameras.append(camera)
                return camera

        class UartModule:
            @staticmethod
            def UART(*_args, **_kwargs):
                return types.SimpleNamespace(write=lambda _data: None)

        fake_maix = types.ModuleType("maix")
        fake_maix.app = types.SimpleNamespace(need_exit=lambda: True)
        fake_maix.camera = CameraModule
        fake_maix.display = types.SimpleNamespace(
            Display=lambda: types.SimpleNamespace(show=lambda _image: None)
        )
        fake_maix.err = types.SimpleNamespace(
            check_raise=lambda _result, _message: None
        )
        fake_maix.image = types.SimpleNamespace(
            Format=types.SimpleNamespace(FMT_RGB888=0, FMT_BGR888=1),
            COLOR_GREEN=0x00FF00,
        )
        fake_maix.pinmap = types.SimpleNamespace(
            set_pin_function=lambda _pin, _function: 0
        )
        fake_maix.time = types.SimpleNamespace(ticks_s=lambda: 0.0)
        fake_maix.uart = UartModule

        saved_modules = {
            name: sys.modules.get(name)
            for name in LOCAL_MODULES + ("maix",)
        }
        try:
            sys.modules["maix"] = fake_maix
            with tempfile.TemporaryDirectory() as temp_dir:
                isolated_main = Path(temp_dir) / "main.py"
                isolated_main.write_bytes(generated_main.read_bytes())
                runpy.run_path(str(isolated_main), run_name="__main__")
        finally:
            for name, module in saved_modules.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

        self.assertEqual(len(created_cameras), 1)
        self.assertTrue(created_cameras[0].closed)


if __name__ == "__main__":
    unittest.main()
