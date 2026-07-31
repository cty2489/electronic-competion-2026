"""Dependency-free one-dimensional alpha-beta tracker."""


class WrapSafeMilliseconds:
    """Accumulate a monotonic second timebase from wrapping uint32 ms ticks."""

    def __init__(self):
        self.last_tick = None
        self.seconds = 0.0

    def update(self, tick_ms):
        tick = int(tick_ms) & 0xFFFFFFFF
        if self.last_tick is None:
            self.last_tick = tick
            return self.seconds
        delta_ms = (tick - self.last_tick) & 0xFFFFFFFF
        # A real frame gap must be far below half the 49.7-day uint32 range.
        # Treat a larger delta as a backwards/glitched clock, not a huge jump.
        if delta_ms <= 0x7FFFFFFF:
            self.seconds += delta_ms * 0.001
        self.last_tick = tick
        return self.seconds


class AlphaBetaTracker:
    def __init__(self, cfg):
        self.alpha = float(cfg["alpha"])
        self.beta = float(cfg["beta"])
        self.gate_px = float(cfg["gate_px"])
        self.min_quality = int(cfg["min_quality"])
        self.lock_hits = max(1, int(cfg["lock_hits"]))
        self.max_coast_frames = max(0, int(cfg["max_coast_frames"]))
        self.reset_after_misses = max(
            self.max_coast_frames + 1, int(cfg["reset_after_misses"])
        )
        self.default_dt = float(cfg["default_dt_s"])
        self.min_dt = float(cfg["min_dt_s"])
        self.max_dt = float(cfg["max_dt_s"])
        self.reset()

    def reset(self):
        self.position = None
        self.velocity = 0.0
        self.last_time_s = None
        self.hits = 0
        self.misses = 0
        self.locked = False
        self.quality = 0

    def _dt(self, now_s):
        if self.last_time_s is None:
            return self.default_dt
        dt_value = float(now_s) - self.last_time_s
        return max(self.min_dt, min(self.max_dt, dt_value))

    def predicted_position(self, now_s):
        if self.position is None:
            return None
        return self.position + self.velocity * self._dt(now_s)

    def accepts(self, measurement, now_s):
        if measurement is None or self.position is None:
            return measurement is not None
        return abs(float(measurement) - self.predicted_position(now_s)) <= self.gate_px

    def update(self, measurement, quality, now_s):
        """Advance state and return a plain dictionary for MaixPy compatibility."""
        now_s = float(now_s)
        dt_value = self._dt(now_s)
        prediction = self.predicted_position(now_s)
        measurement_ok = (
            measurement is not None
            and int(quality) >= self.min_quality
            and self.accepts(measurement, now_s)
        )

        if self.position is None:
            if measurement_ok:
                self.position = float(measurement)
                self.velocity = 0.0
                self.hits = 1
                self.misses = 0
                self.quality = int(quality)
            self.last_time_s = now_s
            self.locked = self.hits >= self.lock_hits
            return self.state(measured=measurement_ok, predicted=False)

        if measurement_ok:
            residual = float(measurement) - prediction
            self.position = prediction + self.alpha * residual
            self.velocity = self.velocity + (self.beta / dt_value) * residual
            self.hits += 1
            self.misses = 0
            self.quality = int(round(0.55 * self.quality + 0.45 * int(quality)))
            if self.hits >= self.lock_hits:
                self.locked = True
        else:
            self.position = prediction
            self.misses += 1
            self.hits = 0
            self.quality = max(0, int(round(self.quality * 0.65)))
            if self.misses > self.max_coast_frames:
                self.locked = False
            if self.misses >= self.reset_after_misses:
                self.reset()
                self.last_time_s = now_s
                return self.state(measured=False, predicted=False)

        self.last_time_s = now_s
        predicted = (not measurement_ok) and self.position is not None
        return self.state(measured=measurement_ok, predicted=predicted)

    def state(self, measured=False, predicted=False):
        usable = (
            self.locked
            and self.position is not None
            and self.misses <= self.max_coast_frames
        )
        return {
            "position": self.position,
            "velocity": self.velocity,
            "quality": self.quality,
            "locked": self.locked,
            "usable": usable,
            "measured": bool(measured),
            "predicted": bool(predicted and usable),
            "reacquire": not self.locked,
            "hits": self.hits,
            "misses": self.misses,
        }
