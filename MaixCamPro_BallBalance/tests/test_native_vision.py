import copy
import math
import unittest

import config
from vision import NativeBallVision


class FakeBlob:
    def __init__(
        self,
        x,
        y,
        width,
        height,
        pixels,
        center_x,
        center_y,
        roundness=0.8,
        rotation=0.0,
    ):
        self.values = [x, y, width, height, pixels, center_x, center_y]
        self._roundness = roundness
        self._rotation = rotation

    def __getitem__(self, index):
        return self.values[index]

    def x(self):
        return self.values[0]

    def y(self):
        return self.values[1]

    def w(self):
        return self.values[2]

    def h(self):
        return self.values[3]

    def pixels(self):
        return self.values[4]

    def cxf(self):
        return float(self.values[5])

    def cyf(self):
        return float(self.values[6])

    def roundness(self):
        return self._roundness

    def rotation(self):
        return self._rotation


class FakeMaixImage:
    def __init__(self, track_blobs, steel_blobs):
        self.track_blobs = track_blobs
        self.steel_blobs = steel_blobs
        self.calls = []

    def find_blobs(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["thresholds"] == config.DETECTOR["native_green_lab_thresholds"]:
            return self.track_blobs
        return self.steel_blobs


class NativeVisionTests(unittest.TestCase):
    def setUp(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        self.detector = copy.deepcopy(config.DETECTOR)
        self.tracker = copy.deepcopy(config.TRACKER)
        self.vision = NativeBallVision(
            calibration, self.detector, self.tracker
        )

    def test_native_two_pass_track_line_and_ball_filter(self):
        # Real screenshot geometry: green rail about x=7..319/y=77..101 and
        # steel ball about x=124/y=83/w=11/h=12.
        # Exercise the alternate API convention where a horizontal elongated
        # blob reports the normal (pi/2) instead of its long-axis angle.
        track = FakeBlob(
            7,
            77,
            313,
            24,
            5000,
            163.0,
            90.0,
            rotation=0.5 * math.pi,
        )
        ball = FakeBlob(124, 83, 11, 12, 96, 129.0, 89.0, roundness=0.78)
        horizontal_rail = FakeBlob(
            30, 96, 80, 3, 180, 70.0, 97.0, roundness=0.1
        )
        off_track_round_blob = FakeBlob(
            240, 116, 11, 11, 80, 245.0, 121.0, roundness=0.8
        )
        fake_image = FakeMaixImage(
            [track], [horizontal_rail, off_track_round_blob, ball]
        )

        result = None
        for index in range(3):
            result = self.vision.process(fake_image, index / 60.0)

        self.assertEqual(len(fake_image.calls), 6)
        self.assertEqual(
            fake_image.calls[0]["roi"],
            self.detector["native_search_roi_px"],
        )
        self.assertTrue(fake_image.calls[0]["merge"])
        self.assertFalse(fake_image.calls[1]["merge"])
        self.assertTrue(result["usable"])
        self.assertTrue(result["locked"])
        self.assertEqual(result["candidate_count"], 1)
        self.assertAlmostEqual(result["raw_u"], 129.0)
        self.assertGreaterEqual(result["track_quality"], 80)

    def test_native_track_segment_uses_blob_length(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        detector = copy.deepcopy(config.DETECTOR)
        detector["native_green_min_width"] = 100
        vision = NativeBallVision(
            calibration, detector, copy.deepcopy(config.TRACKER)
        )
        track = FakeBlob(
            60,
            80,
            190,
            20,
            3000,
            154.5,
            90.0,
            rotation=0.1,
        )

        result = vision.process(FakeMaixImage([track], []), 0.0)

        start_u, start_v, end_u, end_v = result["track_segment"]
        self.assertAlmostEqual(start_u, 60.0)
        self.assertAlmostEqual(end_u, 249.0)
        self.assertAlmostEqual(
            math.atan2(end_v - start_v, end_u - start_u),
            0.1,
            delta=0.01,
        )

    def test_missing_green_track_never_publishes_valid_position(self):
        fake_image = FakeMaixImage([], [])
        result = self.vision.process(fake_image, 0.0)
        self.assertEqual(len(fake_image.calls), 1)
        self.assertFalse(result["usable"])
        self.assertEqual(result["track_quality"], 0)
        self.assertIsNone(result["candidate"])


if __name__ == "__main__":
    unittest.main()
