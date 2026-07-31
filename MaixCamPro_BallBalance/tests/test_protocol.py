import struct
import unittest

from protocol import (
    FLAG_CAL_OK,
    FLAG_VALID,
    FRAME_LEN,
    INVALID_I16,
    crc16_ccitt_false,
    pack_fixed,
    pack_measurement,
    unpack_frame,
)


class ProtocolTests(unittest.TestCase):
    @staticmethod
    def _with_valid_crc(payload):
        return bytes(payload) + struct.pack("<H", crc16_ccitt_false(payload))

    def test_canonical_vector(self):
        frame = pack_fixed(
            x_tenth_mm=-500,
            v_tenth_mm_s=1234,
            flags=FLAG_VALID | FLAG_CAL_OK,
        )
        expected = bytes.fromhex("AA 55 02 03 0C FE D2 04 A9 54")
        self.assertEqual(frame, expected)
        self.assertEqual(len(frame), FRAME_LEN)

    def test_valid_without_calibration_carries_display_coordinates(self):
        decoded = unpack_frame(
            pack_measurement(
                x_mm=12.3,
                v_mm_s=-45.6,
                flags=FLAG_VALID,
            )
        )
        self.assertTrue(decoded["flags"] & FLAG_VALID)
        self.assertFalse(decoded["flags"] & FLAG_CAL_OK)
        self.assertEqual(decoded["x_tenth_mm"], 123)
        self.assertEqual(decoded["v_tenth_mm_s"], -456)

    def test_invalid_values_are_forced(self):
        decoded = unpack_frame(pack_measurement(0.0, 0.0, FLAG_CAL_OK))
        self.assertFalse(decoded["flags"] & FLAG_VALID)
        self.assertEqual(decoded["x_tenth_mm"], INVALID_I16)
        self.assertEqual(decoded["v_tenth_mm_s"], INVALID_I16)

    def test_nonfinite_and_overflow_fail_closed(self):
        cases = [
            (None, 0.0),
            (float("nan"), 0.0),
            (0.0, float("inf")),
            (4000.0, 0.0),
            (0.0, -4000.0),
        ]
        for x_mm, v_mm_s in cases:
            with self.subTest(x=x_mm, v=v_mm_s):
                decoded = unpack_frame(
                    pack_measurement(x_mm, v_mm_s, FLAG_VALID)
                )
                self.assertFalse(decoded["flags"] & FLAG_VALID)
                self.assertEqual(decoded["x_tenth_mm"], INVALID_I16)
                self.assertEqual(decoded["v_tenth_mm_s"], INVALID_I16)

    def test_crc_detects_corruption(self):
        frame = bytearray(pack_fixed(10, 20, FLAG_VALID))
        frame[4] ^= 0x01
        with self.assertRaisesRegex(ValueError, "CRC"):
            unpack_frame(bytes(frame))

    def test_decoder_rejects_reserved_and_semantic_conflicts(self):
        reserved = bytearray(pack_fixed(10, 20, FLAG_VALID)[:8])
        reserved[3] |= 0x04
        with self.assertRaisesRegex(ValueError, "reserved status"):
            unpack_frame(self._with_valid_crc(reserved))

        invalid = bytearray(pack_fixed(0, 0, 0)[:8])
        invalid[4:6] = struct.pack("<h", 0)
        with self.assertRaisesRegex(ValueError, "required sentinels"):
            unpack_frame(self._with_valid_crc(invalid))

        valid = bytearray(pack_fixed(10, 20, FLAG_VALID)[:8])
        valid[4:6] = struct.pack("<h", INVALID_I16)
        with self.assertRaisesRegex(ValueError, "invalid sentinel"):
            unpack_frame(self._with_valid_crc(valid))


if __name__ == "__main__":
    unittest.main()
