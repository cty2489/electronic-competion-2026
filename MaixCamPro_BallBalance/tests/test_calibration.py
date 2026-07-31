import unittest

from calibration import PiecewiseLinearCalibration, map_known_rail_span


class CalibrationTests(unittest.TestCase):
    def test_known_rail_span_maps_center_and_velocity(self):
        x_mm, v_mm_s, saturated = map_known_rail_span(
            160.0, 20.0, (40.0, 10.0, 280.0, 10.0), 250.0, 190.0
        )
        self.assertAlmostEqual(x_mm, 0.0)
        self.assertAlmostEqual(v_mm_s, 20.0 * 250.0 / 240.0)
        self.assertFalse(saturated)

        x_mm, _, saturated = map_known_rail_span(
            290.0, 0.0, (40.0, 10.0, 280.0, 10.0), 250.0, 190.0
        )
        self.assertGreater(x_mm, 0.0)
        self.assertTrue(saturated)

    def test_disabled_until_explicitly_declared(self):
        mapping = PiecewiseLinearCalibration(
            [[0, -125], [500, 125]], declared_valid=False, quality=90
        )
        self.assertFalse(mapping.valid)
        self.assertEqual(mapping.map_position(250), (None, False))

    def test_piecewise_position_and_velocity(self):
        mapping = PiecewiseLinearCalibration(
            [[0, -100], [100, 0], [300, 50]],
            declared_valid=True,
            quality=90,
        )
        self.assertTrue(mapping.valid)
        self.assertAlmostEqual(mapping.map_position(50)[0], -50.0)
        self.assertAlmostEqual(mapping.map_position(200)[0], 25.0)
        self.assertAlmostEqual(mapping.map_velocity(200, 20), 5.0)

    def test_reversed_physical_axis_is_supported(self):
        mapping = PiecewiseLinearCalibration(
            [[0, 125], [500, -125]], declared_valid=True, quality=80
        )
        self.assertAlmostEqual(mapping.map_position(100)[0], 75.0)
        self.assertAlmostEqual(mapping.map_velocity(100, 10), -5.0)

    def test_bad_pixel_order_invalidates_calibration(self):
        mapping = PiecewiseLinearCalibration(
            [[100, 0], [50, 10]], declared_valid=True, quality=80
        )
        self.assertFalse(mapping.valid)
        self.assertIn("strictly increasing", mapping.error)

    def test_non_monotonic_physical_points_fail_closed(self):
        mapping = PiecewiseLinearCalibration(
            [[0, -100], [100, 20], [200, 10]],
            declared_valid=True,
            quality=80,
        )
        self.assertFalse(mapping.valid)
        self.assertIn("reverse direction", mapping.error)

        duplicate = PiecewiseLinearCalibration(
            [[0, -100], [100, -100], [200, 100]],
            declared_valid=True,
            quality=80,
        )
        self.assertFalse(duplicate.valid)
        self.assertIn("strictly monotonic", duplicate.error)

    def test_non_finite_points_fail_closed(self):
        for bad_value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad_value=bad_value):
                mapping = PiecewiseLinearCalibration(
                    [[0, -100], [100, bad_value]],
                    declared_valid=True,
                    quality=80,
                )
                self.assertFalse(mapping.valid)
                self.assertIn("finite", mapping.error)


if __name__ == "__main__":
    unittest.main()
