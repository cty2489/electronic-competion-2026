"""MaixCAM-Pro ball-balancing configuration.

All pixel coordinates in this file are placeholders for bench bring-up.  The
physical calibration is deliberately disabled until CALIBRATION["valid"] is
set to True after measurements on the real mechanism.
"""

CAMERA = {
    # Use a light full-frame preview first. Once a tight rod ROI is measured,
    # 640x360 can be re-enabled if the extra spatial resolution is useful.
    "width": 320,
    "height": 180,
    # GC4653 supports 60 fps at this 320x180 control resolution. The control
    # design must still tolerate lower measured rates on other sensor/firmware
    # combinations.
    "fps": 60.0,
    # One user buffer minimizes queued-frame latency.  The platform still has
    # internal buffering, so this does not imply zero capture delay.
    "buffer_num": 1,
    "warmup_frames": 30,
    "hmirror": False,
    "vflip": False,
    # Zero keeps the sensor/ISP in its current automatic mode.  Set these only
    # after measuring exposure and gain with the final lighting installed.
    "manual_exposure_us": 0,
    "manual_gain": 0,
}

GEOMETRY = {
    # "roi": crop the axis-aligned rectangle below.
    # "perspective": warp perspective_src_px to perspective_size_px.
    "mode": "roi",
    # Current tight bench strip: compared with [0, 79, 280, 38], move the
    # top edge down 3 px and the bottom edge up 6 px.
    # Expand it again before commanding larger stepper angles.
    "roi_px": [0, 82, 280, 29],
    # Order: top-left, top-right, bottom-right, bottom-left in camera pixels.
    # These are intentionally empty until measured on the actual installation.
    "perspective_src_px": [],
    "perspective_size_px": [300, 60],
    # Optional orientation correction after crop/warp.
    "flip_x": False,
    "flip_y": False,
}

CALIBRATION = {
    # Bench center-control mode derives zero and scale from the detected full
    # 250 mm rail span. Surveyed points can replace it for final scoring.
    "valid": False,
    # Ordered [rod_view_u_px, physical_x_mm] pairs measured with the real ball.
    # Use at least five points spanning the rod. x_mm must be globally strictly
    # increasing or globally strictly decreasing.
    "points": [],
    # Small permitted extrapolation at each endpoint.  Larger excursions are
    # clamped and marked SATURATED.
    "extrapolate_margin_px": 3.0,
    # Local calibration confidence for validation/diagnostics; not sent over UART.
    "quality": 65,
    "auto_rail_span": True,
    "rod_length_mm": 250.0,
    "minimum_rail_span_px": 100.0,
    "nominal_rail_span_px": 230.0,
    # Positive x follows increasing image u. Flip only if the camera is mirrored.
    "x_sign": 1.0,
}

DETECTOR = {
    # Board default: zero-copy BGR -> a narrow rail strip.  The fast path uses
    # integer BGR predicates and a one-dimensional column projection; it does
    # not perform a full HSV conversion or a steel-ball contour search.
    # "maix_native" remains available for later LAB tuning.
    "backend": "opencv",
    # Physical rail color. "white" is the current mechanism; change back to
    # "green" to reuse the previous green-dominance detector.
    "rail_color_mode": "white",
    "native_lab_thresholds": [[0, 55, -20, 25, -25, 25]],
    # First detect the long green rail in this broad ROI, then reject steel
    # blobs farther than native_center_half_band_px from its rotated centerline.
    "native_search_roi_px": [0, 55, 320, 75],
    "native_green_lab_thresholds": [[20, 85, -75, -15, -20, 80]],
    "native_green_x_stride": 2,
    "native_green_y_stride": 1,
    "native_green_pixels_threshold": 100,
    "native_green_area_threshold": 300,
    "native_green_merge_margin": 3,
    "native_green_min_width": 210,
    "native_green_max_height": 55,
    "native_green_min_aspect_ratio": 4.0,
    "native_x_stride": 1,
    "native_y_stride": 1,
    "native_pixels_threshold": 15,
    "native_area_threshold": 20,
    "native_min_pixels": 30,
    "native_max_pixels": 180,
    "native_min_width": 6,
    "native_max_width": 18,
    "native_min_height": 6,
    "native_max_height": 18,
    "native_min_aspect_ratio": 0.58,
    "native_max_aspect_ratio": 1.65,
    "native_min_roundness": 0.30,
    "native_center_half_band_px": 11,
    "native_min_candidate_score": 0.48,
    "native_rod_quality": 85,
    # Legacy HSV diagnostic path. OpenCV H range is 0..179.
    "green_h_min": 60,
    "green_h_max": 115,
    "green_s_min": 90,
    "green_v_min": 30,
    # Real-time BGR rail predicate:
    #   G >= green_g_min, G-R >= green_gr_min, G-B >= green_gb_min.
    # cv2.subtract is used so uint8 subtraction cannot wrap around.
    "green_g_min": 50,
    "green_gr_min": 25,
    "green_gb_min": 15,
    # The rail geometry is much slower-changing than the ball. Refresh it at
    # 20 Hz while the ball projection and UART still run every camera frame.
    "green_refresh_every_n_frames": 3,
    # Do not discard a good rail line because one low-frequency refresh is
    # spoiled by glare or motion blur. Quality decays on every failed refresh,
    # so a genuinely lost rail still becomes invalid within a few frames.
    "green_track_hold_refreshes": 2,
    "green_track_quality_decay": 0.72,
    # Cached geometry may be retained, but every frame must still show green
    # support in at least this fraction of rail columns. This prevents a stale
    # line from validating a gray object after the rail has disappeared.
    "green_support_min_pixel_fraction": 0.30,
    "green_support_min_columns_ratio": 0.80,
    "green_close_kernel_x": 7,
    "green_close_kernel_y": 3,
    "green_min_width_px": 210,
    "green_max_height_px": 75,
    "green_min_aspect_ratio": 4.0,
    "green_max_abs_slope": 0.35,
    # The supplied real frame has an approximately 11 px ball. Sampling only
    # the center +/-6 px excludes the long gray/white rail edges that caused
    # the old 2-D mask to merge the ball into a 174 px contour.
    "green_center_half_band_px": 6,
    # Pure-white rail predicate:
    #   min(B,G,R) >= white_v_min and max(B,G,R)-min(B,G,R) <= chroma.
    # Field frame 2026-07-30 has a shadowed pure-white rail: at 175 only a
    # 196 px fragment survives, while 160 preserves the 233 px rail body.
    # Geometry gates below still reject a uniformly bright ROI.
    "white_v_min": 160,
    "white_chroma_max": 35,
    "white_close_kernel_x": 13,
    "white_close_kernel_y": 3,
    "white_min_width_px": 190,
    # Use rotated-rectangle thickness rather than axis-aligned height so a
    # long rail at +/-10 degrees is not rejected.
    "white_min_thickness_px": 6,
    # The current physical rail measures 43..45 px thick in the shadowed
    # 320x180 field frame. 52 leaves tilt/blur margin; a full 64 px bright ROI
    # is still rejected by this gate.
    "white_max_thickness_px": 52,
    "white_min_aspect_ratio": 4.5,
    "white_min_rotated_fill_ratio": 0.30,
    "white_max_abs_slope": 0.35,
    "white_center_half_band_px": 6,
    "white_refresh_every_n_frames": 2,
    "white_track_hold_refreshes": 0,
    "white_track_quality_decay": 0.60,
    "white_support_min_pixel_fraction": 0.30,
    "white_support_min_columns_ratio": 0.80,
    # On a white rail, use the darker steel body rather than its saturated
    # highlight. Long gray rail edges still fail the compact-run gates.
    "white_ball_v_min": 35,
    # Per-frame upper bound is mean white-rail brightness minus this margin,
    # clamped between the floor and ceiling below.
    "white_ball_contrast_margin": 25,
    "white_ball_v_max_floor": 150,
    "white_ball_v_max": 210,
    "white_ball_chroma_max": 70,
    # Absolute brightness alone is fragile under a directional lamp. Compare
    # each pixel with a horizontal local rail baseline as a second path, so
    # the ball remains visible when both the white rail and steel body become
    # brighter or darker together.
    "white_ball_local_kernel_x": 31,
    "white_ball_local_contrast_min": 10,
    "white_ball_relative_v_max": 252,
    # Metallic reflections can borrow colour from nearby cables and fixtures.
    # Keep this modestly wider than the absolute-path chroma gate; compact
    # width, texture and temporal gates still reject rail/background clutter.
    "white_ball_relative_chroma_max": 95,
    # The live white-rail capture measures the real ball as a stable 17 px
    # run, while the fixed right-end reflection is only 9 px wide.
    "white_min_diameter_px": 12,
    "white_max_area_px": 260.0,
    "white_max_diameter_px": 24,
    # Live frames measure 102..109 levels of texture across the steel sphere;
    # the fixed right-end reflection reaches only 34..63.
    "white_projection_min_value_range": 65,
    # Legacy HSV steel predicate.
    "steel_s_max": 110,
    "steel_v_min": 35,
    # Manual high-recall profile: keep bright specular pixels from the real
    # steel ball. Compact-shape and temporal gates still reject long white
    # rail reflections. Tighten this after final lighting is installed.
    "steel_v_max": 245,
    # Fast steel predicate: bounded brightness and limited excess green.
    # (G-R)+(G-B) uses saturated cv2 arithmetic; values below this threshold
    # are exact and include neutral, blue-reflecting and red-reflecting steel.
    "steel_excess_green_max": 70,
    # Retained for offline comparison with the earlier low-chroma detector.
    "steel_chroma_max": 50,
    # A ball is a compact run of columns with many steel-like pixels in the
    # narrow track band. Values are measured at the 320x180 control resolution.
    "projection_min_column_pixels": 4,
    "projection_min_peak_pixels": 5,
    "projection_acquire_min_candidate_score": 0.48,
    # Once the tracker has a prediction, a slightly weaker candidate is
    # accepted only inside its physical motion gate. This hysteresis prevents
    # a reflective frame from making the ball blink without easing acquisition
    # thresholds for unrelated rail texture.
    "projection_track_min_column_pixels": 3,
    "projection_track_min_peak_pixels": 4,
    "projection_track_min_area_px": 16.0,
    "projection_track_min_candidate_score": 0.42,
    # A locked ball cannot physically jump across a large part of the rail in
    # one 60 Hz frame. The wider tracker gate remains available for reacquire.
    "projection_locked_gate_px": 16.0,
    # Reflective steel has measurable intensity structure; a uniform gray
    # patch is not accepted solely because its size and color resemble a ball.
    "projection_min_value_range": 12,
    # A circular silhouette has tapered edge columns and a non-rectangular,
    # roughly symmetric column profile. These gates reject flat gray blocks
    # and long rail highlights without a 2-D contour pass.
    "projection_max_edge_ratio": 0.90,
    "projection_max_fill_ratio": 0.98,
    "projection_min_symmetry": 0.65,
    "projection_acquire_score_margin": 0.08,
    "projection_ambiguity_distance_px": 5.0,
    "projection_ambiguity_score_margin": 0.12,
    # Large one-frame innovations are displayed but not consumed. A second
    # consistent frame starts a fresh three-hit lock at the new location.
    "projection_inner_gate_px": 8.0,
    "projection_jump_confirm_frames": 2,
    "projection_jump_consistency_px": 3.0,
    # The steel ball can physically reach the rail end. Keep only a 2 px
    # guard so the left/right endpoint ball is not erased before run finding.
    "projection_rail_edge_margin_px": 2,
    # A narrow specular stripe can split one reflective steel ball into two
    # short column runs. Join gaps up to two columns before applying the
    # compact-width gates; longer rail/background gaps remain separate.
    "projection_fill_max_column_gap": 2,
    "min_track_quality": 45,
    "segmentation_mode": "green_projection",
    # The file must be an already cropped/warped grayscale or color rod view
    # with exactly the same dimensions as the view produced by GEOMETRY.
    "background_path": "",
    "blur_kernel": 3,
    "local_kernel": 21,
    "local_threshold": 18,
    "background_threshold": 24,
    # Disabled during the lightweight full-frame bring-up. Long rails are
    # already rejected by diameter/aspect gates. Enable only if real images
    # prove that a dedicated line-removal pass is needed.
    "remove_horizontal_lines_px": 0,
    "open_kernel": 1,
    "close_kernel": 3,
    # Candidate gates.  Retune from saved real frames; these are not calibrated
    # values for the competition mechanism.
    "min_area_px": 35.0,
    "max_area_px": 180.0,
    "min_diameter_px": 6,
    "max_diameter_px": 18,
    "min_aspect_ratio": 0.58,
    "max_aspect_ratio": 1.65,
    "min_circularity": 0.32,
    # Candidate center must remain close to the rod-view horizontal centerline.
    # Use 0 or a negative value to disable the centerline gate.
    "centerline_half_band_px": 12,
    "min_candidate_score": 0.48,
    # Relative score weights; they are normalized by the implementation.
    "score_weights": {
        "circularity": 0.28,
        "aspect": 0.20,
        "centerline": 0.18,
        "contrast": 0.14,
        "temporal": 0.20,
    },
}

TRACKER = {
    "alpha": 0.68,
    "beta": 0.16,
    "gate_px": 28.0,
    "min_quality": 35,
    "lock_hits": 3,
    # At 60 fps, two predicted frames are about 33 ms.
    "max_coast_frames": 2,
    "reset_after_misses": 8,
    "default_dt_s": 1.0 / 60.0,
    "min_dt_s": 0.005,
    "max_dt_s": 0.150,
}

UART = {
    # UART link-test mode. Physical calibration remains disabled, so every
    # transmitted frame is fail-safe (VALID=0) and cannot drive a controller.
    "enabled": True,
    # Reuse the same UART0 connector and cable as the GongXun vision program.
    "device": "/dev/serial0",
    "baudrate": 115200,
    "tx_pin": "A16",
    "rx_pin": "A17",
    "tx_function": "UART0_TX",
    "rx_function": "UART0_RX",
}

STREAM = {
    # Publish the untouched 320x180 camera view. Recognition and UART continue
    # in the background; only the local LCD carries ROI/ball/status overlays.
    # Open
    # http://<MaixCAM-IP>:8000/stream from the laptop after MaixCAM joins it.
    "enabled": True,
    # Bind every local interface, including the Wi-Fi address.  Do not use
    # 127.0.0.1 here: a laptop browser must be able to reach the board.
    "host": "0.0.0.0",
    "port": 8000,
    # Safari may open a second HTTP connection while loading/reloading a live
    # JPEG response, so leave a few slots even during one-laptop testing.
    "max_clients": 4,
    # At the measured ~20 Hz control rate this gives about 10 stream frames/s
    # while vision and UART still run on every captured frame.
    "every_n_frames": 2,
    # MaixCAM clamps JPEG quality values <=50, so keep this in 51..100.
    "jpeg_quality": 65,
    # A streaming failure must never stop vision or UART telemetry.
    "max_consecutive_errors": 3,
}

DEBUG = {
    # Useful before the physical screen is covered.  Disable for final latency
    # measurements if display conversion is not needed.
    "display": True,
    # The coordinate grid helped measure the first ROI but obscures the small
    # steel ball during manual detection tests.
    "coordinate_grid": False,
    # About 30 Hz preview at a 60 Hz capture rate; UART still runs every frame.
    "display_every_n_frames": 2,
    # One line per ~0.5 s at 60 fps, plus the first frame.
    "print_every_n_frames": 30,
}
