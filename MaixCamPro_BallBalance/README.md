# MaixCAM-Pro steel-ball vision

This directory contains the MaixCAM-Pro side of the ball-balancing system. The
current bring-up build can publish a low-rate HTTP JPEG view after recognition;
it does not yet implement the final RTSP/video path.

The control path is:

```text
camera -> zero-copy BGR narrow ROI -> cached color-selected rail fit
       -> steel column projection -> 1-D tracker -> calibration -> UART0
                                                        |
                                                        +-> annotated LCD
camera ----------------------------------------------------> raw HTTP preview
```

The STM32 remains responsible for the target position, delayed-state
prediction, controller, stepper trajectory, limits, and fault response.
Recognition and UART telemetry run on every camera frame. Preview composition,
JPEG encoding, and network transmission are sampled diagnostic work after the
corresponding UART packet has been written.

## Safety state on first boot

The checked-in configuration is deliberately **not physically calibrated**:

```python
CALIBRATION["valid"] = False
```

The detector and on-screen diagnostics can run, but every UART measurement has
`VALID=0` and invalid sentinels. This prevents placeholder pixels from being
used as real millimetres by the STM32. Do not set `valid=True` until the camera,
lighting, lens focus, rod, and mechanism are in their final rigid positions.

## Files

- `main.py`: generated, self-contained MaixVision single-file entry point.
- `app_main.py`: modular source for the camera, UART0, loop, and diagnostics.
- `build_standalone.py`: regenerates `main.py` after local source changes.
- `config.py`: all provisional geometry, thresholds, calibration, and timing.
- `vision.py`: real-frame-tested OpenCV detector plus a native Maix fallback.
- `tracker.py`: dependency-free 1-D alpha-beta tracker.
- `calibration.py`: dependency-free piecewise-linear pixel/mm mapping.
- `protocol.py`: dependency-free fixed 10-byte v2 encoder, decoder, and CRC.
- `PROTOCOL.md`: byte-level STM32 interface contract.
- `tests/`: desktop unit and synthetic-image tests.

## Wiring

All signals are 3.3 V:

```text
MaixCAM-Pro A16 / UART0_TX -> STM32 UART RX
MaixCAM-Pro A17 / UART0_RX <- STM32 UART TX
MaixCAM-Pro GND            --- STM32 GND
```

When `UART["enabled"]` is true, the program maps A16/A17 and opens `/dev/serial0`
at 115200 baud. Do not connect the MaixCAM-Pro pins to a 5 V UART. It is false
in the checked-in manual vision-test configuration.

## Combined detection and transmission test

The checked-in configuration is a safe integration mode:

```python
CALIBRATION["valid"] = False
UART["enabled"] = True
DEBUG["display"] = True
STREAM["enabled"] = True
STREAM["every_n_frames"] = 2
```

Run the generated `main.py`, not `app_main.py`. Close any old MaixVision
`main.py` tab and reopen the generated file first so a cached copy is not run.
The startup line must report `SAFE: calibration disabled`, `rail=white`, and
`uart=on stream=http-jpeg-raw/2`.

Test in this order:

1. Run with no ball for 5–10 seconds.
2. Hold the ball at the left, center, right, and two intermediate positions for
   2–3 seconds each.
3. Move it slowly along the complete rail.
4. Manually tilt the unpowered mechanism through the intended angle range and
   confirm the white rail remains inside the yellow ROI.

The yellow rectangle is the detector ROI, the yellow segment is the detected
rail centerline, a green box/cross is a current accepted ball measurement, an
orange box is a candidate being held for confirmation, and the blue vertical
line is the filtered `u` position. The old 40-pixel coordinate grid is disabled
in this mode so it does not obscure the ball.

`valid=0` and `x=-` are expected while physical calibration is disabled; they
do not mean detection failed. Stable detection should normally show
`cand=1`, `lock=1` after three observations, a continuous `u`, `amb=0`,
`jp=0`, `tq>=45`, and `rs>=80`. With the ball removed, the tracker may coast
briefly, then it must return to `cand=0 lock=0 u=-` without a persistent false
box.

## Windows hotspot + raw Wi-Fi preview

The HTTP stream publishes the untouched 320x180 camera view. The LCD retains
the ROI, rail, ball, and status overlays. Streaming is sampled once every two
control frames; recognition, tracking, and UART still execute on every frame.

1. On Windows, enable **Settings > Network & internet > Mobile hotspot** and
   select 2.4 GHz.
2. Before running `main.py`, connect MaixCAM-Pro to that hotspot from its Wi-Fi
   settings and note the DHCP address shown on the device.
3. Run the latest generated `main.py`. Startup must include
   `stream=http-jpeg-raw/2` and `raw JPEG stream ready`.
4. Open `http://<MaixCAM-IP>:8000/stream` in the Windows browser.

The browser image contains no ROI, rail centerline, ball box, or status text.
The UART packet is written before JPEG encoding, so a stream exception cannot delay or alter the UART packet already sent for that frame. Console field `stream=...ms` is the JPEG/network
cost averaged over every control frame and `tx=N` is the number of preview
frames published in the reporting window.

Set `STREAM["enabled"] = False` to remove all HTTP/JPEG work. If startup prints
`JPEG stream unavailable`, update the MaixPy runtime/firmware or confirm that
the installed build contains `maix.http`.

The manual configuration intentionally uses a high-recall ball profile while
physical calibration remains disabled. UART packets are therefore deliberately
fail-safe (`VALID=0`) even though the link is active. `mc` is the largest number
of steel-like pixels in any scanned column. `rej` reports the deepest
rejection: `track`, `column`, `width`, `peakarea`, `shape`, `texture`, `gate`,
`score`, or `ok`. These two fields identify which single gate should be tuned
from a real board log instead of blindly loosening every threshold.

## Bring-up and physical calibration

1. Mount and focus the final M12 lens. Install diffuse, flicker-free lighting.
2. The checked-in detector fits the white rail inside `GEOMETRY["roi_px"]`,
   then scans a narrow center band for the compact one-dimensional silhouette
   of reflective steel. Verify that this ROI contains the rail at every
   permitted angle.
3. Tune the white-rail brightness/chroma, adaptive ball contrast, and
   projection thresholds using **raw camera frames** with the real ball at
   both ends, the center, multiple rod angles, speeds, and intended lighting.
   A dark matte background behind the rail is strongly preferred to a white or
   glossy background.
4. Keep `backend="opencv"` for the tested board path. `maix_native` remains an
   experimental green-LAB fallback and is not configured for the white rail.
5. Place the real ball at at least five surveyed positions. Record the
   **filtered rod-view u pixel shown on screen/console** and physical x in mm.
   Enter ordered `[u_px, x_mm]` points in `CALIBRATION["points"]`. Pixel values
   must strictly increase and physical positions must be either all strictly
   increasing or all strictly decreasing; a folded mapping is rejected.
6. Repeat the position check at negative, zero, and positive rod angles. If
   residual error varies with rod angle, a single 1-D table is insufficient:
   fix the camera/rod geometry or extend calibration using actual rod angle.
7. Validate independent points. Only after the maximum error satisfies the
   project budget should `CALIBRATION["quality"]` be set to 1–100 and
   `CALIBRATION["valid"]` be changed to `True`.
8. Confirm sign: positive x and velocity must match the STM32 convention before
   enabling closed-loop motor movement.

No supplied threshold, ROI, perspective point, quality value, or calibration
point is claimed to be correct for the physical car.

## Detector

The current bench path processes the configured 305x38 BGR outer rail-search
view. It is intended only for the small-angle manual test; actual ball pixels
are accepted inside the narrower dynamic centerline band:

1. detect a long bright, low-chroma white rail and constrain its rotated
   thickness so a bright background filling the ROI is rejected;
2. verify current-frame white-rail support before using cached geometry;
3. derive a per-frame ball brightness ceiling from the measured white rail,
   then count compact darker, low-chroma pixels in each center-band column;
4. reject runs by width, area, peak, tapered edges, fill, symmetry, texture,
   ambiguity, and distance from the tracker prediction.

Set `DETECTOR["rail_color_mode"]="green"` to restore the previous
green-dominance rail and low-excess-green ball masks.

Three strict observations are required before lock. After lock, slightly weaker
reflections are accepted only near the predicted position. A one-frame
innovation over 8 px is held pending; a consistent second frame starts a fresh
three-hit lock instead of immediately moving the valid state.

Loss of the current rail, an ambiguous candidate, a pending jump, or any
prediction fails closed for control. Predicted positions remain available only for local display/diagnostics.
They are folded into `VALID=0`, and invalid UART x/v fields use sentinels.

The yellow diagnostic centerline is bounded by the detected rail contour's
projected endpoints, so it shows the measured half-pipe length instead of
extending the fitted infinite line across the whole image.

The previous full-frame local-contrast method is not the default because the
rail's bright and dark horizontal edges overwhelmed the steel-ball response.
The included real-frame test also checks rail angles from -10 to +10 degrees.

## Run on MaixCAM-Pro

For MaixVision's temporary **Run** action, select the generated `main.py`.
It expands all local Python modules into ordinary source lines, because that
action may copy only the selected file to `/tmp/maixpy_run`. Do not select
`app_main.py` by itself.

After changing `config.py` or another local source file, regenerate the
single-file entry point on the computer:

```bash
python3 build_standalone.py
```

For an installed/package app, the modular files may instead be copied together.
The code uses current MaixPy interfaces:

```python
camera.Camera(320, 180, image.Format.FMT_BGR888, fps=60, buff_num=1)
image.image2cv(camera_image, ensure_bgr=False, copy=False)
pinmap.set_pin_function("A16", "UART0_TX")
pinmap.set_pin_function("A17", "UART0_RX")
uart.UART("/dev/serial0", 115200)
```

The console reports measured whole-loop `fps` plus average `read`, `vision`,
and `show` milliseconds. The requested 60 fps is not treated as proof that the
sensor/firmware actually delivered 60 unique frames.

Useful detector fields are `tq` (rail quality), `rs` (current rail-support
percentage), `rf` (failed low-frequency rail refreshes), `bv` (adaptive ball
brightness ceiling), `amb` (ambiguous candidates), `jp` (large innovation
awaiting confirmation), and `cand` (accepted-shape candidate count).

After bench validation, package the app and configure it for automatic startup;
temporary MaixVision execution stops when the development session ends.

The optional physical screen diagnostics are controlled by `DEBUG["display"]`.
After tuning, disable them in software before covering the screen; physically
covering an actively rendered screen does not remove its processing cost. This
has no effect on UART telemetry.

## Desktop verification

From this directory:

```bash
python3 -m unittest discover -s tests -v
```

Desktop visual tests require Python, NumPy, and OpenCV. Protocol, calibration,
and tracker code use only the Python standard library.
