# UART telemetry protocol v2

MaixCAM-Pro sends one fixed **10-byte** frame after each processed camera
frame. Only the position and velocity required by the STM32 balance controller
cross the UART. Multi-byte fields and the CRC are little-endian.

| Offset | Size | Field | Encoding |
|---:|---:|---|---|
| 0 | 2 | header | `AA 55` |
| 2 | 1 | version | `02` |
| 3 | 1 | status | bit 0 `VALID`, bit 1 `CAL_OK`; bits 2–7 must be zero |
| 4 | 2 | x | signed, 0.1 mm |
| 6 | 2 | velocity | signed, 0.1 mm/s |
| 8 | 2 | CRC | CRC-16/CCITT-FALSE over bytes 0–7 |

CRC parameters: polynomial `0x1021`, initial value `0xFFFF`, `RefIn=false`,
`RefOut=false`, `XorOut=0`. The CRC is appended low byte first.

## Status and safety semantics

- `VALID=1`: x and velocity are a current, usable real detection.
- `CAL_OK=1`: the pixel-to-millimetre calibration has been physically measured
  and confirmed.
- `VALID=1,CAL_OK=0` is allowed for UART/display bring-up, but the STM32 must
  not drive the mechanism from it.
- `VALID=0` requires `x=velocity=-32768` (`0x8000`). A lost ball is never
  represented as position zero.
- A frame with a reserved status bit, a sentinel in a valid measurement, or a
  non-sentinel value in an invalid measurement is rejected.

Tracker lock, prediction, reacquisition, confidence, raw pixels, source time,
sequence, and processing time remain local MaixCAM diagnostics. They are folded
into the sender's `VALID` decision rather than transmitted. STM32 uses its own
`rx_ms` to reject stale data.

The closed-loop gates are therefore:

```text
MeasurementValid = VALID and x/v are not sentinels
ControlReady     = MeasurementValid and CAL_OK
```

Canonical test vector:

```text
AA 55 02 03 0C FE D2 04 A9 54
```

This decodes as `VALID=1`, `CAL_OK=1`, x `-50.0 mm`, velocity
`123.4 mm/s`, CRC `0x54A9`.
