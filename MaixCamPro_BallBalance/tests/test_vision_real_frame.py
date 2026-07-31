import copy
import math
import unittest
from pathlib import Path

import cv2
import numpy as np

import config
from vision import BallVision


def green_detector():
    detector = copy.deepcopy(config.DETECTOR)
    detector["rail_color_mode"] = "green"
    return detector


class RealFrameRegressionTests(unittest.TestCase):
    @staticmethod
    def _projection_fixture(with_ball, ball_u=128):
        frame = np.full((180, 320, 3), (160, 155, 145), dtype=np.uint8)
        cv2.rectangle(frame, (10, 79), (309, 99), (35, 155, 55), -1)
        # Long low-chroma edges used to merge with the ball in the old 2-D
        # contour path. They must not become compact projection candidates.
        cv2.line(frame, (10, 77), (309, 77), (170, 170, 170), 2)
        cv2.line(frame, (10, 101), (309, 101), (120, 120, 120), 2)
        if with_ball:
            cv2.circle(frame, (ball_u, 89), 6, (75, 80, 78), -1)
            cv2.circle(
                frame, (ball_u - 2, 87), 2, (165, 170, 168), -1
            )
        return frame

    def test_projection_rejects_long_gray_edges_and_selects_ball(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        detector = green_detector()
        detector["segmentation_mode"] = "green_projection"

        for with_ball in (False, True):
            with self.subTest(with_ball=with_ball):
                vision = BallVision(
                    copy.deepcopy(config.GEOMETRY),
                    calibration,
                    detector,
                    copy.deepcopy(config.TRACKER),
                )
                result = None
                frame = self._projection_fixture(with_ball)
                for index in range(3):
                    result = vision.process(frame, index / 60.0)
                self.assertGreater(result["track_quality"], 90)
                if with_ball:
                    self.assertEqual(result["candidate_count"], 1)
                    self.assertAlmostEqual(result["raw_u"], 128.0, delta=1.0)
                else:
                    self.assertEqual(result["candidate_count"], 0)
                    self.assertIsNone(result["raw_u"])

    def test_locked_projection_uses_weaker_threshold_only_near_prediction(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        detector = green_detector()
        detector["segmentation_mode"] = "green_projection"
        # Exercise the production-style acquire/track hysteresis independently
        # of the checked-in manual high-recall bench profile.
        detector.update(
            projection_min_column_pixels=6,
            projection_min_peak_pixels=7,
            projection_acquire_min_candidate_score=0.68,
            min_area_px=35.0,
            min_diameter_px=6,
            max_diameter_px=18,
            projection_min_value_range=25,
            projection_max_edge_ratio=0.80,
            projection_max_fill_ratio=0.94,
            projection_min_symmetry=0.80,
            projection_track_min_column_pixels=5,
            projection_track_min_peak_pixels=6,
            projection_track_min_area_px=25.0,
            projection_track_min_candidate_score=0.36,
        )
        weak = self._projection_fixture(False)
        # A green reflection leaves only a small neutral core. It is too weak
        # for first acquisition but should not make a locked track blink.
        cv2.circle(weak, (128, 89), 6, (70, 120, 70), -1)
        cv2.ellipse(weak, (128, 89), (5, 4), 0, 0, 360, (90, 92, 91), -1)
        cv2.circle(weak, (126, 87), 1, (175, 178, 176), -1)

        acquiring = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            detector,
            copy.deepcopy(config.TRACKER),
        )
        first = acquiring.process(weak, 0.0)
        self.assertEqual(first["candidate_count"], 0)

        tracking = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            detector,
            copy.deepcopy(config.TRACKER),
        )
        for index in range(3):
            locked = tracking.process(
                self._projection_fixture(True), index / 60.0
            )
        self.assertTrue(locked["locked"])
        weak_result = tracking.process(weak, 3 / 60.0)
        self.assertEqual(weak_result["candidate_count"], 1)
        self.assertTrue(weak_result["measured"])
        self.assertAlmostEqual(weak_result["raw_u"], 128.0, delta=1.0)

    def test_manual_high_recall_profile_acquires_weak_reflection(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        weak = self._projection_fixture(False)
        cv2.circle(weak, (128, 89), 6, (70, 120, 70), -1)
        cv2.ellipse(
            weak, (128, 89), (5, 4), 0, 0, 360, (90, 92, 91), -1
        )
        cv2.circle(weak, (126, 87), 1, (175, 178, 176), -1)
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            green_detector(),
            copy.deepcopy(config.TRACKER),
        )

        result = None
        for index in range(3):
            result = vision.process(weak, index / 60.0)

        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertTrue(result["measured"])
        self.assertAlmostEqual(result["raw_u"], 128.0, delta=1.0)
        self.assertGreaterEqual(result["projection_max_column"], 5)
        self.assertEqual(result["projection_reject_reason"], "ok")

    def test_manual_high_recall_survives_broad_brightness_changes(self):
        asset = Path(__file__).parent / "assets" / "real_green_track.png"
        frame = cv2.resize(
            cv2.imread(str(asset)), (320, 180), interpolation=cv2.INTER_AREA
        )
        green_geometry = copy.deepcopy(config.GEOMETRY)
        green_geometry["roi_px"] = [0, 79, 320, 38]

        for gain in (0.70, 0.85, 1.15, 1.35):
            with self.subTest(gain=gain):
                adjusted = np.clip(
                    frame.astype(np.float32) * gain, 0, 255
                ).astype(np.uint8)
                vision = BallVision(
                    copy.deepcopy(green_geometry),
                    copy.deepcopy(config.CALIBRATION),
                    green_detector(),
                    copy.deepcopy(config.TRACKER),
                )
                result = None
                for index in range(3):
                    result = vision.process(adjusted, index / 60.0)

                self.assertGreaterEqual(result["track_quality"], 45)
                self.assertEqual(result["candidate_count"], 1)
                self.assertTrue(result["locked"])
                self.assertAlmostEqual(result["raw_u"], 129.0, delta=2.0)

    def test_missing_current_rail_never_marks_prediction_usable(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            green_detector(),
            copy.deepcopy(config.TRACKER),
        )
        for index in range(3):
            locked = vision.process(
                self._projection_fixture(True), index / 60.0
            )
        self.assertTrue(locked["locked"])

        no_rail = np.full((180, 320, 3), 145, dtype=np.uint8)
        first = vision.process(no_rail, 3 / 60.0)
        second = vision.process(no_rail, 4 / 60.0)
        third = vision.process(no_rail, 5 / 60.0)
        self.assertEqual(first["track_refresh_misses"], 1)
        self.assertEqual(first["track_quality"], 0)
        self.assertFalse(first["usable"])
        self.assertTrue(first["predicted"])
        self.assertFalse(second["usable"])
        self.assertTrue(second["predicted"])
        self.assertFalse(third["usable"])

    def test_textured_gray_rectangle_cannot_acquire_as_ball(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        frame = self._projection_fixture(False)
        cv2.rectangle(frame, (175, 83), (180, 95), (75, 75, 75), -1)
        cv2.rectangle(frame, (181, 83), (185, 95), (125, 125, 125), -1)
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            green_detector(),
            copy.deepcopy(config.TRACKER),
        )
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)
        self.assertEqual(result["candidate_count"], 0)
        self.assertIsNone(result["raw_u"])
        self.assertFalse(result["usable"])

    def test_outer_gate_candidate_requires_confirmation_and_relock(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            green_detector(),
            copy.deepcopy(config.TRACKER),
        )
        for index in range(3):
            locked = vision.process(
                self._projection_fixture(True, ball_u=100),
                index / 60.0,
            )
        self.assertTrue(locked["usable"])

        suspect = vision.process(
            self._projection_fixture(True, ball_u=112), 3 / 60.0
        )
        self.assertTrue(suspect["jump_pending"])
        self.assertFalse(suspect["measured"])
        self.assertFalse(suspect["usable"])
        self.assertAlmostEqual(suspect["raw_u"], 100.0, delta=1.0)

        recovered = vision.process(
            self._projection_fixture(True, ball_u=100), 4 / 60.0
        )
        self.assertFalse(recovered["jump_pending"])
        self.assertTrue(recovered["measured"])
        self.assertTrue(recovered["usable"])
        self.assertAlmostEqual(recovered["raw_u"], 100.0, delta=1.0)

    def test_lost_ball_can_reacquire_at_distant_position(self):
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            green_detector(),
            copy.deepcopy(config.TRACKER),
        )
        for index in range(3):
            vision.process(
                self._projection_fixture(True, ball_u=100),
                index / 60.0,
            )
        for index in range(3, 6):
            lost = vision.process(
                self._projection_fixture(False), index / 60.0
            )
        self.assertFalse(lost["locked"])
        self.assertFalse(lost["usable"])

        for index in range(6, 9):
            reacquired = vision.process(
                self._projection_fixture(True, ball_u=150),
                index / 60.0,
            )
        self.assertTrue(reacquired["locked"])
        self.assertTrue(reacquired["usable"])
        self.assertAlmostEqual(reacquired["raw_u"], 150.0, delta=1.0)

    def test_green_rail_fallback_selects_ball_not_debug_overlays(self):
        asset = Path(__file__).parent / "assets" / "real_green_track.png"
        frame = cv2.imread(str(asset))
        self.assertIsNotNone(frame)
        # Reconstruct the configured MaixCAM control resolution.
        frame = cv2.resize(
            frame, (320, 180), interpolation=cv2.INTER_AREA
        )

        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        detector = green_detector()
        detector["backend"] = "opencv"
        geometry = copy.deepcopy(config.GEOMETRY)
        tracker = copy.deepcopy(config.TRACKER)
        vision = BallVision(
            geometry,
            calibration,
            detector,
            tracker,
            base_dir=str(asset.parent),
        )

        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0, make_debug=True)

        # The true steel ball is near x=129 after resizing. The red warning is
        # at the top and the old binary preview is at bottom-right; neither is
        # inside the dynamically confirmed green rail band.
        self.assertTrue(result["usable"])
        self.assertTrue(result["locked"])
        self.assertEqual(result["candidate_count"], 1)
        self.assertGreater(result["track_quality"], 90)
        self.assertAlmostEqual(result["raw_u"], 129.0, delta=2.0)
        candidate = result["candidate"]
        self.assertGreaterEqual(candidate["x"], 122)
        self.assertLessEqual(candidate["x"] + candidate["w"], 136)
        self.assertGreater(candidate["circularity"], 0.65)
        self.assertEqual(
            result["debug_image"].shape,
            (
                config.GEOMETRY["roi_px"][3],
                config.GEOMETRY["roi_px"][2],
                3,
            ),
        )

    def test_half_rail_debug_line_stops_at_detected_contour(self):
        frame = np.full((180, 320, 3), (160, 155, 145), dtype=np.uint8)
        cv2.fillConvexPoly(
            frame,
            np.array(
                [[59, 100], [249, 83], [251, 103], [61, 120]],
                dtype=np.int32,
            ),
            (35, 155, 55),
        )
        cv2.circle(frame, (145, 102), 6, (75, 80, 78), -1)
        cv2.circle(frame, (143, 100), 2, (165, 170, 168), -1)

        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        detector = green_detector()
        detector.update(
            segmentation_mode="green_projection",
            green_min_width_px=120,
            green_min_aspect_ratio=3.0,
        )
        vision = BallVision(
            copy.deepcopy(config.GEOMETRY),
            calibration,
            detector,
            copy.deepcopy(config.TRACKER),
        )

        result = None
        for index in range(3):
            result = vision.process(
                frame, index / 60.0, make_debug=True
            )

        start_u, start_v, end_u, end_v = result["track_segment"]
        self.assertAlmostEqual(start_u, 59.0, delta=2.0)
        self.assertAlmostEqual(end_u, 251.0, delta=2.0)
        self.assertAlmostEqual(
            math.atan2(end_v - start_v, end_u - start_u),
            result["track_angle"],
            delta=0.015,
        )

        yellow = np.all(
            result["debug_image"]
            == np.array([0, 220, 220], dtype=np.uint8),
            axis=2,
        )
        _, yellow_x = np.where(yellow)
        self.assertGreater(len(yellow_x), 0)
        self.assertAlmostEqual(int(yellow_x.min()), 59, delta=2)
        self.assertAlmostEqual(int(yellow_x.max()), 251, delta=2)
        self.assertTrue(result["usable"])
        self.assertEqual(result["candidate_count"], 1)
        self.assertAlmostEqual(result["raw_u"], 145.0, delta=1.0)

    def test_green_rail_and_ball_survive_ten_degree_tilt(self):
        asset = Path(__file__).parent / "assets" / "real_green_track.png"
        frame = cv2.resize(
            cv2.imread(str(asset)), (320, 180), interpolation=cv2.INTER_AREA
        )
        calibration = copy.deepcopy(config.CALIBRATION)
        calibration.update(
            valid=True,
            points=[[0, -125.0], [319, 125.0]],
            quality=90,
        )
        detector = green_detector()
        detector["backend"] = "opencv"
        # The legacy green fixture retains its original 50-pixel crop. The
        # current physical white rail uses the separately validated 48-pixel
        # crop from config.GEOMETRY.
        green_geometry = copy.deepcopy(config.GEOMETRY)
        green_geometry["roi_px"] = [0, 74, 320, 50]

        for angle in (-10.0, 10.0):
            with self.subTest(angle=angle):
                transform = cv2.getRotationMatrix2D(
                    (159.5, 89.5), angle, 1.0
                )
                tilted = cv2.warpAffine(
                    frame,
                    transform,
                    (320, 180),
                    flags=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                vision = BallVision(
                    copy.deepcopy(green_geometry),
                    calibration,
                    detector,
                    copy.deepcopy(config.TRACKER),
                    base_dir=str(asset.parent),
                )
                result = None
                for index in range(3):
                    result = vision.process(tilted, index / 60.0)
                self.assertTrue(result["usable"])
                self.assertTrue(result["locked"])
                self.assertEqual(result["candidate_count"], 1)
                self.assertAlmostEqual(result["raw_u"], 129.0, delta=2.0)
                self.assertGreater(abs(result["track_angle"]), 0.12)


if __name__ == "__main__":
    unittest.main()
