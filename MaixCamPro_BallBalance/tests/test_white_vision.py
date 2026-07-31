import copy
import unittest

import cv2
import numpy as np

import config
from vision import BallVision


def white_fixture(with_ball=True, ball_u=128, angle=0.0):
    frame = np.full((180, 320, 3), (160, 155, 145), dtype=np.uint8)
    cv2.rectangle(frame, (0, 79), (304, 99), (235, 235, 235), -1)
    cv2.line(frame, (0, 77), (304, 77), (170, 170, 170), 2)
    cv2.line(frame, (0, 101), (304, 101), (145, 145, 145), 2)
    if with_ball:
        # The live 320x180 capture measures the sphere as a 17 px run.
        cv2.circle(frame, (ball_u, 89), 8, (75, 80, 78), -1)
        cv2.circle(frame, (ball_u - 3, 86), 3, (165, 170, 168), -1)
    if angle:
        transform = cv2.getRotationMatrix2D(
            (159.5, 89.5), float(angle), 1.0
        )
        frame = cv2.warpAffine(
            frame,
            transform,
            (320, 180),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
    return frame


def white_vision():
    calibration = copy.deepcopy(config.CALIBRATION)
    calibration.update(
        valid=True,
        points=[[0, -125.0], [319, 125.0]],
        quality=90,
    )
    detector = copy.deepcopy(config.DETECTOR)
    detector["rail_color_mode"] = "white"
    return BallVision(
        copy.deepcopy(config.GEOMETRY),
        calibration,
        detector,
        copy.deepcopy(config.TRACKER),
    )


class WhiteRailVisionTests(unittest.TestCase):
    def test_current_dim_partial_white_rail_and_large_left_ball_lock(self):
        # Regression for the 2026-07-30 field frame: the shadowed white rail
        # is only about 233x45 px and the close-up steel ball is 21 px wide.
        frame = np.full((180, 320, 3), (145, 140, 132), dtype=np.uint8)
        cv2.rectangle(frame, (0, 80), (232, 124), (185, 185, 185), -1)
        cv2.circle(frame, (20, 102), 10, (58, 63, 61), -1)
        cv2.circle(frame, (17, 99), 3, (150, 155, 153), -1)
        # The live right-end reflection is strongly textured but only about
        # 9 px wide, so it must not compete with the 17 px sphere.
        cv2.circle(frame, (212, 102), 4, (80, 80, 80), -1)
        cv2.circle(frame, (210, 100), 2, (145, 145, 145), -1)
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)

        self.assertGreaterEqual(result["track_quality"], 70)
        self.assertGreaterEqual(result["frame_track_support"], 80)
        self.assertEqual(result["candidate_count"], 1)
        self.assertGreaterEqual(vision.last_raw_contour_count, 2)
        self.assertFalse(result["ambiguous"])
        self.assertTrue(result["locked"])
        self.assertAlmostEqual(result["raw_u"], 20.0, delta=1.0)
        self.assertGreater(result["candidate"]["w"], 18)
        self.assertGreater(result["candidate"]["area"], 180.0)

    def test_current_compact_flat_shadow_is_not_a_ball(self):
        frame = np.full((180, 320, 3), (145, 140, 132), dtype=np.uint8)
        cv2.rectangle(frame, (0, 80), (232, 124), (185, 185, 185), -1)
        cv2.circle(frame, (212, 102), 10, (130, 130, 130), -1)
        cv2.circle(frame, (209, 99), 3, (148, 148, 148), -1)
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)

        self.assertGreaterEqual(result["track_quality"], 70)
        self.assertEqual(result["candidate_count"], 0)
        self.assertIsNone(result["raw_u"])
        self.assertFalse(result["locked"])

    def test_current_thick_rail_and_left_ball_survive_two_degrees(self):
        frame = np.full((180, 320, 3), (145, 140, 132), dtype=np.uint8)
        cv2.rectangle(frame, (0, 80), (232, 124), (185, 185, 185), -1)
        cv2.circle(frame, (20, 102), 10, (58, 63, 61), -1)
        cv2.circle(frame, (17, 99), 3, (150, 155, 153), -1)
        for angle in (-2.0, 2.0):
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
                vision = white_vision()
                result = None
                for index in range(3):
                    result = vision.process(tilted, index / 60.0)

                self.assertGreaterEqual(result["track_quality"], 70)
                self.assertEqual(result["candidate_count"], 1)
                self.assertTrue(result["locked"])
                self.assertAlmostEqual(result["raw_u"], 20.0, delta=3.0)

    def test_white_rail_and_ball_lock(self):
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(
                white_fixture(with_ball=True), index / 60.0
            )

        self.assertEqual(result["rail_mode"], "white")
        self.assertGreater(result["track_quality"], 90)
        self.assertGreaterEqual(result["frame_track_support"], 80)
        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertTrue(result["measured"])
        self.assertTrue(result["usable"])
        self.assertAlmostEqual(result["raw_u"], 128.0, delta=1.0)
        self.assertEqual(result["projection_reject_reason"], "ok")
        self.assertGreaterEqual(result["ball_v_max_used"], 150)
        self.assertLessEqual(result["ball_v_max_used"], 210)

    def test_ball_at_left_rail_end_is_not_erased_by_edge_guard(self):
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(
                white_fixture(with_ball=True, ball_u=10), index / 60.0
            )

        self.assertEqual(result["projection_reject_reason"], "ok")
        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertAlmostEqual(result["raw_u"], 10.0, delta=2.0)

    def test_weak_contrast_ball_at_left_end_uses_right_side_rail_level(self):
        frame = np.full((180, 320, 3), (145, 140, 132), dtype=np.uint8)
        cv2.rectangle(frame, (0, 79), (304, 99), (235, 235, 235), -1)
        cv2.circle(frame, (10, 89), 8, (205, 205, 205), -1)
        cv2.circle(frame, (7, 86), 3, (230, 230, 230), -1)
        cv2.circle(frame, (13, 92), 3, (140, 140, 140), -1)

        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)

        self.assertEqual(result["projection_reject_reason"], "ok")
        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertAlmostEqual(result["raw_u"], 10.0, delta=2.0)

    def test_two_column_specular_stripe_does_not_split_ball(self):
        frame = white_fixture(with_ball=True)
        # A rail-bright reflection through the whole center band splits the
        # steel mask into two sub-minimum-width runs unless the narrow gap is
        # joined before the compact-ball width gate.
        cv2.rectangle(frame, (127, 80), (128, 98), (235, 235, 235), -1)
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)

        self.assertEqual(result["projection_reject_reason"], "ok")
        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertAlmostEqual(result["raw_u"], 128.0, delta=1.0)

    def test_local_contrast_survives_directional_lighting(self):
        frame = np.full((180, 320, 3), (135, 130, 122), dtype=np.uint8)
        for x in range(0, 305):
            level = min(255, 165 + int(round(0.30 * x)))
            cv2.line(frame, (x, 79), (x, 99), (level,) * 3, 1)
        cv2.line(frame, (0, 77), (304, 77), (155, 155, 155), 2)
        cv2.line(frame, (0, 101), (304, 101), (145, 145, 145), 2)
        # On the bright end of the rail the whole ball is above the old
        # global absolute ceiling, but it remains locally darker than the
        # neighbouring white rail.
        cv2.circle(frame, (270, 89), 8, (210, 214, 212), -1)
        cv2.circle(frame, (273, 92), 3, (145, 149, 147), -1)
        cv2.circle(frame, (267, 86), 3, (242, 246, 244), -1)

        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(frame, index / 60.0)

        self.assertGreaterEqual(result["frame_track_support"], 80)
        self.assertEqual(result["projection_reject_reason"], "ok")
        self.assertEqual(result["candidate_count"], 1)
        self.assertTrue(result["locked"])
        self.assertAlmostEqual(result["raw_u"], 270.0, delta=2.0)

    def test_white_rail_without_ball_has_no_candidate(self):
        vision = white_vision()
        result = None
        for index in range(3):
            result = vision.process(
                white_fixture(with_ball=False), index / 60.0
            )

        self.assertGreater(result["track_quality"], 90)
        self.assertEqual(result["candidate_count"], 0)
        self.assertIsNone(result["raw_u"])
        self.assertFalse(result["usable"])

    def test_bright_background_filling_roi_is_not_a_rail(self):
        frame = np.full((180, 320, 3), (235, 235, 235), dtype=np.uint8)
        cv2.circle(frame, (128, 89), 6, (75, 78, 77), -1)
        vision = white_vision()
        result = vision.process(frame, 0.0)

        self.assertEqual(result["track_quality"], 0)
        self.assertEqual(result["candidate_count"], 0)
        self.assertIsNone(result["raw_u"])
        self.assertFalse(result["usable"])

    def test_white_rail_survives_two_degree_tilt(self):
        for angle in (-2.0, 2.0):
            with self.subTest(angle=angle):
                vision = white_vision()
                result = None
                for index in range(3):
                    result = vision.process(
                        white_fixture(with_ball=True, angle=angle),
                        index / 60.0,
                    )

                self.assertGreaterEqual(result["track_quality"], 80)
                self.assertEqual(result["candidate_count"], 1)
                self.assertTrue(result["locked"])
                self.assertAlmostEqual(result["raw_u"], 128.0, delta=2.0)

    def test_missing_white_rail_fails_current_frame_support(self):
        vision = white_vision()
        for index in range(3):
            locked = vision.process(
                white_fixture(with_ball=True), index / 60.0
            )
        self.assertTrue(locked["usable"])

        no_rail = np.full((180, 320, 3), (150, 150, 150), dtype=np.uint8)
        lost = vision.process(no_rail, 3 / 60.0)
        self.assertEqual(lost["track_quality"], 0)
        self.assertFalse(lost["measured"])
        self.assertFalse(lost["usable"])


if __name__ == "__main__":
    unittest.main()
