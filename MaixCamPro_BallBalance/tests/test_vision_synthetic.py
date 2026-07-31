import unittest

import cv2
import numpy as np

from vision import BallVision


GEOMETRY = {
    "mode": "roi",
    "roi_px": [0, 0, 500, 80],
    "perspective_src_px": [],
    "perspective_size_px": [500, 80],
    "flip_x": False,
    "flip_y": False,
}

CALIBRATION = {
    "valid": True,
    "points": [[0, -125.0], [499, 125.0]],
    "extrapolate_margin_px": 2,
    "quality": 90,
}

DETECTOR = {
    "segmentation_mode": "local_contrast",
    "background_path": "",
    "blur_kernel": 3,
    "local_kernel": 25,
    "local_threshold": 10,
    "background_threshold": 20,
    "remove_horizontal_lines_px": 41,
    "open_kernel": 3,
    "close_kernel": 5,
    "min_area_px": 80.0,
    "max_area_px": 900.0,
    "min_diameter_px": 8,
    "max_diameter_px": 45,
    "min_aspect_ratio": 0.6,
    "max_aspect_ratio": 1.5,
    "min_circularity": 0.35,
    "centerline_half_band_px": 20,
    "min_candidate_score": 0.35,
    "score_weights": {
        "circularity": 0.28,
        "aspect": 0.20,
        "centerline": 0.18,
        "contrast": 0.14,
        "temporal": 0.20,
    },
}

TRACKER = {
    "alpha": 0.7,
    "beta": 0.15,
    "gate_px": 40.0,
    "min_quality": 30,
    "lock_hits": 3,
    "max_coast_frames": 2,
    "reset_after_misses": 6,
    "default_dt_s": 1.0 / 30.0,
    "min_dt_s": 0.005,
    "max_dt_s": 0.15,
}


def synthetic_rod(ball_u=None):
    image = np.full((80, 500, 3), 105, dtype=np.uint8)
    # Faint horizontal rail edges should not pass the ball geometry gates.
    cv2.line(image, (0, 20), (499, 20), (88, 88, 88), 2)
    cv2.line(image, (0, 60), (499, 60), (122, 122, 122), 2)
    if ball_u is not None:
        cv2.circle(image, (int(ball_u), 40), 12, (45, 45, 45), -1)
        cv2.circle(image, (int(ball_u) - 3, 36), 5, (225, 225, 225), -1)
    return image


class SyntheticVisionTests(unittest.TestCase):
    def setUp(self):
        self.vision = BallVision(
            GEOMETRY, CALIBRATION, DETECTOR, TRACKER, base_dir="."
        )

    def test_detects_locks_and_maps_ball(self):
        result = None
        for index in range(3):
            result = self.vision.process(
                synthetic_rod(300), index / 30.0, make_debug=True
            )
        self.assertTrue(result["usable"])
        self.assertTrue(result["locked"])
        self.assertGreater(result["quality"], 30)
        expected_mm = -125.0 + 300.0 * 250.0 / 499.0
        self.assertAlmostEqual(result["x_mm"], expected_mm, delta=2.0)
        self.assertEqual(result["debug_image"].shape, (80, 500, 3))

    def test_short_occlusion_is_predicted_but_never_control_usable(self):
        for index in range(3):
            self.vision.process(synthetic_rod(250), index / 30.0)
        first = self.vision.process(synthetic_rod(None), 3 / 30.0)
        second = self.vision.process(synthetic_rod(None), 4 / 30.0)
        third = self.vision.process(synthetic_rod(None), 5 / 30.0)
        self.assertFalse(first["usable"])
        self.assertTrue(first["predicted"])
        self.assertFalse(second["usable"])
        self.assertTrue(second["predicted"])
        self.assertFalse(third["usable"])


if __name__ == "__main__":
    unittest.main()
