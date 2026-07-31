"""Pure-Python pixel-to-rod calibration."""

import math


def map_known_rail_span(
    position_px,
    velocity_px_s,
    segment,
    rod_length_mm,
    minimum_span_px,
    x_sign=1.0,
):
    """Map a detected full rail span to center-relative millimetres."""
    if position_px is None or segment is None or len(segment) != 4:
        return None, None, False
    start_u = float(segment[0])
    end_u = float(segment[2])
    span_px = end_u - start_u
    if (
        not math.isfinite(span_px)
        or abs(span_px) < float(minimum_span_px)
        or float(rod_length_mm) <= 0.0
    ):
        return None, None, False
    center_u = 0.5 * (start_u + end_u)
    scale = float(x_sign) * float(rod_length_mm) / span_px
    position_px = float(position_px)
    velocity_px_s = float(velocity_px_s)
    x_mm = (position_px - center_u) * scale
    v_mm_s = velocity_px_s * scale
    low_u = min(start_u, end_u)
    high_u = max(start_u, end_u)
    saturated = position_px < low_u or position_px > high_u
    return x_mm, v_mm_s, saturated


class PiecewiseLinearCalibration:
    """Monotonic-u, piecewise-linear mapping from rod pixels to millimetres."""

    def __init__(self, points, declared_valid=False, quality=0, margin_px=0.0):
        self.points = [(float(p[0]), float(p[1])) for p in points]
        self.declared_valid = bool(declared_valid)
        self.quality = max(0, min(100, int(quality)))
        self.margin_px = max(0.0, float(margin_px))
        self.error = self._validate()
        self.valid = (
            self.declared_valid
            and self.error is None
            and self.quality > 0
        )

    @classmethod
    def from_config(cls, cfg):
        return cls(
            cfg.get("points", []),
            cfg.get("valid", False),
            cfg.get("quality", 0),
            cfg.get("extrapolate_margin_px", 0.0),
        )

    def _validate(self):
        if len(self.points) < 2:
            return "at least two calibration points are required"
        for u_value, x_value in self.points:
            if not math.isfinite(u_value) or not math.isfinite(x_value):
                return "calibration points must contain only finite numbers"
        previous_u = self.points[0][0]
        previous_x = self.points[0][1]
        x_direction = None
        for u_value, x_value in self.points[1:]:
            if u_value <= previous_u:
                return "calibration u pixels must be strictly increasing"
            x_delta = x_value - previous_x
            if x_delta == 0.0:
                return "calibration x millimetres must be strictly monotonic"
            direction = 1 if x_delta > 0.0 else -1
            if x_direction is None:
                x_direction = direction
            elif direction != x_direction:
                return "calibration x millimetres must not reverse direction"
            previous_u = u_value
            previous_x = x_value
        return None

    def _segment(self, u_value):
        for index in range(len(self.points) - 1):
            left = self.points[index]
            right = self.points[index + 1]
            if u_value <= right[0]:
                return left, right
        return self.points[-2], self.points[-1]

    def map_position(self, u_value):
        """Return (x_mm, saturated), or (None, False) when not calibrated."""
        if not self.valid:
            return None, False
        u_value = float(u_value)
        first_u = self.points[0][0]
        last_u = self.points[-1][0]
        saturated = False
        if u_value < first_u:
            saturated = True
            u_value = first_u if u_value < first_u - self.margin_px else u_value
        elif u_value > last_u:
            saturated = True
            u_value = last_u if u_value > last_u + self.margin_px else u_value
        left, right = self._segment(u_value)
        span = right[0] - left[0]
        ratio = (u_value - left[0]) / span
        return left[1] + ratio * (right[1] - left[1]), saturated

    def local_slope(self, u_value):
        """Return local dx_mm/du_px, or None when not calibrated."""
        if not self.valid:
            return None
        u_value = max(self.points[0][0], min(self.points[-1][0], float(u_value)))
        left, right = self._segment(u_value)
        return (right[1] - left[1]) / (right[0] - left[0])

    def map_velocity(self, u_value, velocity_px_s):
        slope = self.local_slope(u_value)
        if slope is None:
            return None
        return slope * float(velocity_px_s)
