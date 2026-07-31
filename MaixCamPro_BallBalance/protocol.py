"""Minimal UART telemetry shared by MaixCAM-Pro and STM32.

Wire format is exactly 10 bytes, little-endian:

  0..1   AA 55
  2      version (2)
  3      status: bit0 VALID, bit1 CAL_OK; all other bits zero
  4..5   x in 0.1 mm, signed
  6..7   velocity in 0.1 mm/s, signed
  8..9   CRC-16/CCITT-FALSE over bytes 0..7, little-endian

Only values required by the balance controller cross the UART. Frame age is
measured by the STM32 receive clock; detector diagnostics stay on MaixCAM.
"""

import math
import struct


HEADER = b"\xAA\x55"
VERSION = 2
FRAME_LEN = 10
INVALID_I16 = -32768

FLAG_VALID = 1 << 0
FLAG_CAL_OK = 1 << 1
_ALLOWED_FLAGS = FLAG_VALID | FLAG_CAL_OK

_PAYLOAD_FORMAT = "<2sBBhh"
_PAYLOAD_LEN = struct.calcsize(_PAYLOAD_FORMAT)


def crc16_ccitt_false(data):
    """CRC-16/CCITT-FALSE: poly=0x1021, init=0xFFFF, no reflection/xor."""
    crc = 0xFFFF
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def fixed_tenth(value):
    """Convert a finite float to signed 0.1-unit fixed point."""
    if value is None or not math.isfinite(float(value)):
        raise ValueError("fixed-point input must be finite")
    return int(round(float(value) * 10.0))


def pack_fixed(x_tenth_mm, v_tenth_mm_s, flags):
    """Pack one minimal frame, failing closed to the invalid sentinel."""
    flags = int(flags) & _ALLOWED_FLAGS
    valid = bool(flags & FLAG_VALID)

    if valid:
        try:
            x_tenth_mm = int(x_tenth_mm)
            v_tenth_mm_s = int(v_tenth_mm_s)
            if not (-32767 <= x_tenth_mm <= 32767):
                valid = False
            if not (-32767 <= v_tenth_mm_s <= 32767):
                valid = False
        except (TypeError, ValueError, OverflowError):
            valid = False

    if not valid:
        flags &= ~FLAG_VALID
        x_tenth_mm = INVALID_I16
        v_tenth_mm_s = INVALID_I16

    payload = struct.pack(
        _PAYLOAD_FORMAT,
        HEADER,
        VERSION,
        flags,
        x_tenth_mm,
        v_tenth_mm_s,
    )
    if len(payload) != _PAYLOAD_LEN or _PAYLOAD_LEN != 8:
        raise AssertionError("protocol payload size mismatch")
    return payload + struct.pack("<H", crc16_ccitt_false(payload))


def pack_measurement(x_mm, v_mm_s, flags):
    """Quantize position/velocity and pack one frame."""
    if int(flags) & FLAG_VALID:
        try:
            x_fixed = fixed_tenth(x_mm)
            v_fixed = fixed_tenth(v_mm_s)
        except (TypeError, ValueError, OverflowError):
            x_fixed = INVALID_I16
            v_fixed = INVALID_I16
            flags = int(flags) & ~FLAG_VALID
    else:
        x_fixed = INVALID_I16
        v_fixed = INVALID_I16
    return pack_fixed(x_fixed, v_fixed, flags)


def unpack_frame(frame, verify_crc=True):
    """Decode one complete frame; intended for tests and desktop tools."""
    if len(frame) != FRAME_LEN:
        raise ValueError("expected %d bytes, got %d" % (FRAME_LEN, len(frame)))
    payload = frame[:8]
    received_crc = struct.unpack("<H", frame[8:10])[0]
    if verify_crc and crc16_ccitt_false(payload) != received_crc:
        raise ValueError("CRC mismatch")

    header, version, flags, x_value, v_value = struct.unpack(
        _PAYLOAD_FORMAT, payload
    )
    if header != HEADER:
        raise ValueError("bad frame header")
    if version != VERSION:
        raise ValueError("unsupported protocol version")
    if flags & ~_ALLOWED_FLAGS:
        raise ValueError("reserved status bit is nonzero")

    if flags & FLAG_VALID:
        if x_value == INVALID_I16 or v_value == INVALID_I16:
            raise ValueError("valid frame uses invalid sentinel")
    elif x_value != INVALID_I16 or v_value != INVALID_I16:
        raise ValueError("invalid frame does not use required sentinels")

    return {
        "version": version,
        "flags": flags,
        "x_tenth_mm": x_value,
        "v_tenth_mm_s": v_value,
        "crc": received_crc,
    }
