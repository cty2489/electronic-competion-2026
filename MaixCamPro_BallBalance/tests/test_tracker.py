import unittest

from tracker import AlphaBetaTracker, WrapSafeMilliseconds


CFG = {
    "alpha": 0.7,
    "beta": 0.15,
    "gate_px": 20.0,
    "min_quality": 30,
    "lock_hits": 3,
    "max_coast_frames": 2,
    "reset_after_misses": 5,
    "default_dt_s": 0.1,
    "min_dt_s": 0.01,
    "max_dt_s": 0.2,
}


class TrackerTests(unittest.TestCase):
    def test_wrap_safe_millisecond_clock(self):
        clock = WrapSafeMilliseconds()
        self.assertEqual(clock.update(0xFFFFFFF0), 0.0)
        self.assertAlmostEqual(clock.update(0x00000010), 0.032)
        self.assertAlmostEqual(clock.update(0x00000031), 0.065)

    def test_requires_consecutive_hits_then_coasts_briefly(self):
        tracker = AlphaBetaTracker(CFG)
        self.assertFalse(tracker.update(100, 80, 0.0)["usable"])
        self.assertFalse(tracker.update(101, 80, 0.1)["usable"])
        locked = tracker.update(102, 80, 0.2)
        self.assertTrue(locked["locked"])
        self.assertTrue(locked["usable"])

        coast_1 = tracker.update(None, 0, 0.3)
        coast_2 = tracker.update(None, 0, 0.4)
        lost = tracker.update(None, 0, 0.5)
        self.assertTrue(coast_1["predicted"])
        self.assertTrue(coast_2["usable"])
        self.assertFalse(lost["usable"])
        self.assertTrue(lost["reacquire"])

    def test_outlier_is_rejected_by_gate(self):
        tracker = AlphaBetaTracker(CFG)
        tracker.update(100, 90, 0.0)
        tracker.update(101, 90, 0.1)
        tracker.update(102, 90, 0.2)
        state = tracker.update(180, 90, 0.3)
        self.assertFalse(state["measured"])
        self.assertTrue(state["predicted"])
        self.assertLess(state["position"], 120)

    def test_resets_after_sustained_loss(self):
        tracker = AlphaBetaTracker(CFG)
        tracker.update(10, 90, 0.0)
        tracker.update(10, 90, 0.1)
        tracker.update(10, 90, 0.2)
        state = None
        for index in range(5):
            state = tracker.update(None, 0, 0.3 + 0.1 * index)
        self.assertIsNone(state["position"])
        self.assertFalse(state["locked"])


if __name__ == "__main__":
    unittest.main()
