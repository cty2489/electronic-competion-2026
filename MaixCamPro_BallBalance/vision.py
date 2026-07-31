"""Classic-vision rod extraction, ball candidates, and temporal tracking."""

import math
import os

import cv2
import numpy as np

from calibration import PiecewiseLinearCalibration, map_known_rail_span
from tracker import AlphaBetaTracker


def _odd(value, minimum=1):
    value = max(minimum, int(value))
    return value if value % 2 else value + 1


def _largest_consecutive_run(indices):
    """Return inclusive bounds of the longest consecutive integer run."""
    if len(indices) == 0:
        return None
    best_start = int(indices[0])
    best_end = best_start
    run_start = best_start
    previous = best_start
    for item in indices[1:]:
        item = int(item)
        if item != previous + 1:
            if previous - run_start > best_end - best_start:
                best_start, best_end = run_start, previous
            run_start = item
        previous = item
    if previous - run_start > best_end - best_start:
        best_start, best_end = run_start, previous
    return best_start, best_end


def _consecutive_true_runs(values):
    """Return inclusive bounds for every consecutive true run."""
    runs = []
    start = None
    for index, value in enumerate(values):
        if bool(value):
            if start is None:
                start = index
        elif start is not None:
            runs.append((start, index - 1))
            start = None
    if start is not None:
        runs.append((start, len(values) - 1))
    return runs


def _contour_axis_segment(
    contour, vx, vy, center_u, center_v, width, height
):
    """Project a contour onto its fitted axis and return visible endpoints."""
    norm = math.hypot(vx, vy)
    if norm <= 1e-9:
        return None
    vx /= norm
    vy /= norm
    if vx < 0.0:
        vx = -vx
        vy = -vy

    points = np.asarray(contour, dtype=np.float32).reshape(-1, 2)
    if len(points) < 2:
        return None
    projections = (
        (points[:, 0] - float(center_u)) * vx
        + (points[:, 1] - float(center_v)) * vy
    )
    start_t = float(np.min(projections))
    end_t = float(np.max(projections))
    start = (
        int(round(float(center_u) + start_t * vx)),
        int(round(float(center_v) + start_t * vy)),
    )
    end = (
        int(round(float(center_u) + end_t * vx)),
        int(round(float(center_v) + end_t * vy)),
    )
    visible, start, end = cv2.clipLine(
        (0, 0, int(width), int(height)), start, end
    )
    if not visible:
        return None
    if start[0] > end[0]:
        start, end = end, start
    return (
        float(start[0]),
        float(start[1]),
        float(end[0]),
        float(end[1]),
    )


class RodExtractor:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mode = cfg.get("mode", "roi")
        if self.mode not in ("roi", "perspective"):
            raise ValueError("GEOMETRY mode must be 'roi' or 'perspective'")
        self.matrix = None
        if self.mode == "perspective":
            points = cfg.get("perspective_src_px", [])
            if len(points) != 4 or any(len(point) != 2 for point in points):
                raise ValueError("perspective mode requires four measured source points")
            width, height = [int(v) for v in cfg["perspective_size_px"]]
            if width < 2 or height < 2:
                raise ValueError("perspective output must be at least 2x2")
            source = np.float32(points)
            destination = np.float32(
                [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
            )
            self.matrix = cv2.getPerspectiveTransform(source, destination)
            self.output_size = (width, height)

    def extract(self, frame_bgr):
        if frame_bgr is None or len(frame_bgr.shape) < 2:
            raise ValueError("empty camera frame")
        if self.mode == "perspective":
            rod = cv2.warpPerspective(
                frame_bgr,
                self.matrix,
                self.output_size,
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
        else:
            x_value, y_value, width, height = [int(v) for v in self.cfg["roi_px"]]
            frame_h, frame_w = frame_bgr.shape[:2]
            if (
                x_value < 0
                or y_value < 0
                or width <= 0
                or height <= 0
                or x_value + width > frame_w
                or y_value + height > frame_h
            ):
                raise ValueError(
                    "ROI %r is outside frame %dx%d"
                    % (self.cfg["roi_px"], frame_w, frame_h)
                )
            rod = frame_bgr[y_value : y_value + height, x_value : x_value + width]
        if self.cfg.get("flip_x", False):
            rod = cv2.flip(rod, 1)
        if self.cfg.get("flip_y", False):
            rod = cv2.flip(rod, 0)
        return rod


def _blob_value(blob, method_name, item_index):
    method = getattr(blob, method_name, None)
    if callable(method):
        return method()
    return blob[item_index]


def _near_horizontal_axis(rotation):
    """Accept blob APIs that report either the long axis or its normal."""
    angle = float(rotation)
    while angle > 0.5 * math.pi:
        angle -= math.pi
    while angle < -0.5 * math.pi:
        angle += math.pi
    if angle > 0.25 * math.pi:
        angle -= 0.5 * math.pi
    elif angle < -0.25 * math.pi:
        angle += 0.5 * math.pi
    return angle


def _map_track_state(
    calibration, calibration_cfg, track, segment, track_center_u=None
):
    if track["position"] is None:
        return None, None, False, False
    if calibration.valid:
        x_mm, saturated = calibration.map_position(track["position"])
        v_mm_s = calibration.map_velocity(
            track["position"], track["velocity"]
        )
        return x_mm, v_mm_s, saturated, x_mm is not None
    if calibration_cfg.get("auto_rail_span", False):
        x_mm, v_mm_s, saturated = map_known_rail_span(
            track["position"],
            track["velocity"],
            segment,
            calibration_cfg.get("rod_length_mm", 250.0),
            calibration_cfg.get("minimum_rail_span_px", 180.0),
            calibration_cfg.get("x_sign", 1.0),
        )
        if x_mm is None and track_center_u is not None:
            nominal_span = float(
                calibration_cfg.get("nominal_rail_span_px", 230.0)
            )
            fallback_segment = (
                float(track_center_u) - 0.5 * nominal_span,
                0.0,
                float(track_center_u) + 0.5 * nominal_span,
                0.0,
            )
            x_mm, v_mm_s, saturated = map_known_rail_span(
                track["position"],
                track["velocity"],
                fallback_segment,
                calibration_cfg.get("rod_length_mm", 250.0),
                1.0,
                calibration_cfg.get("x_sign", 1.0),
            )
        return x_mm, v_mm_s, saturated, x_mm is not None
    return None, None, False, False


class NativeBallVision:
    """Maix image.find_blobs fast path; no per-frame OpenCV conversion."""

    def __init__(self, calibration_cfg, detector_cfg, tracker_cfg):
        self.calibration = PiecewiseLinearCalibration.from_config(calibration_cfg)
        self.calibration_cfg = calibration_cfg
        self.detector_cfg = detector_cfg
        self.tracker = AlphaBetaTracker(tracker_cfg)
        self.last_candidates = []

    @property
    def calibrated(self):
        return self.calibration.valid or bool(
            self.calibration_cfg.get("auto_rail_span", False)
        )

    def _find_track_line(self, blobs):
        cfg = self.detector_cfg
        candidates = []
        for blob in blobs:
            x_value = int(_blob_value(blob, "x", 0))
            y_value = int(_blob_value(blob, "y", 1))
            width = int(_blob_value(blob, "w", 2))
            height = int(_blob_value(blob, "h", 3))
            if (
                width < int(cfg["native_green_min_width"])
                or height <= 0
                or height > int(cfg["native_green_max_height"])
                or float(width) / float(height)
                < float(cfg["native_green_min_aspect_ratio"])
            ):
                continue
            rotation_method = getattr(blob, "rotation", None)
            raw_rotation = (
                float(rotation_method()) if callable(rotation_method) else 0.0
            )
            # Different OpenMV-derived implementations have historically
            # exposed either the elongated blob axis or its perpendicular.
            # The balance rail is constrained to be near-horizontal, so fold
            # both conventions onto the same physical rail direction.
            rotation = _near_horizontal_axis(raw_rotation)
            roi_x, roi_y, roi_width, roi_height = [
                int(value) for value in cfg["native_search_roi_px"]
            ]
            roi_width = max(1, roi_width)
            quality = max(
                0, min(100, int(round(100.0 * width / roi_width)))
            )
            center_u = float(_blob_value(blob, "cxf", 5))
            center_v = float(_blob_value(blob, "cyf", 6))
            slope = math.tan(rotation)
            start_u = max(roi_x, x_value)
            end_u = min(roi_x + roi_width - 1, x_value + width - 1)
            start_v = center_v + slope * (start_u - center_u)
            end_v = center_v + slope * (end_u - center_u)
            start_v = max(
                float(roi_y),
                min(float(roi_y + roi_height - 1), start_v),
            )
            end_v = max(
                float(roi_y),
                min(float(roi_y + roi_height - 1), end_v),
            )
            candidates.append(
                {
                    "cx": center_u,
                    "cy": center_v,
                    "rotation": rotation,
                    "quality": quality,
                    "width": width,
                    "segment": (
                        float(start_u),
                        float(start_v),
                        float(end_u),
                        float(end_v),
                    ),
                }
            )
        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (item["width"], item["quality"]), reverse=True
        )
        return candidates[0]

    def _candidate(self, blob, expected_u, track_line):
        cfg = self.detector_cfg
        x_value = int(_blob_value(blob, "x", 0))
        y_value = int(_blob_value(blob, "y", 1))
        width = int(_blob_value(blob, "w", 2))
        height = int(_blob_value(blob, "h", 3))
        pixels = int(_blob_value(blob, "pixels", 4))
        center_u = float(_blob_value(blob, "cxf", 5))
        center_v = float(_blob_value(blob, "cyf", 6))
        track_segment = track_line.get("segment")
        if track_segment is not None:
            start_u, _, end_u, _ = track_segment
            if center_u < min(start_u, end_u) or center_u > max(
                start_u, end_u
            ):
                return None
        if (
            pixels < int(cfg["native_min_pixels"])
            or pixels > int(cfg["native_max_pixels"])
            or width < int(cfg["native_min_width"])
            or width > int(cfg["native_max_width"])
            or height < int(cfg["native_min_height"])
            or height > int(cfg["native_max_height"])
        ):
            return None
        aspect = float(width) / max(1.0, float(height))
        if (
            aspect < float(cfg["native_min_aspect_ratio"])
            or aspect > float(cfg["native_max_aspect_ratio"])
        ):
            return None
        roundness_method = getattr(blob, "roundness", None)
        roundness = (
            float(roundness_method())
            if callable(roundness_method)
            else min(width, height) / max(1.0, float(max(width, height)))
        )
        if roundness < float(cfg["native_min_roundness"]):
            return None
        angle = float(track_line["rotation"])
        center_distance = abs(
            -math.sin(angle) * (center_u - float(track_line["cx"]))
            + math.cos(angle) * (center_v - float(track_line["cy"]))
        )
        half_band = float(cfg["native_center_half_band_px"])
        if half_band > 0.0 and center_distance > half_band:
            return None

        if expected_u is None:
            temporal_score = 0.50
        else:
            distance = abs(center_u - expected_u)
            if distance > self.tracker.gate_px:
                return None
            temporal_score = max(0.0, 1.0 - distance / self.tracker.gate_px)
        center_score = (
            1.0
            if half_band <= 0.0
            else max(0.0, 1.0 - center_distance / half_band)
        )
        aspect_score = max(0.0, 1.0 - abs(math.log(max(aspect, 1e-6))))
        density = pixels / max(1.0, float(width * height))
        components = {
            "circularity": max(0.0, min(1.0, roundness)),
            "aspect": aspect_score,
            "centerline": center_score,
            "contrast": max(0.0, min(1.0, density / 0.55)),
            "temporal": temporal_score,
        }
        weights = cfg["score_weights"]
        weight_sum = sum(float(weights[name]) for name in components)
        score = sum(
            float(weights[name]) * components[name] for name in components
        ) / max(weight_sum, 1e-9)
        if score < float(cfg["native_min_candidate_score"]):
            return None
        return {
            "u": center_u,
            "v": center_v,
            "x": x_value,
            "y": y_value,
            "w": width,
            "h": height,
            "area": pixels,
            "circularity": roundness,
            "contrast": density * 255.0,
            "score": score,
            "quality": max(0, min(100, int(round(score * 100.0)))),
        }

    def process(self, maix_image, capture_time_s, make_debug=False):
        cfg = self.detector_cfg
        search_roi = cfg["native_search_roi_px"]
        track_blobs = maix_image.find_blobs(
            thresholds=cfg["native_green_lab_thresholds"],
            invert=False,
            roi=search_roi,
            x_stride=int(cfg["native_green_x_stride"]),
            y_stride=int(cfg["native_green_y_stride"]),
            pixels_threshold=int(cfg["native_green_pixels_threshold"]),
            area_threshold=int(cfg["native_green_area_threshold"]),
            merge=True,
            margin=int(cfg["native_green_merge_margin"]),
        )
        track_line = self._find_track_line(track_blobs)
        blobs = []
        if track_line is not None:
            blobs = maix_image.find_blobs(
                thresholds=cfg["native_lab_thresholds"],
                invert=False,
                roi=search_roi,
                x_stride=int(cfg["native_x_stride"]),
                y_stride=int(cfg["native_y_stride"]),
                pixels_threshold=int(cfg["native_pixels_threshold"]),
                area_threshold=int(cfg["native_area_threshold"]),
                merge=False,
                margin=0,
            )
        # Once coast allowance is exhausted, the old position must not keep
        # gating a newly visible ball elsewhere on the rail. Reacquisition is
        # still strict and must earn lock_hits consecutive measurements.
        if (
            self.tracker.position is not None
            and not self.tracker.locked
            and self.tracker.misses > self.tracker.max_coast_frames
        ):
            self.tracker.reset()
        expected_u = (
            self.tracker.predicted_position(capture_time_s)
            if self.tracker.locked
            else None
        )
        candidates = []
        for blob in blobs:
            candidate = self._candidate(blob, expected_u, track_line)
            if candidate is not None:
                candidates.append(candidate)
        candidates.sort(key=lambda item: item["score"], reverse=True)
        self.last_candidates = candidates
        best = candidates[0] if candidates else None
        measured_u = None if best is None else best["u"]
        measured_quality = 0 if best is None else best["quality"]
        track = self.tracker.update(
            measured_u, measured_quality, capture_time_s
        )

        segment = None if track_line is None else track_line.get("segment")
        x_mm, v_mm_s, saturated, calibrated = _map_track_state(
            self.calibration,
            self.calibration_cfg,
            track,
            segment,
            None if track_line is None else track_line.get("cx"),
        )
        track_quality = 0 if track_line is None else int(track_line["quality"])
        native_rod_quality = min(
            int(cfg["native_rod_quality"]), track_quality
        )
        rod_quality = (
            min(self.calibration.quality, native_rod_quality)
            if calibrated
            else 0
        )
        usable = bool(
            track["usable"]
            and track["measured"]
            and calibrated
            and x_mm is not None
            and rod_quality > 0
        )
        if track_line is None:
            track_center_u = search_roi[0] + 0.5 * search_roi[2]
            track_center_v = search_roi[1] + 0.5 * search_roi[3]
            track_angle = 0.0
        else:
            track_center_u = float(track_line["cx"])
            track_center_v = float(track_line["cy"])
            track_angle = float(track_line["rotation"])
        half_band = int(cfg["native_center_half_band_px"])
        result = {
            "usable": usable,
            "calibrated": calibrated,
            "locked": track["locked"],
            "predicted": track["predicted"],
            "reacquire": track["reacquire"],
            "saturated": saturated,
            "x_mm": x_mm,
            "v_mm_s": v_mm_s,
            "raw_u": track["position"],
            "quality": track["quality"],
            "calibration_quality": rod_quality,
            "track_quality": native_rod_quality,
            "track_center_u": track_center_u,
            "track_center_v": track_center_v,
            "track_angle": track_angle,
            "track_segment": (
                None if track_line is None else track_line.get("segment")
            ),
            "track_band": (
                int(round(track_center_v - half_band)),
                int(round(track_center_v + half_band)),
            ),
            "measured": track["measured"],
            "candidate": best,
            "candidate_count": len(candidates),
            "misses": track["misses"],
        }
        if make_debug:
            result["debug_image"] = maix_image
        return result


class BallVision:
    def __init__(
        self,
        geometry_cfg,
        calibration_cfg,
        detector_cfg,
        tracker_cfg,
        base_dir=None,
    ):
        self.extractor = RodExtractor(geometry_cfg)
        self.calibration = PiecewiseLinearCalibration.from_config(calibration_cfg)
        self.calibration_cfg = calibration_cfg
        self.detector_cfg = detector_cfg
        self.tracker = AlphaBetaTracker(tracker_cfg)
        self.base_dir = base_dir or os.getcwd()
        self.background_gray = self._load_background(
            detector_cfg.get("background_path", "")
        )
        self.last_candidates = []
        self.last_segmentation = {}
        self.last_raw_contour_count = 0
        self.last_projection_max_column = 0
        self.last_projection_reject_reason = "none"
        self._projection_frame_index = 0
        self._projection_track = None
        self._projection_band_mask = None
        self._projection_track_misses = 0
        self._projection_pending_u = None
        self._projection_pending_hits = 0

    @property
    def calibrated(self):
        return self.calibration.valid or bool(
            self.calibration_cfg.get("auto_rail_span", False)
        )

    def _load_background(self, path):
        if not path:
            return None
        if not os.path.isabs(path):
            path = os.path.join(self.base_dir, path)
        background = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if background is None:
            raise ValueError("cannot read configured background image: %s" % path)
        return background

    def _detect_bgr_track(
        self,
        blue,
        green_channel,
        red,
        green_minus_red=None,
        green_minus_blue=None,
        frame_green_mask=None,
        rail_mode="green",
    ):
        """Locate a long green or white rail without a color-space conversion."""
        cfg = self.detector_cfg
        rail_mode = str(rail_mode).lower()
        if rail_mode not in ("green", "white"):
            raise ValueError("unsupported rail_color_mode: %s" % rail_mode)
        prefix = rail_mode + "_"
        if green_minus_red is None:
            green_minus_red = cv2.subtract(green_channel, red)
        if green_minus_blue is None:
            green_minus_blue = cv2.subtract(green_channel, blue)
        if frame_green_mask is None:
            if rail_mode != "green":
                raise ValueError("white rail detection requires a rail mask")
            frame_green_mask = cv2.bitwise_and(
                cv2.inRange(
                    green_minus_red, int(cfg["green_gr_min"]), 255
                ),
                cv2.inRange(
                    green_minus_blue, int(cfg["green_gb_min"]), 255
                ),
            )
            frame_green_mask = cv2.bitwise_and(
                frame_green_mask,
                cv2.inRange(green_channel, int(cfg["green_g_min"]), 255),
            )
        rail_mask = frame_green_mask
        close_x = _odd(
            cfg.get(prefix + "close_kernel_x", cfg.get("green_close_kernel_x", 1))
        )
        close_y = _odd(
            cfg.get(prefix + "close_kernel_y", cfg.get("green_close_kernel_y", 1))
        )
        if close_x > 1 or close_y > 1:
            rail_mask = cv2.morphologyEx(
                rail_mask,
                cv2.MORPH_CLOSE,
                cv2.getStructuringElement(
                    cv2.MORPH_RECT, (close_x, close_y)
                ),
            )

        height, width = rail_mask.shape
        contours = cv2.findContours(
            rail_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )[-2]
        rail_candidates = []
        for contour in contours:
            x_value, y_value, rail_width, rail_height = cv2.boundingRect(
                contour
            )
            if rail_mode == "white":
                # A uniformly bright crop has no observable rail boundary and
                # therefore cannot provide a trustworthy centerline. This is
                # needed when a deliberately tight ROI is thinner than the
                # configured physical-rail thickness ceiling.
                fills_entire_roi = bool(
                    x_value <= 0
                    and y_value <= 0
                    and x_value + rail_width >= width
                    and y_value + rail_height >= height
                )
                rotated_size = cv2.minAreaRect(contour)[1]
                long_side = max(
                    float(rotated_size[0]), float(rotated_size[1])
                )
                short_side = min(
                    float(rotated_size[0]), float(rotated_size[1])
                )
                contour_area = float(cv2.contourArea(contour))
                rotated_fill = contour_area / max(
                    1.0, long_side * short_side
                )
                if (
                    fills_entire_roi
                    or long_side < float(cfg["white_min_width_px"])
                    or short_side < float(cfg["white_min_thickness_px"])
                    or short_side > float(cfg["white_max_thickness_px"])
                    or long_side / max(1.0, short_side)
                    < float(cfg["white_min_aspect_ratio"])
                    or rotated_fill
                    < float(cfg["white_min_rotated_fill_ratio"])
                ):
                    continue
                rail_span = long_side
            else:
                if (
                    rail_width < int(cfg["green_min_width_px"])
                    or rail_height <= 0
                    or rail_height > int(cfg["green_max_height_px"])
                    or float(rail_width) / float(rail_height)
                    < float(cfg["green_min_aspect_ratio"])
                ):
                    continue
                rail_span = float(rail_width)
            rail_candidates.append(
                (
                    rail_span,
                    float(cv2.contourArea(contour)),
                    contour,
                    (x_value, y_value, rail_width, rail_height),
                )
            )
        if not rail_candidates:
            return None, None

        rail_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        rail_span, _, rail_contour, rail_rect = rail_candidates[0]
        if rail_mode == "white":
            # A thick rail may be clipped by the ROI at one end while tilted.
            # fitLine then follows the asymmetric visible contour instead of
            # the rail axis. minAreaRect preserves the long-axis orientation
            # and center for this rectangular physical rail.
            (
                (center_u, center_v),
                (rect_width, rect_height),
                rect_angle_deg,
            ) = cv2.minAreaRect(rail_contour)
            axis_angle_deg = float(rect_angle_deg)
            if float(rect_height) > float(rect_width):
                axis_angle_deg += 90.0
            axis_angle = math.radians(axis_angle_deg)
            vx = math.cos(axis_angle)
            vy = math.sin(axis_angle)
            if vx < 0.0:
                vx = -vx
                vy = -vy
            center_u = float(center_u)
            center_v = float(center_v)
        else:
            vx, vy, center_u, center_v = [
                float(item)
                for item in cv2.fitLine(
                    rail_contour, cv2.DIST_L2, 0, 0.01, 0.01
                ).reshape(-1)
            ]
        slope = float("inf") if abs(vx) < 1e-6 else vy / vx
        if (
            not math.isfinite(slope)
            or abs(slope)
            > float(
                cfg.get(
                    prefix + "max_abs_slope",
                    cfg["green_max_abs_slope"],
                )
            )
        ):
            return None, None
        track_segment = _contour_axis_segment(
            rail_contour,
            vx,
            vy,
            center_u,
            center_v,
            width,
            height,
        )
        if track_segment is None:
            return None, None

        half_band = max(
            1,
            int(
                cfg.get(
                    prefix + "center_half_band_px",
                    cfg["green_center_half_band_px"],
                )
            ),
        )
        left_center = center_v + slope * (0.0 - center_u)
        right_center = center_v + slope * (width - 1.0 - center_u)
        start_u, start_v, end_u, end_v = track_segment
        band_mask = np.zeros_like(rail_mask)
        band_polygon = np.array(
            [
                [int(round(start_u)), int(round(start_v - half_band))],
                [int(round(end_u)), int(round(end_v - half_band))],
                [int(round(end_u)), int(round(end_v + half_band))],
                [int(round(start_u)), int(round(start_v + half_band))],
            ],
            dtype=np.int32,
        )
        cv2.fillConvexPoly(
            band_mask,
            band_polygon,
            255,
            lineType=cv2.LINE_8,
        )
        band_height = int(
            np.max(
                np.sum(
                    band_mask,
                    axis=0,
                    dtype=np.uint16,
                )
                // 255
            )
        )
        track_quality = max(
            0, min(100, int(round(100.0 * rail_span / max(1, width))))
        )
        return band_mask, {
            "rail_mode": rail_mode,
            "track_quality": track_quality,
            "centerline_u": center_u,
            "centerline_v": center_v,
            "centerline_slope": slope,
            "track_segment": track_segment,
            "track_half_band": half_band,
            "track_band_height": band_height,
            "track_band": (left_center, right_center),
            # Kept for compatibility with the existing result/log schema.
            "green_pixels": int(cv2.countNonZero(rail_mask)),
            "rail_pixels": int(cv2.countNonZero(rail_mask)),
            "steel_pixels": 0,
            "rail_rect": rail_rect,
        }

    def _green_projection_mask(self, rod_bgr):
        """Build the compact steel mask inside a green or white rail."""
        if rod_bgr is None or len(rod_bgr.shape) != 3:
            raise ValueError("green_projection mode requires a BGR rod view")
        cfg = self.detector_cfg
        rail_mode = str(cfg.get("rail_color_mode", "green")).lower()
        if rail_mode not in ("green", "white"):
            raise ValueError("unsupported rail_color_mode: %s" % rail_mode)
        if (
            self._projection_track is not None
            and self._projection_track.get("rail_mode", "green") != rail_mode
        ):
            self._projection_track = None
            self._projection_band_mask = None
            self._projection_track_misses = 0

        blue, green_channel, red = cv2.split(rod_bgr)
        maximum = cv2.max(cv2.max(blue, green_channel), red)
        green_minus_red = cv2.subtract(green_channel, red)
        green_minus_blue = cv2.subtract(green_channel, blue)
        minimum = None
        chroma = None
        if rail_mode == "white":
            minimum = cv2.min(cv2.min(blue, green_channel), red)
            chroma = cv2.subtract(maximum, minimum)
            frame_rail_mask = cv2.bitwise_and(
                cv2.inRange(
                    minimum, int(cfg["white_v_min"]), 255
                ),
                cv2.inRange(
                    chroma, 0, int(cfg["white_chroma_max"])
                ),
            )
        else:
            frame_rail_mask = cv2.bitwise_and(
                cv2.inRange(
                    green_minus_red, int(cfg["green_gr_min"]), 255
                ),
                cv2.inRange(
                    green_minus_blue, int(cfg["green_gb_min"]), 255
                ),
            )
            frame_rail_mask = cv2.bitwise_and(
                frame_rail_mask,
                cv2.inRange(
                    green_channel, int(cfg["green_g_min"]), 255
                ),
            )

        refresh_every = max(
            1,
            int(
                cfg.get(
                    rail_mode + "_refresh_every_n_frames",
                    cfg.get("green_refresh_every_n_frames", 1),
                )
            ),
        )
        refresh_track = (
            self._projection_track is None
            or self._projection_frame_index % refresh_every == 0
        )
        if refresh_track:
            new_band_mask, new_track = self._detect_bgr_track(
                blue,
                green_channel,
                red,
                green_minus_red,
                green_minus_blue,
                frame_rail_mask,
                rail_mode=rail_mode,
            )
            if new_track is not None and new_band_mask is not None:
                self._projection_band_mask = new_band_mask
                self._projection_track = new_track
                self._projection_track_misses = 0
            else:
                self._projection_track_misses += 1
                max_hold = max(
                    0,
                    int(
                        cfg.get(
                            rail_mode + "_track_hold_refreshes",
                            cfg.get("green_track_hold_refreshes", 0),
                        )
                    ),
                )
                if self._projection_track_misses > max_hold:
                    self._projection_band_mask = None
                    self._projection_track = None
        self._projection_frame_index += 1

        height, width = green_channel.shape
        if (
            self._projection_track is None
            or self._projection_band_mask is None
        ):
            return np.zeros((height, width), dtype=np.uint8), {
                "track_quality": 0,
                "centerline_u": 0.5 * (width - 1),
                "centerline_v": 0.5 * (height - 1),
                "centerline_slope": 0.0,
                "track_half_band": 0,
                "track_band_height": 0,
                "track_band": None,
                "rail_mode": rail_mode,
                "green_pixels": 0,
                "rail_pixels": 0,
                "steel_pixels": 0,
                "ball_v_max_used": 0,
                "track_refresh_misses": self._projection_track_misses,
                "frame_track_support": 0,
            }, maximum

        segmentation = dict(self._projection_track)
        if self._projection_track_misses > 0:
            decay = max(
                0.0,
                min(
                    1.0,
                    float(
                        cfg.get(
                            rail_mode + "_track_quality_decay",
                            cfg.get("green_track_quality_decay", 1.0),
                        )
                    ),
                ),
            )
            segmentation["track_quality"] = max(
                0,
                min(
                    100,
                    int(
                        round(
                            int(segmentation["track_quality"])
                            * decay ** self._projection_track_misses
                        )
                    ),
                ),
            )
        segmentation["track_refresh_misses"] = self._projection_track_misses

        if rail_mode == "white":
            rail_band = cv2.bitwise_and(
                frame_rail_mask, self._projection_band_mask
            )
            rail_level = float(cv2.mean(maximum, mask=rail_band)[0])
            if rail_level > 0.0:
                adaptive_v_max = int(
                    round(
                        rail_level
                        - float(cfg["white_ball_contrast_margin"])
                    )
                )
            else:
                adaptive_v_max = int(cfg["white_ball_v_max"])
            ball_v_max = max(
                int(cfg["white_ball_v_max_floor"]),
                min(int(cfg["white_ball_v_max"]), adaptive_v_max),
            )
            local_kernel_x = max(
                3, int(cfg.get("white_ball_local_kernel_x", 31))
            )
            if local_kernel_x % 2 == 0:
                local_kernel_x += 1
            local_kernel_x = min(
                local_kernel_x,
                maximum.shape[1]
                if maximum.shape[1] % 2 == 1
                else maximum.shape[1] - 1,
            )
            luminance = cv2.cvtColor(rod_bgr, cv2.COLOR_BGR2GRAY)
            right_rail_level = cv2.blur(
                luminance,
                (local_kernel_x, 1),
                anchor=(0, 0),
                borderType=cv2.BORDER_REPLICATE,
            )
            left_rail_level = cv2.blur(
                luminance,
                (local_kernel_x, 1),
                anchor=(local_kernel_x - 1, 0),
                borderType=cv2.BORDER_REPLICATE,
            )
            # A centred average fails at a rail endpoint because the missing
            # side contains background/ball pixels and drags the reference
            # below the steel body. Compare both one-sided rail averages and
            # keep the brighter one: the left endpoint then uses rail pixels
            # on its right, while the right endpoint uses pixels on its left.
            local_rail_level = cv2.max(
                left_rail_level, right_rail_level
            )
            local_darkness = cv2.subtract(
                local_rail_level, luminance
            )
            relative_dark = cv2.inRange(
                local_darkness,
                int(cfg.get("white_ball_local_contrast_min", 10)),
                255,
            )
            relative_value = cv2.inRange(
                luminance,
                int(cfg["white_ball_v_min"]),
                int(cfg.get("white_ball_relative_v_max", 252)),
            )
            relative_chroma = cv2.inRange(
                chroma,
                0,
                int(
                    cfg.get(
                        "white_ball_relative_chroma_max",
                        cfg["white_ball_chroma_max"],
                    )
                ),
            )
            relative_mask = cv2.bitwise_and(
                relative_dark, relative_value
            )
            relative_mask = cv2.bitwise_and(
                relative_mask, relative_chroma
            )
            # Use only local contrast on the white mechanism. In the live
            # left-end capture the absolute brightness path classified the
            # entire dim white-rail section as steel, merging the real ball
            # into a 55 px run. The local path keeps the 17 px sphere while
            # following the illumination gradient along the rail.
            mask = relative_mask
            segmentation["ball_v_max_used"] = ball_v_max
        else:
            excess_green = cv2.add(
                green_minus_red, green_minus_blue
            )
            not_green = cv2.inRange(
                excess_green, 0, int(cfg["steel_excess_green_max"])
            )
            bounded_value = cv2.inRange(
                maximum,
                int(cfg.get("steel_v_min", 0)),
                int(cfg["steel_v_max"]),
            )
            mask = cv2.bitwise_and(not_green, bounded_value)
            segmentation["ball_v_max_used"] = int(cfg["steel_v_max"])
        mask = cv2.bitwise_and(mask, self._projection_band_mask)

        rail_x, _, rail_width, _ = [
            int(value) for value in segmentation["rail_rect"]
        ]
        rail_left = max(0, rail_x)
        rail_right = min(green_channel.shape[1], rail_x + rail_width)
        band_roi = self._projection_band_mask[:, rail_left:rail_right]
        rail_roi = frame_rail_mask[:, rail_left:rail_right]
        band_counts = (
            np.sum(band_roi, axis=0, dtype=np.uint16) // 255
        )
        rail_counts = (
            np.sum(
                cv2.bitwise_and(rail_roi, band_roi),
                axis=0,
                dtype=np.uint16,
            )
            // 255
        )
        min_pixel_fraction = max(
            0.0,
            min(
                1.0,
                float(
                    cfg.get(
                        rail_mode + "_support_min_pixel_fraction",
                        cfg.get("green_support_min_pixel_fraction", 0.0),
                    )
                ),
            ),
        )
        supported = (band_counts > 0) & (
            rail_counts >= band_counts * min_pixel_fraction
        )
        frame_support = (
            0.0
            if len(supported) == 0
            else float(np.count_nonzero(supported)) / len(supported)
        )
        segmentation["frame_track_support"] = max(
            0, min(100, int(round(100.0 * frame_support)))
        )
        if frame_support < float(
            cfg.get(
                rail_mode + "_support_min_columns_ratio",
                cfg.get("green_support_min_columns_ratio", 0.0),
            )
        ):
            segmentation["track_quality"] = 0
            segmentation["steel_pixels"] = 0
            return np.zeros_like(green_channel), segmentation, maximum

        segmentation["steel_pixels"] = int(cv2.countNonZero(mask))
        return mask, segmentation, maximum

    def _find_projection_candidates(
        self, mask, expected_u, segmentation, value_image=None
    ):
        """Find compact high-density steel runs without 2-D contours."""
        cfg = self.detector_cfg
        if int(segmentation.get("track_quality", 0)) <= 0:
            self.last_raw_contour_count = 0
            self.last_projection_max_column = 0
            self.last_projection_reject_reason = "track"
            return []

        # The mask contains 0 or 255, so integer division gives exact hit
        # counts while avoiding a second boolean image allocation.
        column_counts = (
            np.sum(mask, axis=0, dtype=np.uint16) // 255
        ).astype(np.int16)
        self.last_projection_max_column = (
            int(np.max(column_counts)) if len(column_counts) else 0
        )
        acquire_min_column = int(cfg["projection_min_column_pixels"])
        tracking_hysteresis = bool(
            expected_u is not None and self.tracker.locked
        )
        effective_gate = self.tracker.gate_px
        if tracking_hysteresis:
            effective_gate = min(
                effective_gate,
                float(
                    cfg.get(
                        "projection_locked_gate_px",
                        self.tracker.gate_px,
                    )
                ),
            )
        min_column = acquire_min_column
        active = column_counts >= acquire_min_column
        if tracking_hysteresis:
            min_column = int(
                cfg.get(
                    "projection_track_min_column_pixels",
                    acquire_min_column,
                )
            )
            columns = np.arange(mask.shape[1], dtype=np.float32)
            near_prediction = (
                np.abs(columns - float(expected_u)) <= effective_gate
            )
            active |= (column_counts >= min_column) & near_prediction

        rail_rect = segmentation.get("rail_rect")
        if rail_rect is not None:
            rail_x, _, rail_width, _ = [int(value) for value in rail_rect]
            edge_margin = max(
                0, int(cfg.get("projection_rail_edge_margin_px", 0))
            )
            left = max(0, rail_x + edge_margin)
            right = min(mask.shape[1], rail_x + rail_width - edge_margin)
            active[:left] = False
            active[right:] = False

        max_gap = int(
            cfg.get(
                "projection_fill_max_column_gap",
                1
                if cfg.get("projection_fill_single_column_gap", False)
                else 0,
            )
        )
        max_gap = max(0, min(4, max_gap))
        if max_gap > 0 and len(active) >= max_gap + 2:
            original = active.copy()
            for gap_width in range(1, max_gap + 1):
                bridged = (
                    original[: -(gap_width + 1)]
                    & original[gap_width + 1 :]
                )
                for offset in range(1, gap_width + 1):
                    active[
                        offset : offset + len(bridged)
                    ] |= bridged

        runs = _consecutive_true_runs(active)
        self.last_raw_contour_count = len(runs)
        deepest_reject_stage = 0
        deepest_reject_reason = "column"
        candidates = []
        rail_mode = str(segmentation.get("rail_mode", "green")).lower()
        min_width = int(
            cfg.get(
                rail_mode + "_min_diameter_px",
                cfg["min_diameter_px"],
            )
        )
        max_width = int(
            cfg.get(
                rail_mode + "_max_diameter_px",
                cfg["max_diameter_px"],
            )
        )
        min_area = (
            float(
                cfg.get(
                    "projection_track_min_area_px", cfg["min_area_px"]
                )
            )
            if tracking_hysteresis
            else float(cfg["min_area_px"])
        )
        max_area = float(
            cfg.get(rail_mode + "_max_area_px", cfg["max_area_px"])
        )
        min_peak = (
            int(
                cfg.get(
                    "projection_track_min_peak_pixels",
                    cfg["projection_min_peak_pixels"],
                )
            )
            if tracking_hysteresis
            else int(cfg["projection_min_peak_pixels"])
        )
        minimum_score = (
            float(
                cfg.get(
                    "projection_track_min_candidate_score",
                    cfg["min_candidate_score"],
                )
            )
            if tracking_hysteresis
            else float(
                cfg.get(
                    "projection_acquire_min_candidate_score",
                    cfg["min_candidate_score"],
                )
            )
        )
        band_height = max(
            1,
            int(
                segmentation.get(
                    "track_band_height",
                    2 * int(segmentation.get("track_half_band", 0)) + 1,
                )
            ),
        )

        for start, end in runs:
            width = end - start + 1
            if width < min_width or width > max_width:
                if deepest_reject_stage <= 1:
                    deepest_reject_stage = 1
                    deepest_reject_reason = "width"
                continue
            values = column_counts[start : end + 1]
            peak = int(np.max(values))
            area = float(np.sum(values, dtype=np.int32))
            if (
                peak < min_peak
                or area < min_area
                or area > max_area
            ):
                if deepest_reject_stage <= 2:
                    deepest_reject_stage = 2
                    deepest_reject_reason = "peakarea"
                continue
            edge_ratio = float(values[0] + values[-1]) / max(
                1.0, 2.0 * peak
            )
            fill_ratio = area / max(1.0, float(width * peak))
            symmetry = max(
                0.0,
                1.0
                - float(
                    np.mean(
                        np.abs(
                            values.astype(np.int16)
                            - values[::-1].astype(np.int16)
                        )
                    )
                )
                / max(1.0, float(peak)),
            )
            if (
                edge_ratio
                > float(cfg.get("projection_max_edge_ratio", 1.0))
                or fill_ratio
                > float(cfg.get("projection_max_fill_ratio", 1.0))
                or symmetry
                < float(cfg.get("projection_min_symmetry", 0.0))
            ):
                if deepest_reject_stage <= 3:
                    deepest_reject_stage = 3
                    deepest_reject_reason = "shape"
                continue

            # The run midpoint is less sensitive than a brightness-weighted
            # centroid to a specular highlight moving across the steel ball.
            center_u = 0.5 * (start + end)
            center_v = float(segmentation["centerline_v"]) + float(
                segmentation.get("centerline_slope", 0.0)
            ) * (center_u - float(segmentation["centerline_u"]))

            value_range = 255.0
            if value_image is not None:
                half_band = int(segmentation.get("track_half_band", 0))
                top = max(0, int(math.floor(center_v - half_band)))
                bottom = min(
                    value_image.shape[0],
                    int(math.ceil(center_v + half_band)) + 1,
                )
                value_roi = value_image[top:bottom, start : end + 1]
                mask_roi = mask[top:bottom, start : end + 1]
                minimum_value, maximum_value, _, _ = cv2.minMaxLoc(
                    value_roi, mask_roi
                )
                value_range = float(maximum_value - minimum_value)
                minimum_value_range = float(
                    cfg.get(
                        rail_mode + "_projection_min_value_range",
                        cfg.get("projection_min_value_range", 0),
                    )
                )
                if value_range < minimum_value_range:
                    if deepest_reject_stage <= 4:
                        deepest_reject_stage = 4
                        deepest_reject_reason = "texture"
                    continue

            if expected_u is None:
                temporal_score = 0.50
            else:
                distance = abs(center_u - expected_u)
                if distance > effective_gate:
                    if deepest_reject_stage <= 5:
                        deepest_reject_stage = 5
                        deepest_reject_reason = "gate"
                    continue
                temporal_score = max(
                    0.0, 1.0 - distance / effective_gate
                )

            strength_denominator = max(1, band_height - min_column)
            strength_score = max(
                0.0,
                min(
                    1.0,
                    float(peak - min_column) / strength_denominator,
                ),
            )
            area_score = max(
                0.0,
                min(
                    1.0,
                    (area - min_area) / max(1.0, max_area - min_area),
                ),
            )
            expected_width = 0.5 * (min_width + max_width)
            width_score = max(
                0.0,
                1.0
                - abs(width - expected_width)
                / max(1.0, expected_width),
            )
            score = (
                0.45 * strength_score
                + 0.25 * area_score
                + 0.15 * width_score
                + 0.15 * temporal_score
            )
            if score < minimum_score:
                if deepest_reject_stage <= 6:
                    deepest_reject_stage = 6
                    deepest_reject_reason = "score"
                continue

            height = width
            candidates.append(
                {
                    "u": center_u,
                    "v": center_v,
                    "x": start,
                    "y": int(round(center_v - 0.5 * height)),
                    "w": width,
                    "h": height,
                    "area": area,
                    # A one-dimensional detector has no contour perimeter.
                    # width_score is exposed as a conservative shape proxy.
                    "circularity": width_score,
                    "contrast": 255.0 * peak / band_height,
                    "score": score,
                    "quality": max(
                        0, min(100, int(round(score * 100.0)))
                    ),
                    "peak": peak,
                    "value_range": value_range,
                    "edge_ratio": edge_ratio,
                    "fill_ratio": fill_ratio,
                    "symmetry": symmetry,
                }
            )
        self.last_projection_reject_reason = (
            "ok" if candidates else deepest_reject_reason
        )
        candidates.sort(key=lambda item: item["score"], reverse=True)
        return candidates

    def _green_track_response(self, rod_bgr):
        """Fast real-scene segmentation for steel in a saturated green rail."""
        if rod_bgr is None or len(rod_bgr.shape) != 3:
            raise ValueError("green_track mode requires a BGR rod view")
        cfg = self.detector_cfg
        hsv = cv2.cvtColor(rod_bgr, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(
            hsv,
            np.array(
                [
                    int(cfg["green_h_min"]),
                    int(cfg["green_s_min"]),
                    int(cfg["green_v_min"]),
                ],
                dtype=np.uint8,
            ),
            np.array(
                [int(cfg["green_h_max"]), 255, 255], dtype=np.uint8
            ),
        )
        close_x = _odd(cfg.get("green_close_kernel_x", 1))
        close_y = _odd(cfg.get("green_close_kernel_y", 1))
        if close_x > 1 or close_y > 1:
            green = cv2.morphologyEx(
                green,
                cv2.MORPH_CLOSE,
                cv2.getStructuringElement(
                    cv2.MORPH_RECT, (close_x, close_y)
                ),
            )

        height, width = green.shape
        contours = cv2.findContours(
            green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )[-2]
        rail_candidates = []
        for contour in contours:
            x_value, y_value, rail_width, rail_height = cv2.boundingRect(
                contour
            )
            if (
                rail_width < int(cfg["green_min_width_px"])
                or rail_height <= 0
                or rail_height > int(cfg["green_max_height_px"])
                or float(rail_width) / float(rail_height)
                < float(cfg["green_min_aspect_ratio"])
            ):
                continue
            rail_candidates.append(
                (
                    rail_width,
                    float(cv2.contourArea(contour)),
                    contour,
                    (x_value, y_value, rail_width, rail_height),
                )
            )
        if not rail_candidates:
            zeros = np.zeros_like(green)
            return zeros, zeros, {
                "track_quality": 0,
                "centerline_u": 0.5 * (width - 1),
                "centerline_v": 0.5 * (height - 1),
                "centerline_slope": 0.0,
                "track_half_band": 0,
                "track_band": None,
                "green_pixels": int(cv2.countNonZero(green)),
                "steel_pixels": 0,
            }

        rail_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        rail_width, _, rail_contour, rail_rect = rail_candidates[0]
        vx, vy, center_u, center_v = [
            float(item)
            for item in cv2.fitLine(
                rail_contour, cv2.DIST_L2, 0, 0.01, 0.01
            ).reshape(-1)
        ]
        if abs(vx) < 1e-6:
            slope = float("inf")
        else:
            slope = vy / vx
        if (
            not math.isfinite(slope)
            or abs(slope) > float(cfg["green_max_abs_slope"])
        ):
            zeros = np.zeros_like(green)
            return zeros, zeros, {
                "track_quality": 0,
                "centerline_u": 0.5 * (width - 1),
                "centerline_v": 0.5 * (height - 1),
                "centerline_slope": 0.0,
                "track_half_band": 0,
                "track_band": None,
                "green_pixels": int(cv2.countNonZero(green)),
                "steel_pixels": 0,
            }

        half_band = max(1, int(cfg["green_center_half_band_px"]))
        columns = np.arange(width, dtype=np.float32)
        center_rows = center_v + slope * (columns - center_u)
        rows = np.arange(height, dtype=np.float32).reshape(-1, 1)
        band_mask = np.asarray(
            np.abs(rows - center_rows.reshape(1, -1)) <= half_band,
            dtype=np.uint8,
        )
        band_mask *= 255

        track_quality = max(
            0, min(100, int(round(100.0 * rail_width / max(1, width))))
        )

        _, saturation, value = cv2.split(hsv)
        low_saturation = cv2.inRange(
            saturation, 0, max(0, int(cfg["steel_s_max"]) - 1)
        )
        bounded_value = cv2.inRange(
            value,
            max(0, int(cfg.get("steel_v_min", 0))),
            max(0, int(cfg["steel_v_max"])),
        )
        mask = cv2.bitwise_and(low_saturation, bounded_value)
        mask = cv2.bitwise_and(mask, band_mask)
        # Contrast response is used only for candidate scoring; segmentation
        # itself is the measured S/V predicate above.
        response = cv2.subtract(np.full_like(saturation, 255), saturation)
        response = cv2.bitwise_and(response, band_mask)
        left_center = float(center_rows[0])
        right_center = float(center_rows[-1])
        return response, mask, {
            "track_quality": track_quality,
            "centerline_u": center_u,
            "centerline_v": center_v,
            "centerline_slope": slope,
            "track_half_band": half_band,
            "track_band": (
                left_center,
                right_center,
            ),
            "green_pixels": int(cv2.countNonZero(green)),
            "steel_pixels": int(cv2.countNonZero(mask)),
            "rail_rect": rail_rect,
        }

    def _response(self, gray, rod_bgr=None):
        cfg = self.detector_cfg
        mode = cfg.get("segmentation_mode", "local_contrast")
        if mode == "green_track":
            response, mask, segmentation = self._green_track_response(rod_bgr)
        else:
            blur_size = _odd(cfg.get("blur_kernel", 1))
            work = cv2.GaussianBlur(gray, (blur_size, blur_size), 0)
            segmentation = {
                "track_quality": 100,
                "centerline_u": 0.5 * (gray.shape[1] - 1),
                "centerline_v": 0.5 * (gray.shape[0] - 1),
                "centerline_slope": 0.0,
                "track_half_band": 0,
                "track_band": (0, gray.shape[0] - 1),
                "green_pixels": 0,
                "steel_pixels": 0,
            }

        local_response = None
        if mode in ("local_contrast", "hybrid"):
            local_size = _odd(cfg.get("local_kernel", 31), 3)
            # A box-filter local mean detects both bright and dark steel-ball
            # structure with linear-time separable filtering. The previous
            # large-kernel top-hat + black-hat pair was prohibitively slow on
            # MaixCAM-Pro's RISC-V CPU.
            local_mean = cv2.blur(work, (local_size, local_size))
            local_response = cv2.absdiff(work, local_mean)

        background_response = None
        if mode in ("background", "hybrid"):
            if self.background_gray is None:
                raise ValueError(
                    "segmentation mode '%s' requires background_path" % mode
                )
            if self.background_gray.shape != gray.shape:
                raise ValueError(
                    "background shape %r does not match rod view %r"
                    % (self.background_gray.shape, gray.shape)
                )
            background_response = cv2.absdiff(work, self.background_gray)

        if mode == "green_track":
            threshold = None
        elif mode == "local_contrast":
            response = local_response
            threshold = int(cfg["local_threshold"])
        elif mode == "background":
            response = background_response
            threshold = int(cfg["background_threshold"])
        elif mode == "hybrid":
            response = cv2.max(local_response, background_response)
            threshold = min(
                int(cfg["local_threshold"]), int(cfg["background_threshold"])
            )
        else:
            raise ValueError("unknown segmentation_mode: %s" % mode)

        if threshold is not None:
            _, mask = cv2.threshold(
                response, threshold, 255, cv2.THRESH_BINARY
            )
        line_width = int(cfg.get("remove_horizontal_lines_px", 0))
        if line_width > 1:
            line_width = _odd(line_width, 3)
            horizontal_kernel = cv2.getStructuringElement(
                cv2.MORPH_RECT, (line_width, 1)
            )
            horizontal = cv2.morphologyEx(
                mask, cv2.MORPH_OPEN, horizontal_kernel
            )
            mask = cv2.bitwise_and(mask, cv2.bitwise_not(horizontal))
        open_size = _odd(cfg.get("open_kernel", 1))
        close_size = _odd(cfg.get("close_kernel", 1))
        if open_size > 1:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (open_size, open_size)
            )
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        if close_size > 1:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (close_size, close_size)
            )
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        return response, mask, segmentation

    def _candidate_score(
        self,
        contour,
        response,
        view_shape,
        expected_u,
        tracker_gate,
        segmentation,
    ):
        cfg = self.detector_cfg
        area = float(cv2.contourArea(contour))
        if area < float(cfg["min_area_px"]) or area > float(cfg["max_area_px"]):
            return None
        x_value, y_value, width, height = cv2.boundingRect(contour)
        if (
            width < int(cfg["min_diameter_px"])
            or height < int(cfg["min_diameter_px"])
            or width > int(cfg["max_diameter_px"])
            or height > int(cfg["max_diameter_px"])
        ):
            return None
        aspect = float(width) / float(height)
        if (
            aspect < float(cfg["min_aspect_ratio"])
            or aspect > float(cfg["max_aspect_ratio"])
        ):
            return None
        perimeter = float(cv2.arcLength(contour, True))
        circularity = 0.0 if perimeter <= 0.0 else 4.0 * math.pi * area / (
            perimeter * perimeter
        )
        if circularity < float(cfg["min_circularity"]):
            return None

        moments = cv2.moments(contour)
        if abs(moments["m00"]) < 1e-9:
            center_u = x_value + 0.5 * width
            center_v = y_value + 0.5 * height
        else:
            center_u = moments["m10"] / moments["m00"]
            center_v = moments["m01"] / moments["m00"]

        half_band = int(cfg.get("centerline_half_band_px", 0))
        line_center_v = float(segmentation["centerline_v"]) + float(
            segmentation.get("centerline_slope", 0.0)
        ) * (
            center_u
            - float(
                segmentation.get(
                    "centerline_u", 0.5 * (int(view_shape[1]) - 1)
                )
            )
        )
        center_distance = abs(center_v - line_center_v)
        if half_band > 0 and center_distance > half_band:
            return None

        center_score = (
            1.0
            if half_band <= 0
            else max(0.0, 1.0 - center_distance / float(half_band))
        )
        aspect_score = max(0.0, 1.0 - abs(math.log(max(aspect, 1e-6))))
        circularity_score = max(0.0, min(1.0, circularity))

        # Allocate only a candidate-sized mask. A full-frame mask for every
        # contour makes cluttered frames scale as candidates * frame area.
        response_roi = response[
            y_value : y_value + height,
            x_value : x_value + width,
        ]
        contour_mask = np.zeros((height, width), dtype=np.uint8)
        local_contour = contour.copy()
        local_contour[:, 0, 0] -= x_value
        local_contour[:, 0, 1] -= y_value
        cv2.drawContours(contour_mask, [local_contour], -1, 255, -1)
        contrast_mean = float(cv2.mean(response_roi, mask=contour_mask)[0])
        contrast_score = max(0.0, min(1.0, contrast_mean / 96.0))

        if expected_u is None:
            temporal_score = 0.50
        else:
            distance = abs(center_u - expected_u)
            if distance > tracker_gate:
                return None
            temporal_score = max(0.0, 1.0 - distance / tracker_gate)

        components = {
            "circularity": circularity_score,
            "aspect": aspect_score,
            "centerline": center_score,
            "contrast": contrast_score,
            "temporal": temporal_score,
        }
        weights = cfg["score_weights"]
        weight_sum = sum(float(weights[name]) for name in components)
        score = sum(
            float(weights[name]) * components[name] for name in components
        ) / max(weight_sum, 1e-9)
        return {
            "u": center_u,
            "v": center_v,
            "x": x_value,
            "y": y_value,
            "w": width,
            "h": height,
            "area": area,
            "circularity": circularity,
            "contrast": contrast_mean,
            "score": score,
            "quality": max(0, min(100, int(round(score * 100.0)))),
        }

    def _find_candidates(self, response, mask, expected_u, segmentation):
        contours_result = cv2.findContours(
            mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        contours = contours_result[-2]
        self.last_raw_contour_count = len(contours)
        candidates = []
        for contour in contours:
            candidate = self._candidate_score(
                contour,
                response,
                mask.shape,
                expected_u,
                self.tracker.gate_px,
                segmentation,
            )
            if (
                candidate is not None
                and candidate["score"]
                >= float(self.detector_cfg["min_candidate_score"])
            ):
                candidates.append(candidate)
        candidates.sort(key=lambda item: item["score"], reverse=True)
        return candidates

    def process(self, frame_bgr, capture_time_s, make_debug=False):
        rod = self.extractor.extract(frame_bgr)
        segmentation_mode = self.detector_cfg.get(
            "segmentation_mode", "local_contrast"
        )
        if (
            segmentation_mode in ("green_track", "green_projection")
            and len(rod.shape) == 3
        ):
            # The HSV path does not consume grayscale. Keep a zero-copy
            # single-channel view only to preserve the common response API.
            gray = rod[:, :, 0]
        else:
            gray = (
                cv2.cvtColor(rod, cv2.COLOR_BGR2GRAY)
                if len(rod.shape) == 3
                else rod
            )
        # Drop a stale association as soon as the brief coast period ends.
        # A newly visible ball can then reacquire anywhere on the rail, while
        # lock_hits still prevents a one-frame false target becoming VALID.
        if (
            self.tracker.position is not None
            and not self.tracker.locked
            and self.tracker.misses > self.tracker.max_coast_frames
        ):
            self.tracker.reset()
        expected_u = (
            self.tracker.predicted_position(capture_time_s)
            if self.tracker.locked
            else None
        )
        if segmentation_mode == "green_projection":
            mask, segmentation, value_image = self._green_projection_mask(
                rod
            )
            candidates = self._find_projection_candidates(
                mask, expected_u, segmentation, value_image
            )
        else:
            response, mask, segmentation = self._response(gray, rod)
            candidates = self._find_candidates(
                response, mask, expected_u, segmentation
            )
        ambiguous = False
        if candidates and segmentation_mode == "green_projection":
            if expected_u is not None and self.tracker.locked:
                candidates.sort(
                    key=lambda item: (
                        abs(float(item["u"]) - float(expected_u)),
                        -float(item["score"]),
                    )
                )
                if len(candidates) >= 2:
                    first_distance = abs(
                        float(candidates[0]["u"]) - float(expected_u)
                    )
                    second_distance = abs(
                        float(candidates[1]["u"]) - float(expected_u)
                    )
                    ambiguous = bool(
                        abs(second_distance - first_distance)
                        <= float(
                            self.detector_cfg.get(
                                "projection_ambiguity_distance_px", 0.0
                            )
                        )
                        and abs(
                            float(candidates[0]["score"])
                            - float(candidates[1]["score"])
                        )
                        <= float(
                            self.detector_cfg.get(
                                "projection_ambiguity_score_margin", 0.0
                            )
                        )
                    )
            else:
                candidates.sort(
                    key=lambda item: float(item["score"]), reverse=True
                )
                if len(candidates) >= 2:
                    ambiguous = bool(
                        float(candidates[0]["score"])
                        - float(candidates[1]["score"])
                        < float(
                            self.detector_cfg.get(
                                "projection_acquire_score_margin", 0.0
                            )
                        )
                    )
        self.last_segmentation = segmentation
        self.last_candidates = candidates
        best = None if ambiguous or not candidates else candidates[0]
        measurement_best = best
        jump_pending = False
        if segmentation_mode == "green_projection":
            if best is None:
                self._projection_pending_u = None
                self._projection_pending_hits = 0
            elif expected_u is not None and self.tracker.locked:
                innovation = abs(float(best["u"]) - float(expected_u))
                inner_gate = float(
                    self.detector_cfg.get(
                        "projection_inner_gate_px",
                        self.tracker.gate_px,
                    )
                )
                if innovation > inner_gate:
                    jump_pending = True
                    consistency = float(
                        self.detector_cfg.get(
                            "projection_jump_consistency_px", 0.0
                        )
                    )
                    if (
                        self._projection_pending_u is not None
                        and abs(
                            float(best["u"])
                            - float(self._projection_pending_u)
                        )
                        <= consistency
                    ):
                        self._projection_pending_hits += 1
                        self._projection_pending_u = 0.5 * (
                            float(self._projection_pending_u)
                            + float(best["u"])
                        )
                    else:
                        self._projection_pending_u = float(best["u"])
                        self._projection_pending_hits = 1
                    if self._projection_pending_hits >= max(
                        2,
                        int(
                            self.detector_cfg.get(
                                "projection_jump_confirm_frames", 2
                            )
                        ),
                    ):
                        # Seed a fresh lock at the confirmed new location.
                        # This frame is measured but not yet control-usable.
                        self.tracker.reset()
                        self._projection_pending_u = None
                        self._projection_pending_hits = 0
                        jump_pending = False
                    else:
                        measurement_best = None
                else:
                    self._projection_pending_u = None
                    self._projection_pending_hits = 0
            else:
                self._projection_pending_u = None
                self._projection_pending_hits = 0

        measured_u = (
            None if measurement_best is None else measurement_best["u"]
        )
        measured_quality = (
            0 if measurement_best is None else measurement_best["quality"]
        )
        track = self.tracker.update(
            measured_u, measured_quality, capture_time_s
        )

        x_mm, v_mm_s, saturated, calibrated = _map_track_state(
            self.calibration,
            self.calibration_cfg,
            track,
            segmentation.get("track_segment"),
            segmentation.get("centerline_u"),
        )

        track_quality = int(segmentation["track_quality"])
        geometry_usable = track_quality >= int(
            self.detector_cfg.get("min_track_quality", 0)
        )
        rod_quality = (
            min(self.calibration.quality, track_quality)
            if calibrated
            else 0
        )
        usable = bool(
            track["usable"]
            and track["measured"]
            and calibrated
            and x_mm is not None
            and geometry_usable
            and rod_quality > 0
        )
        result = {
            "usable": usable,
            "calibrated": calibrated,
            "locked": track["locked"],
            "predicted": track["predicted"],
            "reacquire": track["reacquire"],
            "saturated": saturated,
            "x_mm": x_mm,
            "v_mm_s": v_mm_s,
            "raw_u": track["position"],
            "quality": track["quality"],
            "calibration_quality": rod_quality,
            "rail_mode": segmentation.get(
                "rail_mode",
                self.detector_cfg.get("rail_color_mode", "green"),
            ),
            "track_quality": track_quality,
            "track_center_u": segmentation["centerline_u"],
            "track_center_v": segmentation["centerline_v"],
            "track_angle": math.atan(
                float(segmentation.get("centerline_slope", 0.0))
            ),
            "track_segment": segmentation.get("track_segment"),
            "track_band": segmentation["track_band"],
            "track_half_band": segmentation.get("track_half_band", 0),
            "green_pixels": segmentation.get("green_pixels", 0),
            "rail_pixels": segmentation.get(
                "rail_pixels", segmentation.get("green_pixels", 0)
            ),
            "steel_pixels": segmentation.get("steel_pixels", 0),
            "ball_v_max_used": segmentation.get("ball_v_max_used", 0),
            "track_refresh_misses": segmentation.get(
                "track_refresh_misses", 0
            ),
            "frame_track_support": segmentation.get(
                "frame_track_support", 100
            ),
            "raw_candidate_count": self.last_raw_contour_count,
            "projection_max_column": self.last_projection_max_column,
            "projection_reject_reason": self.last_projection_reject_reason,
            "measured": track["measured"],
            "ambiguous": ambiguous,
            "jump_pending": jump_pending,
            "candidate": best,
            "candidate_count": len(candidates),
            "misses": track["misses"],
        }
        if make_debug:
            result["debug_image"] = self.draw_debug(rod, mask, result)
        return result

    @staticmethod
    def draw_debug(rod_bgr, mask, result):
        if len(rod_bgr.shape) == 2:
            canvas = cv2.cvtColor(rod_bgr, cv2.COLOR_GRAY2BGR)
        else:
            canvas = rod_bgr.copy()
        height, width = canvas.shape[:2]
        half_band = int(result.get("track_half_band", 0))
        track_segment = result.get("track_segment")
        if result.get("track_quality", 0) > 0 and track_segment is not None:
            start_u, start_v, end_u, end_v = track_segment
            start = (int(round(start_u)), int(round(start_v)))
            end = (int(round(end_u)), int(round(end_v)))
            cv2.line(
                canvas,
                start,
                end,
                (0, 220, 220),
                1,
            )
            for offset in (-half_band, half_band):
                cv2.line(
                    canvas,
                    (start[0], start[1] + offset),
                    (end[0], end[1] + offset),
                    (0, 180, 180),
                    1,
                )
        candidate = result["candidate"]
        if candidate is not None:
            color = (0, 220, 0) if result["measured"] else (0, 180, 255)
            cv2.rectangle(
                canvas,
                (candidate["x"], candidate["y"]),
                (
                    candidate["x"] + candidate["w"],
                    candidate["y"] + candidate["h"],
                ),
                color,
                2,
            )
        if result["raw_u"] is not None:
            u_value = max(0, min(width - 1, int(round(result["raw_u"]))))
            cv2.line(canvas, (u_value, 0), (u_value, height - 1), (255, 0, 0), 1)
        if result["usable"]:
            line = "x=%+.1fmm v=%+.1fmm/s q=%d rod=%d" % (
                result["x_mm"],
                result["v_mm_s"],
                result["quality"],
                result["track_quality"],
            )
            color = (0, 255, 0)
        elif not result["calibrated"]:
            line = "CAL DISABLED - ball=%d rod=%d" % (
                result["quality"],
                result["track_quality"],
            )
            color = (0, 0, 255)
        else:
            line = "REACQUIRE q=%d misses=%d" % (
                result["quality"],
                result["misses"],
            )
            color = (0, 180, 255)
        cv2.putText(
            canvas,
            line,
            (8, min(height - 8, 24)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )
        # Small mask preview in the lower-right aids threshold tuning.
        preview_w = max(1, width // 4)
        preview_h = max(1, height // 4)
        preview = cv2.resize(mask, (preview_w, preview_h))
        preview = cv2.cvtColor(preview, cv2.COLOR_GRAY2BGR)
        canvas[height - preview_h : height, width - preview_w : width] = preview
        return canvas
