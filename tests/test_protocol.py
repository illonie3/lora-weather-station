"""Automated unit tests for lora_weather.protocol."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lora_weather.protocol import (  # noqa: E402
    FLAG_HUMIDITY_MISSING,
    FLAG_LOW_BATTERY,
    FRAME_SIZE,
    WeatherReading,
    compute_packet_loss,
    crc16_ccitt,
    decode_frame,
    encode_frame,
)


class TestLoRaProtocol(unittest.TestCase):
    def test_crc16_ccitt_standard_vector(self) -> None:
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)

    def test_encode_decode_roundtrip_negative_temp_and_flags(self) -> None:
        reading = WeatherReading(
            node_id=1,
            seq=4096,
            temp_c=-18.45,
            humidity_pct=64.25,
            pressure_pa=101325,
            vbat_mv=3920,
            flags=FLAG_LOW_BATTERY,
        )
        raw = encode_frame(reading)
        self.assertEqual(len(raw), FRAME_SIZE)
        self.assertEqual(FRAME_SIZE, 17)

        decoded = decode_frame(raw)
        self.assertEqual(decoded, reading)
        self.assertAlmostEqual(decoded.pressure_hpa, 1013.25)
        self.assertAlmostEqual(decoded.vbat_v, 3.92)
        self.assertTrue(decoded.is_low_battery)
        self.assertFalse(decoded.has_sensor_error)

    def test_missing_humidity_sets_sentinel_and_flag(self) -> None:
        reading = WeatherReading(
            node_id=2,
            seq=1,
            temp_c=21.5,
            humidity_pct=None,
            pressure_pa=100850,
            vbat_mv=4150,
        )
        decoded = decode_frame(encode_frame(reading))
        self.assertIsNone(decoded.humidity_pct)
        self.assertTrue(bool(decoded.flags & FLAG_HUMIDITY_MISSING))

    def test_decode_rejects_corrupted_bit_or_bad_length(self) -> None:
        raw = bytearray(
            encode_frame(
                WeatherReading(node_id=1, seq=7, temp_c=15.0, humidity_pct=50.0, pressure_pa=101000, vbat_mv=4000)
            )
        )
        raw[5] ^= 0x01  # Flip a single bit in temperature payload
        with self.assertRaises(ValueError):
            decode_frame(bytes(raw))

        with self.assertRaises(ValueError):
            decode_frame(b"\x01\x02\x03")

    def test_packet_loss_handles_gaps_duplicates_and_uint16_wraparound(self) -> None:
        stats = compute_packet_loss([65534, 65535, 65535, 1, 2])
        # Missing seq=0, duplicate seq=65535 -> 4 unique received, 5 expected, 1 lost
        self.assertEqual(stats.received, 4)
        self.assertEqual(stats.expected, 5)
        self.assertEqual(stats.lost, 1)
        self.assertEqual(stats.duplicates, 1)
        self.assertAlmostEqual(stats.loss_rate, 0.2)

    def test_packet_loss_handles_probe_reboot(self) -> None:
        stats = compute_packet_loss([500, 501, 0, 1, 2])
        self.assertEqual(stats.received, 5)
        self.assertEqual(stats.lost, 0)
        self.assertEqual(stats.duplicates, 0)

        stats_high = compute_packet_loss([40000, 0, 1])
        self.assertEqual(stats_high.received, 3)
        self.assertEqual(stats_high.lost, 0)

        stats_missed_zero = compute_packet_loss([500, 2, 3])
        self.assertEqual(stats_missed_zero.received, 3)
        self.assertEqual(stats_missed_zero.lost, 2)


if __name__ == "__main__":
    unittest.main()
