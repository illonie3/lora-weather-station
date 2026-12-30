"""Verify C++ firmware binary protocol contract and RF safety defaults."""

from __future__ import annotations

from pathlib import Path
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
FW_DIR = REPO_ROOT / "firmware" / "feather_32u4_bme280"


class TestFirmwareContract(unittest.TestCase):
    def test_firmware_files_exist_and_match_protocol_constants(self) -> None:
        ino = (FW_DIR / "feather_32u4_bme280.ino").read_text(encoding="utf-8")
        cfg = (FW_DIR / "config.example.h").read_text(encoding="utf-8")

        self.assertIn("static_assert(sizeof(WeatherFrame) == 17", ino)
        self.assertIn("PROTOCOL_VERSION = 1", ino)
        self.assertIn("0x1021", ino)
        self.assertIn("HUMIDITY_MISSING_RAW = 0xFFFF", ino)
        self.assertIn("rf95.sleep()", ino)

        # RF safety defaults in template header
        self.assertIn("#define ANTENNA_ATTACHED 0", cfg)
        self.assertIn("#define LORA_FREQ_MHZ 868.1f", cfg)
        self.assertIn("#define LORA_TX_POWER_DBM 14", cfg)

    def test_firmware_files_use_lf_line_endings(self) -> None:
        for name in ("feather_32u4_bme280.ino", "config.example.h"):
            raw = (FW_DIR / name).read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF detected in {name}")


if __name__ == "__main__":
    unittest.main()
