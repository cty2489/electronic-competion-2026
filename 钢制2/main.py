from maix import camera, display, image, nn, app, pinmap, uart, err, time
import math, os, struct

# Camera/detector geometry. Keep this section aligned with the verified
# detect-only baseline in main_detect_only.py.
CAMERA_W = 640
CAMERA_H = 360
TILE_SIZE = 360
TILE_XS = (0, CAMERA_W - TILE_SIZE)
TILE_SPLIT_X = CAMERA_W // 2
DISPLAY_W = 320
DISPLAY_H = 180

# Yellow valid region in the 640x360 camera frame. It is the old
# [0, 82, 280, 29] region scaled by two.
ROI_X = 0
ROI_Y = 164
ROI_W = 640
ROI_H = 58

DETECT_CONFIDENCE = 0.3
DETECT_IOU = 0.05

# The controller/protocol historically use the 320x180 rod-view coordinate.
# Therefore a global camera x coordinate is divided by two before tracking.
CAMERA_TO_ROD_U = 0.5

TRACKER_CONFIG = {
    "alpha": 0.68,
    "beta": 0.16,
    "gate_px": 28.0,
    "min_quality": int(round(DETECT_CONFIDENCE * 100.0)),
    "lock_hits": 3,
    "max_coast_frames": 5,
    "reset_after_misses": 8,
    "default_dt_s": 1.0 / 60.0,
    "min_dt_s": 0.005,
    "max_dt_s": 0.150,
}

# Physical calibration measured on the final mechanism. The first value is
# rod-view u; the second is the known physical ball position in mm.
#
# Re-measured 2026-07-31 after the mechanism was re-seated. The previous points
# reported +21 mm at the true origin, which held the STM32 in WAIT_CENTER
# forever because its start gate requires |x| <= 10 mm. The u values below are
# back-solved from five static ball placements read through the old table
# (-100/-50/0/+50/+100 mm displayed as -92/-35/+21/+85/+142 mm). Both the zero
# offset (+19.3 px) and the scale changed, so shifting the origin alone was not
# enough. Max u is 282.8 px, inside the 320 px rod view (CAMERA_TO_ROD_U * 640).
CALIBRATION_VALID = True
CALIBRATION_POINTS = [
    (35.4816, -100.0),
    (98.4278, -50.0),
    (159.2474, 0.0),
    (222.7680, 50.0),
    (282.7776, 100.0),
]
CALIBRATION_QUALITY = 65
CALIBRATION_MARGIN_PX = float("inf")  # No endpoint cutoff; ROI still bounds input.

UART_DEVICE = "/dev/serial0"
UART_BAUDRATE = 115200
UART_TX_PIN = "A16"
UART_RX_PIN = "A17"
UART_TX_FUNCTION = "UART0_TX"
UART_RX_FUNCTION = "UART0_RX"

HEADER = b"\xAA\x55"
PROTOCOL_VERSION = 2
INVALID_I16 = -32768
FLAG_VALID = 1 << 0
FLAG_CAL_OK = 1 << 1
PAYLOAD_FORMAT = "<2sBBhh"

# Optional fail-open HTTP JPEG stream for the companion Windows recorder.
# It reuses the already-rendered 320x180 LCD preview, so it does not add a
# camera read or detector pass. UART transmission remains earlier in the loop.
STREAM_CONFIG = {
    "enabled": True,
    "host": "0.0.0.0",
    "port": 8000,
    "max_clients": 4,
    "every_n_frames": 4,
    "jpeg_quality": 60,
    "max_consecutive_errors": 3,
}


def crc16_ccitt_false(data):
    crc = 0xFFFF
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def pack_telemetry(x_mm, v_mm_s, flags):
    """Build the minimal 10-byte STM32 frame, failing closed if needed."""
    flags = int(flags) & (FLAG_VALID | FLAG_CAL_OK)
    if flags & FLAG_VALID:
        try:
            x_fixed = int(round(float(x_mm) * 10.0))
            v_fixed = int(round(float(v_mm_s) * 10.0))
            if not (-32767 <= x_fixed <= 32767):
                raise ValueError("x outside int16 telemetry range")
            if not (-32767 <= v_fixed <= 32767):
                raise ValueError("velocity outside int16 telemetry range")
        except (TypeError, ValueError, OverflowError):
            flags &= ~FLAG_VALID
            x_fixed = INVALID_I16
            v_fixed = INVALID_I16
    else:
        x_fixed = INVALID_I16
        v_fixed = INVALID_I16

    payload = struct.pack(
        PAYLOAD_FORMAT,
        HEADER,
        PROTOCOL_VERSION,
        flags,
        x_fixed,
        v_fixed,
    )
    return payload + struct.pack("<H", crc16_ccitt_false(payload))


class JpegStreamPublisher:
    """Low-rate HTTP JPEG publisher that never stops detection or UART."""

    def __init__(self, cfg):
        self.cfg = dict(cfg or {})
        self.requested = bool(self.cfg.get("enabled", False))
        self.stream = None
        self.err = None
        self.consecutive_errors = 0
        self.frames_written = 0
        self.last_error = ""

    @staticmethod
    def _integer(cfg, name, minimum, maximum):
        value = cfg.get(name)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("STREAM_CONFIG[%r] must be an integer" % name)
        if value < minimum or value > maximum:
            raise ValueError(
                "STREAM_CONFIG[%r] must be in %d..%d"
                % (name, minimum, maximum)
            )
        return value

    def _validated_values(self):
        return {
            "host": str(self.cfg.get("host", "")),
            "port": self._integer(self.cfg, "port", 1, 65535),
            "max_clients": self._integer(
                self.cfg, "max_clients", 1, 16
            ),
            "every_n_frames": self._integer(
                self.cfg, "every_n_frames", 1, 10000
            ),
            "jpeg_quality": self._integer(
                self.cfg, "jpeg_quality", 51, 100
            ),
            "max_consecutive_errors": self._integer(
                self.cfg, "max_consecutive_errors", 1, 100
            ),
        }

    @property
    def active(self):
        return self.stream is not None

    @property
    def every_n_frames(self):
        return max(1, int(self.cfg.get("every_n_frames", 1)))

    def start(self, http_module, err_module):
        if not self.requested:
            return False
        try:
            values = self._validated_values()
            stream = http_module.JpegStreamer(
                values["host"], values["port"], values["max_clients"]
            )
            err_module.check_raise(
                stream.start(), "failed to start HTTP JPEG stream"
            )
            self.stream = stream
            self.err = err_module
            host = str(stream.host())
            if not host or host in ("0.0.0.0", "::"):
                host = "<MaixCAM-IP>"
            print(
                "JPEG stream ready: http://%s:%d/stream (320x180, every %d frames)"
                % (host, int(stream.port()), self.every_n_frames)
            )
            return True
        except Exception as exc:
            self.last_error = str(exc)
            self.stream = None
            self.err = None
            print("JPEG stream disabled:", exc)
            return False

    def due(self, frame_count):
        return bool(
            self.active
            and int(frame_count) % self.every_n_frames == 0
        )

    def publish(self, source_image):
        if not self.active or source_image is None:
            return False
        try:
            jpeg = source_image.to_jpeg(int(self.cfg["jpeg_quality"]))
            self.err.check_raise(
                self.stream.write(jpeg), "HTTP JPEG write failed"
            )
            self.consecutive_errors = 0
            self.frames_written += 1
            return True
        except Exception as exc:
            self.consecutive_errors += 1
            self.last_error = str(exc)
            if self.consecutive_errors == 1:
                print("JPEG stream frame dropped:", exc)
            if self.consecutive_errors >= int(
                self.cfg["max_consecutive_errors"]
            ):
                print(
                    "JPEG stream disabled after %d consecutive errors"
                    % self.consecutive_errors
                )
                self.stop()
            return False

    def stop(self):
        stream = self.stream
        self.stream = None
        self.err = None
        if stream is not None:
            try:
                stream.stop()
            except Exception as exc:
                self.last_error = str(exc)


class Ticks32Monotonic:
    def __init__(self):
        self.last_tick = None
        self.seconds = 0.0

    def update(self, tick_ms):
        tick = int(tick_ms) & 0xFFFFFFFF
        if self.last_tick is None:
            self.last_tick = tick
            return self.seconds
        delta_ms = (tick - self.last_tick) & 0xFFFFFFFF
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
        return max(self.min_dt, min(self.max_dt, float(now_s) - self.last_time_s))

    def predicted_position(self, now_s):
        if self.position is None:
            return None
        return self.position + self.velocity * self._dt(now_s)

    def update(self, measurement, quality, now_s):
        now_s = float(now_s)
        dt_value = self._dt(now_s)
        prediction = self.predicted_position(now_s)
        measurement_ok = measurement is not None and int(quality) >= self.min_quality
        if measurement_ok and self.position is not None:
            measurement_ok = abs(float(measurement) - prediction) <= self.gate_px

        if self.position is None:
            if measurement_ok:
                self.position = float(measurement)
                self.velocity = 0.0
                self.hits = 1
                self.misses = 0
                self.quality = int(quality)
            self.last_time_s = now_s
            self.locked = self.hits >= self.lock_hits
            return self.state(measurement_ok, False)

        if measurement_ok:
            residual = float(measurement) - prediction
            self.position = prediction + self.alpha * residual
            self.velocity += (self.beta / dt_value) * residual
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
                return self.state(False, False)

        self.last_time_s = now_s
        return self.state(measurement_ok, not measurement_ok)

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
        }


class PiecewiseLinearCalibration:
    def __init__(self, points, declared_valid, quality, margin_px):
        self.points = [(float(p[0]), float(p[1])) for p in points]
        self.quality = max(0, min(100, int(quality)))
        self.margin_px = max(0.0, float(margin_px))
        self.error = self._validate()
        self.configured = self.error is None
        self.calibrated = (
            bool(declared_valid) and self.configured and self.quality > 0
        )
        self.valid = self.calibrated

    def _validate(self):
        if len(self.points) < 2:
            return "need >=2 points"
        for u_value, x_value in self.points:
            if not math.isfinite(u_value) or not math.isfinite(x_value):
                return "points must be finite"
        direction = None
        previous_u, previous_x = self.points[0]
        for u_value, x_value in self.points[1:]:
            if u_value <= previous_u:
                return "u not increasing"
            delta_x = x_value - previous_x
            if delta_x == 0.0:
                return "x not monotonic"
            current_direction = 1 if delta_x > 0.0 else -1
            if direction is None:
                direction = current_direction
            elif direction != current_direction:
                return "x reverses"
            previous_u, previous_x = u_value, x_value
        return None

    def _segment(self, u_value):
        for index in range(len(self.points) - 1):
            if u_value <= self.points[index + 1][0]:
                return self.points[index], self.points[index + 1]
        return self.points[-2], self.points[-1]

    def map(self, u_value, velocity_px_s):
        if not self.configured:
            return None, None, False
        u_value = float(u_value)
        saturated = False
        first_u = self.points[0][0]
        last_u = self.points[-1][0]
        # Small endpoint excursions are ordinary detector jitter and use the
        # adjacent segment's slope. Only excursions beyond margin_px invalidate
        # telemetry; those are clamped for local display and fail closed on UART.
        if u_value < first_u - self.margin_px:
            saturated = True
            u_value = first_u
        elif u_value > last_u + self.margin_px:
            saturated = True
            u_value = last_u
        left, right = self._segment(u_value)
        slope = (right[1] - left[1]) / (right[0] - left[0])
        x_mm = left[1] + (u_value - left[0]) * slope
        return x_mm, float(velocity_px_s) * slope, saturated


def open_uart():
    try:
        err.check_raise(
            pinmap.set_pin_function(UART_TX_PIN, UART_TX_FUNCTION),
            "set UART TX pin failed",
        )
        err.check_raise(
            pinmap.set_pin_function(UART_RX_PIN, UART_RX_FUNCTION),
            "set UART RX pin failed",
        )
        return uart.UART(UART_DEVICE, UART_BAUDRATE)
    except Exception as exc:
        print("UART disabled:", exc)
        return None


model_path = "model_298233.mud"
if not os.path.exists(model_path):
    model_path = "/root/models/model_298233.mud"
detector = nn.YOLOv5(model=model_path, dual_buff=False)
cam = camera.Camera(CAMERA_W, CAMERA_H, detector.input_format())
dis = display.Display(DISPLAY_W, DISPLAY_H)
serial = open_uart()
publisher = JpegStreamPublisher(STREAM_CONFIG)
if publisher.requested:
    try:
        # Lazy import keeps the recognition/UART program usable on firmware
        # builds that do not provide the optional HTTP component.
        from maix import http
        publisher.start(http, err)
    except Exception as exc:
        publisher.last_error = str(exc)
        print("JPEG stream unavailable:", exc)
tracker = AlphaBetaTracker(TRACKER_CONFIG)
clock = Ticks32Monotonic()
calibration = PiecewiseLinearCalibration(
    CALIBRATION_POINTS,
    CALIBRATION_VALID,
    CALIBRATION_QUALITY,
    CALIBRATION_MARGIN_PX,
)

if calibration.calibrated:
    print("calibration enabled, points:", calibration.points)
elif calibration.configured:
    print("UART coordinate mode: nominal map enabled, CAL_OK remains 0")
else:
    print("SAFE MODE: calibration disabled; UART VALID remains 0")
    if CALIBRATION_VALID:
        print("calibration configuration error:", calibration.error)

uart_rx_buffer = b""
uart_link_ok = False
frame_count = 0

while not app.need_exit():
    capture_ms = int(time.ticks_ms()) & 0xFFFFFFFF
    now_s = clock.update(capture_ms)
    process_start_s = float(time.ticks_s())
    fault = False
    objs = []

    try:
        img = cam.read()
        # Timestamp as soon as the captured frame is available. This is the
        # closest timestamp exposed by the Python camera API.
        capture_ms = int(time.ticks_ms()) & 0xFFFFFFFF
        now_s = clock.update(capture_ms)
        process_start_s = float(time.ticks_s())
        # Two overlapping 360x360 windows preserve the verified recognition
        # rate while covering both ends of the 16:9 image.
        for tile_index, tile_x in enumerate(TILE_XS):
            tile = img.crop(tile_x, 0, TILE_SIZE, TILE_SIZE)
            tile_objs = detector.detect(
                tile, conf_th=DETECT_CONFIDENCE, iou_th=DETECT_IOU
            )
            for obj in tile_objs:
                x = tile_x + obj.x
                center_x = x + obj.w * 0.5
                if tile_index == 0 and center_x >= TILE_SPLIT_X:
                    continue
                if tile_index == 1 and center_x < TILE_SPLIT_X:
                    continue
                objs.append((x, obj.y, obj.w, obj.h, obj.class_id, obj.score))
    except Exception as exc:
        fault = True
        print("vision fault:", exc)
        img = None

    filtered_objs = []
    for obj in objs:
        x, y, w, h, class_id, score = obj
        center_x = x + w * 0.5
        center_y = y + h * 0.5
        if (ROI_X <= center_x < ROI_X + ROI_W
                and ROI_Y <= center_y < ROI_Y + ROI_H):
            filtered_objs.append(obj)
    objs = [max(filtered_objs, key=lambda item: item[5])] if filtered_objs else []

    measurement_u = None
    measurement_quality = 0
    if objs:
        x, y, w, h, class_id, score = objs[0]
        measurement_u = (x + w * 0.5) * CAMERA_TO_ROD_U
        measurement_quality = max(0, min(100, int(round(score * 100.0))))

    state = tracker.update(measurement_u, measurement_quality, now_s)
    x_mm = None
    v_mm_s = None
    saturated = False
    if state["position"] is not None:
        x_mm, v_mm_s, saturated = calibration.map(
            state["position"], state["velocity"]
        )

    flags = 0
    if calibration.calibrated:
        flags |= FLAG_CAL_OK
    # VALID permits a short tracker coast through edge-frame detector misses.
    # Longer loss, calibration failure, or camera faults still fail closed.
    if (calibration.configured and state["usable"]
            and not saturated and not fault):
        flags |= FLAG_VALID

    packet = pack_telemetry(x_mm, v_mm_s, flags)

    # Send before drawing/resizing/displaying so LCD work cannot delay control.
    if serial is not None:
        try:
            serial.write(packet)
            incoming = serial.read()
            if incoming:
                uart_rx_buffer = (uart_rx_buffer + bytes(incoming))[-64:]
                if b"STM32_OK\n" in uart_rx_buffer:
                    uart_link_ok = True
        except Exception as exc:
            print("UART link fault:", exc)

    if img is not None:
        # Publish a clean camera view before any ROI, detection, coordinate, or
        # UART-status overlay is drawn. Resize only on stream frames to keep the
        # extra work small; detection and the current UART packet are complete.
        if publisher.due(frame_count):
            stream_preview = img.resize(DISPLAY_W, DISPLAY_H)
            if publisher.publish(stream_preview):
                if publisher.frames_written == 1:
                    print("JPEG stream first raw frame published")

        for x, y, w, h, class_id, score in objs:
            img.draw_rect(x, y, w, h, color=image.COLOR_RED)
            label = detector.labels[class_id]
            img.draw_string(
                x, max(0, y - 12), "%s: %.2f" % (label, score),
                color=image.COLOR_RED,
            )
        img.draw_rect(
            ROI_X, ROI_Y, ROI_W, ROI_H, image.COLOR_YELLOW, thickness=2
        )
        if state["position"] is None:
            status = "BALL --"
        elif calibration.configured and x_mm is not None:
            suffix = "" if calibration.calibrated else " EST"
            status = "u=%.1f x=%.1fmm%s" % (
                state["position"], x_mm, suffix
            )
        else:
            status = "u=%.1f CAL OFF" % state["position"]
        img.draw_string(
            4, 4, status,
            color=image.COLOR_GREEN if state["locked"] else image.COLOR_YELLOW,
        )
        img.draw_string(
            4, 20, "UART OK" if uart_link_ok else "UART WAIT",
            color=image.COLOR_GREEN if uart_link_ok else image.COLOR_YELLOW,
        )
        preview = img.resize(DISPLAY_W, DISPLAY_H)
        dis.show(preview)

    frame_count += 1

publisher.stop()

