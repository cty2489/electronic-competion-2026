"""Modular MaixCAM-Pro entry point for one-dimensional steel-ball telemetry.

`build_standalone.py` embeds this file and its local modules into `main.py` for
MaixVision's single-file Run action. The optional Wi-Fi JPEG preview publishes
the unmodified camera frame while the LCD keeps the annotated detection view;
camera -> vision -> UART0 remains the control path and always runs before
preview encoding.
"""

import os

import cv2

import config
from protocol import FLAG_CAL_OK, FLAG_VALID, pack_measurement
from tracker import WrapSafeMilliseconds
from vision import BallVision, NativeBallVision


class JpegStreamPublisher:
    """Low-rate, fail-open HTTP JPEG publisher for supplied camera frames."""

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
            raise ValueError("STREAM[%r] must be an integer" % name)
        if value < minimum or value > maximum:
            raise ValueError(
                "STREAM[%r] must be in %d..%d"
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
            # MaixCAM clamps <=50 to 51; rejecting it makes the actual setting
            # explicit instead of silently changing the requested quality.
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
                values["host"],
                values["port"],
                values["max_clients"],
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
                "raw JPEG stream ready: http://%s:%d/stream"
                % (host, int(stream.port()))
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
            jpeg = source_image.to_jpeg(
                int(self.cfg["jpeg_quality"])
            )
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


def _make_flags(result=None, fault=False):
    flags = 0
    if result is not None:
        if result["calibrated"]:
            flags |= FLAG_CAL_OK
        # VALID is the complete transmission-side safety decision. Tracker
        # diagnostics remain local and do not consume UART bandwidth.
        if (result["usable"] and not result["predicted"]
                and not result["saturated"]):
            flags |= FLAG_VALID
    if fault:
        flags &= ~FLAG_VALID
    return flags


def _compose_full_preview(frame_bgr, geometry, result, fps, cv_ms):
    """Full-frame annotated LCD/HTTP preview with the current ROI box.

    This bring-up aid shows the whole camera frame so the rod ROI can be chosen
    by eye. The detector still reads only ``geometry["roi_px"]``, so nothing
    drawn here changes ``x_mm`` / ``raw_u`` or the UART packet. Overlay
    coordinates in ``result`` are ROI-local and are shifted by the ROI origin.
    """
    canvas = frame_bgr.copy()
    height, width = canvas.shape[:2]
    roi_x, roi_y, roi_w, roi_h = [int(v) for v in geometry["roi_px"]]

    if config.DEBUG.get("coordinate_grid", False):
        grid = (70, 70, 70)
        label = (200, 200, 200)
        for gx in range(0, width, 40):
            cv2.line(canvas, (gx, 0), (gx, height - 1), grid, 1)
            cv2.putText(
                canvas, str(gx), (gx + 1, 9),
                cv2.FONT_HERSHEY_PLAIN, 0.6, label, 1, cv2.LINE_AA,
            )
        for gy in range(0, height, 40):
            cv2.line(canvas, (0, gy), (width - 1, gy), grid, 1)
            cv2.putText(
                canvas, str(gy), (1, gy + 10),
                cv2.FONT_HERSHEY_PLAIN, 0.6, label, 1, cv2.LINE_AA,
            )

    if result is not None:
        segment = result.get("track_segment")
        if result.get("track_quality", 0) > 0 and segment is not None:
            start_u, start_v, end_u, end_v = segment
            cv2.line(
                canvas,
                (int(round(start_u)) + roi_x, int(round(start_v)) + roi_y),
                (int(round(end_u)) + roi_x, int(round(end_v)) + roi_y),
                (0, 220, 220), 1,
            )
        candidate = result.get("candidate")
        if candidate is not None:
            candidate_color = (
                (0, 220, 0)
                if result.get("measured", False)
                else (0, 180, 255)
            )
            cv2.rectangle(
                canvas,
                (candidate["x"] + roi_x, candidate["y"] + roi_y),
                (
                    candidate["x"] + candidate["w"] + roi_x,
                    candidate["y"] + candidate["h"] + roi_y,
                ),
                candidate_color, 2,
            )
            center_x = (
                candidate["x"] + candidate["w"] // 2 + roi_x
            )
            center_y = (
                candidate["y"] + candidate["h"] // 2 + roi_y
            )
            cv2.circle(
                canvas, (center_x, center_y), 2, candidate_color, -1
            )
        if result.get("raw_u") is not None:
            u_value = int(round(result["raw_u"])) + roi_x
            cv2.line(canvas, (u_value, 0), (u_value, height - 1), (255, 0, 0), 1)

    cv2.rectangle(
        canvas, (roi_x, roi_y), (roi_x + roi_w, roi_y + roi_h), (0, 255, 255), 1
    )
    cv2.putText(
        canvas,
        "ROI x=%d y=%d w=%d h=%d" % (roi_x, roi_y, roi_w, roi_h),
        (roi_x + 2, max(10, roi_y - 3)),
        cv2.FONT_HERSHEY_PLAIN, 0.7, (0, 255, 255), 1, cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "FPS %.1f CV %.1fms" % (fps, cv_ms),
        (2, height - 4),
        cv2.FONT_HERSHEY_PLAIN, 0.7, (0, 255, 0), 1, cv2.LINE_AA,
    )

    candidate = result.get("candidate")
    if result.get("ambiguous", False):
        detection_state = "AMBIG"
        state_color = (0, 0, 255)
    elif result.get("jump_pending", False):
        detection_state = "PENDING"
        state_color = (0, 180, 255)
    elif candidate is not None and result.get("measured", False):
        detection_state = "BALL"
        state_color = (0, 255, 0)
    elif result.get("predicted", False):
        detection_state = "COAST"
        state_color = (0, 180, 255)
    else:
        detection_state = "SEARCH"
        state_color = (0, 0, 255)

    position_text = (
        "-"
        if result.get("raw_u") is None
        else "%.1f" % float(result["raw_u"])
    )
    calibration_text = (
        "CAL OK" if result.get("calibrated", False) else "CAL OFF"
    )
    cv2.putText(
        canvas,
        "TEST %s u=%s q=%d lock=%d %s"
        % (
            detection_state,
            position_text,
            int(result.get("quality", 0)),
            1 if result.get("locked", False) else 0,
            calibration_text,
        ),
        (4, 14),
        cv2.FONT_HERSHEY_PLAIN, 0.75, state_color, 1, cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "tq=%d rs=%d cand=%d mc=%d %s"
        % (
            int(result.get("track_quality", 0)),
            int(result.get("frame_track_support", 0)),
            int(result.get("candidate_count", 0)),
            int(result.get("projection_max_column", 0)),
            str(result.get("projection_reject_reason", "none")),
        ),
        (4, 29),
        cv2.FONT_HERSHEY_PLAIN, 0.7, (220, 220, 220), 1, cv2.LINE_AA,
    )
    return canvas


def _open_uart(uart, pinmap, err):
    err.check_raise(
        pinmap.set_pin_function(
            config.UART["tx_pin"], config.UART["tx_function"]
        ),
        "failed to map UART TX",
    )
    err.check_raise(
        pinmap.set_pin_function(
            config.UART["rx_pin"], config.UART["rx_function"]
        ),
        "failed to map UART RX",
    )
    return uart.UART(config.UART["device"], config.UART["baudrate"])


def _open_camera(camera, image):
    cfg = config.CAMERA
    pixel_format = (
        image.Format.FMT_RGB888
        if config.DETECTOR.get("backend") == "maix_native"
        else image.Format.FMT_BGR888
    )
    cam = camera.Camera(
        cfg["width"],
        cfg["height"],
        pixel_format,
        fps=cfg["fps"],
        buff_num=cfg["buffer_num"],
    )
    cam.hmirror(1 if cfg.get("hmirror", False) else 0)
    cam.vflip(1 if cfg.get("vflip", False) else 0)
    cam.skip_frames(int(cfg.get("warmup_frames", 0)))
    exposure = int(cfg.get("manual_exposure_us", 0))
    gain = int(cfg.get("manual_gain", 0))
    if exposure > 0:
        cam.exposure(exposure)
    if gain > 0:
        cam.gain(gain)
    return cam


def main():
    # Imports remain inside main so protocol/calibration/tracker can be tested on
    # a desktop without the MaixPy extension module.
    from maix import app, camera, display, err, image, pinmap, time, uart

    base_dir = os.path.dirname(os.path.abspath(__file__))
    native_backend = config.DETECTOR.get("backend") == "maix_native"
    if native_backend:
        vision = NativeBallVision(
            config.CALIBRATION,
            config.DETECTOR,
            config.TRACKER,
        )
    else:
        vision = BallVision(
            config.GEOMETRY,
            config.CALIBRATION,
            config.DETECTOR,
            config.TRACKER,
            base_dir=base_dir,
        )
    serial = None
    if config.UART.get("enabled", True):
        serial = _open_uart(uart, pinmap, err)
    cam = _open_camera(camera, image)

    screen = None
    if config.DEBUG.get("display", False):
        try:
            screen = display.Display()
        except Exception as exc:
            print("display disabled:", exc)

    publisher = JpegStreamPublisher(config.STREAM)
    if publisher.requested:
        try:
            from maix import http

            publisher.start(http, err)
        except Exception as exc:
            publisher.last_error = str(exc)
            print("JPEG stream unavailable:", exc)

    if vision.calibrated:
        print("ball vision started: physical calibration enabled")
    else:
        print(
            "ball vision started SAFE: calibration disabled; "
            "VALID telemetry will remain zero"
        )
    print(
        "backend=%s rail=%s camera=%dx%d requested=%.1ffps "
        "preview_every=%d uart=%s stream=%s"
        % (
            config.DETECTOR.get("backend", "opencv"),
            config.DETECTOR.get("rail_color_mode", "green"),
            int(config.CAMERA["width"]),
            int(config.CAMERA["height"]),
            float(config.CAMERA["fps"]),
            max(1, int(config.DEBUG.get("display_every_n_frames", 1))),
            "on" if serial is not None else "off",
            (
                "http-jpeg-raw/%d" % publisher.every_n_frames
                if publisher.active
                else "off"
            ),
        )
    )

    seq = 0
    frame_count = 0
    display_interval = max(
        1, int(config.DEBUG.get("display_every_n_frames", 1))
    )
    print_interval = max(1, int(config.DEBUG.get("print_every_n_frames", 30)))
    tracker_clock = WrapSafeMilliseconds()
    stats_start_s = float(time.ticks_s())
    stats_frames = 0
    stats_read_ms = 0.0
    stats_proc_ms = 0.0
    stats_show_ms = 0.0
    stats_stream_ms = 0.0
    stats_stream_writes = 0
    last_measured_fps = 0.0
    last_average_proc_ms = 0.0
    uart_test_ok = False
    uart_rx_buffer = b""

    while not app.need_exit():
        read_start_s = float(time.ticks_s())
        read_elapsed_ms = 0.0
        show_elapsed_ms = 0.0
        stream_elapsed_ms = 0.0
        capture_ms = int(time.ticks_ms())
        process_start_s = float(time.ticks_s())
        camera_image = None
        result = None
        fault = False
        display_due = bool(
            screen is not None and frame_count % display_interval == 0
        )
        stream_due = publisher.due(frame_count)
        try:
            camera_image = cam.read()
            read_elapsed_ms = max(
                0.0,
                float(time.ticks_diff(read_start_s)) * 1000.0,
            )
            # This is the closest timestamp available in this Python path: the
            # monotonic time immediately after the frame leaves cam.read().
            capture_ms = int(time.ticks_ms())
            tracker_time_s = tracker_clock.update(capture_ms)
            process_start_s = float(time.ticks_s())
            if camera_image is None:
                raise RuntimeError("camera returned no frame")
            # The network publishes the unmodified camera image. Detection
            # overlays are composed only when the local LCD needs them.
            make_debug = bool(display_due)
            if native_backend:
                result = vision.process(
                    camera_image, tracker_time_s, make_debug=make_debug
                )
                candidate = result["candidate"]
                if make_debug:
                    track_segment = result.get("track_segment")
                    if (
                        result.get("track_quality", 0) > 0
                        and track_segment is not None
                        and hasattr(camera_image, "draw_line")
                    ):
                        start_u, start_v, end_u, end_v = track_segment
                        camera_image.draw_line(
                            int(round(start_u)),
                            int(round(start_v)),
                            int(round(end_u)),
                            int(round(end_v)),
                            image.COLOR_YELLOW,
                            thickness=2,
                        )
                    if (
                        candidate is not None
                        and hasattr(camera_image, "draw_rect")
                    ):
                        camera_image.draw_rect(
                            candidate["x"],
                            candidate["y"],
                            candidate["w"],
                            candidate["h"],
                            image.COLOR_GREEN,
                            thickness=2,
                        )
                    if hasattr(camera_image, "draw_string"):
                        calibration_text = (
                            "CAL OK" if result["calibrated"] else "CAL OFF"
                        )
                        camera_image.draw_string(
                            6,
                            5,
                            "FPS %.1f CV %.1fms"
                            % (last_measured_fps, last_average_proc_ms),
                            image.COLOR_GREEN,
                            scale=0.8,
                            thickness=1,
                        )
                        if candidate is None:
                            status_text = "BALL SEARCH  %s" % calibration_text
                        else:
                            status_text = "BALL u=%.1f q=%d  %s" % (
                                candidate["u"],
                                candidate["quality"],
                                calibration_text,
                            )
                        camera_image.draw_string(
                            6,
                            22,
                            status_text,
                            image.COLOR_GREEN,
                            scale=0.7,
                            thickness=1,
                        )
            else:
                frame_bgr = image.image2cv(
                    camera_image, ensure_bgr=False, copy=False
                )
                # Detector overlays on the cropped rod view are not needed for
                # bring-up; show the full frame with the ROI box instead.
                result = vision.process(
                    frame_bgr, tracker_time_s, make_debug=False
                )
                if make_debug and result is not None:
                    result["debug_image"] = _compose_full_preview(
                        frame_bgr,
                        config.GEOMETRY,
                        result,
                        last_measured_fps,
                        last_average_proc_ms,
                    )
        except Exception as exc:
            fault = True
            if frame_count % print_interval == 0:
                print("vision fault:", exc)

        proc_elapsed_ms = max(
            0.0, float(time.ticks_diff(process_start_s)) * 1000.0
        )
        flags = _make_flags(result, fault=fault)
        if result is None:
            x_mm = None
            v_mm_s = None
        else:
            x_mm = result["x_mm"]
            v_mm_s = result["v_mm_s"]

        packet = pack_measurement(
            x_mm=x_mm,
            v_mm_s=v_mm_s,
            flags=flags,
        )
        if serial is not None:
            try:
                serial.write(packet)
                incoming = serial.read()
                if incoming:
                    uart_rx_buffer = (
                        uart_rx_buffer + bytes(incoming)
                    )[-64:]
                    if b"STM32_OK\n" in uart_rx_buffer:
                        uart_test_ok = True
            except Exception as exc:
                if frame_count % print_interval == 0:
                    print("UART link fault:", exc)

        debug_maix = None
        if result is not None and "debug_image" in result:
            try:
                if native_backend:
                    debug_maix = result["debug_image"]
                else:
                    cv2.putText(
                        result["debug_image"],
                        (
                            "STM32 TEST OK"
                            if uart_test_ok
                            else "STM32 WAITING"
                        ),
                        (190, result["debug_image"].shape[0] - 4),
                        cv2.FONT_HERSHEY_PLAIN,
                        0.8,
                        (0, 255, 0) if uart_test_ok else (0, 0, 255),
                        1,
                        cv2.LINE_AA,
                    )
                    debug_maix = image.cv2image(
                        result["debug_image"], bgr=True, copy=True
                    )
            except Exception as exc:
                if frame_count % print_interval == 0:
                    print("annotated preview conversion fault:", exc)

        # UART for this measurement has already been written. JPEG encoding
        # uses the original camera frame, without LCD detection overlays.
        if stream_due and camera_image is not None:
            stream_start_s = float(time.ticks_s())
            if publisher.publish(camera_image):
                stats_stream_writes += 1
            stream_elapsed_ms = max(
                0.0,
                float(time.ticks_diff(stream_start_s)) * 1000.0,
            )

        if display_due and screen is not None and debug_maix is not None:
            show_start_s = float(time.ticks_s())
            try:
                screen.show(debug_maix)
                show_elapsed_ms = max(
                    0.0,
                    float(time.ticks_diff(show_start_s)) * 1000.0,
                )
            except Exception as exc:
                print("display disabled after runtime fault:", exc)
                screen = None

        stats_frames += 1
        stats_read_ms += read_elapsed_ms
        stats_proc_ms += proc_elapsed_ms
        stats_show_ms += show_elapsed_ms
        stats_stream_ms += stream_elapsed_ms
        if frame_count % print_interval == 0:
            stats_elapsed_s = max(
                1e-6, float(time.ticks_diff(stats_start_s))
            )
            measured_fps = stats_frames / stats_elapsed_s
            average_read_ms = stats_read_ms / stats_frames
            average_proc_ms = stats_proc_ms / stats_frames
            average_show_ms = stats_show_ms / stats_frames
            average_stream_ms = stats_stream_ms / stats_frames
            last_measured_fps = measured_fps
            last_average_proc_ms = average_proc_ms
            if result is None:
                print(
                    "seq=%d FAULT fps=%.1f read=%.1fms "
                    "vision=%.1fms show=%.1fms stream=%.1fms tx=%d"
                    % (
                        seq,
                        measured_fps,
                        average_read_ms,
                        average_proc_ms,
                        average_show_ms,
                        average_stream_ms,
                        stats_stream_writes,
                    )
                )
            else:
                print(
                    "seq=%d valid=%d lock=%d u=%s x=%s q=%d "
                    "tq=%d rs=%d rf=%d amb=%d jp=%d "
                    "raw=%d cand=%d mc=%d rej=%s rp=%d sp=%d bv=%d "
                    "fps=%.1f read=%.1fms vision=%.1fms show=%.1fms "
                    "stream=%.1fms tx=%d"
                    % (
                        seq,
                        1 if result["usable"] else 0,
                        1 if result["locked"] else 0,
                        (
                            "-"
                            if result["raw_u"] is None
                            else "%.1f" % result["raw_u"]
                        ),
                        (
                            "-"
                            if result["x_mm"] is None
                            else "%.1f" % result["x_mm"]
                        ),
                        result["quality"],
                        int(result.get("track_quality", 0)),
                        int(result.get("frame_track_support", 0)),
                        int(result.get("track_refresh_misses", 0)),
                        1 if result.get("ambiguous", False) else 0,
                        1 if result.get("jump_pending", False) else 0,
                        int(result.get("raw_candidate_count", 0)),
                        int(result.get("candidate_count", 0)),
                        int(result.get("projection_max_column", 0)),
                        str(
                            result.get(
                                "projection_reject_reason", "none"
                            )
                        ),
                        int(
                            result.get(
                                "rail_pixels",
                                result.get("green_pixels", 0),
                            )
                        ),
                        int(result.get("steel_pixels", 0)),
                        int(result.get("ball_v_max_used", 0)),
                        measured_fps,
                        average_read_ms,
                        average_proc_ms,
                        average_show_ms,
                        average_stream_ms,
                        stats_stream_writes,
                    )
                )
            stats_start_s = float(time.ticks_s())
            stats_frames = 0
            stats_read_ms = 0.0
            stats_proc_ms = 0.0
            stats_show_ms = 0.0
            stats_stream_ms = 0.0
            stats_stream_writes = 0
        seq = (seq + 1) & 0xFFFF
        frame_count += 1

    publisher.stop()
    cam.close()


if __name__ == "__main__":
    main()
