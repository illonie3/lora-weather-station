"""Automated tests for LoRa receiver processing, simulation CLI, and Linux deployment files."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lora_weather.config import StationConfig  # noqa: E402
from lora_weather.metrology import build_metrology_report  # noqa: E402
from lora_weather.protocol import FLAG_LOW_BATTERY, WeatherReading, encode_frame  # noqa: E402
from lora_weather.receiver import (  # noqa: E402
    RadioPacket,
    SimulatedRadioBackend,
    main as receiver_main,
    process_packet,
    run_receiver_loop,
)
from lora_weather.storage import WeatherStore  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


class _ListBackend:
    def __init__(self, packets: list[RadioPacket]) -> None:
        self._packets = list(packets)
        self.closed = False

    def receive(self, timeout_seconds: float = 1.0) -> RadioPacket | None:
        del timeout_seconds
        return self._packets.pop(0) if self._packets else None

    def close(self) -> None:
        self.closed = True


class TestReceiverAndDeployment(unittest.TestCase):
    def test_receiver_loop_persists_valid_frames_and_skips_corrupted_or_foreign_nodes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "weather.db"
            cfg = StationConfig(altitude_m=35.0, hemisphere="N", db_path=db_path, lora_node_id=1)
            store = WeatherStore(db_path)
            store.initialize()

            valid_payload = encode_frame(
                WeatherReading(
                    node_id=1,
                    seq=5,
                    temp_c=8.25,
                    humidity_pct=77.5,
                    pressure_pa=101400,
                    vbat_mv=3400,
                    flags=FLAG_LOW_BATTERY,
                )
            )
            corrupted = bytearray(valid_payload)
            corrupted[4] ^= 0xFF
            other_node_payload = encode_frame(
                WeatherReading(node_id=2, seq=1, temp_c=15.0, humidity_pct=50.0, pressure_pa=101200, vbat_mv=4100)
            )

            t0 = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
            backend = _ListBackend(
                [
                    RadioPacket(payload=bytes(corrupted), rssi_dbm=-110.0, snr_db=-4.0, received_at=t0),
                    RadioPacket(payload=other_node_payload, rssi_dbm=-85.0, snr_db=7.0, received_at=t0),
                    RadioPacket(payload=valid_payload, rssi_dbm=-79.5, snr_db=10.2, received_at=t0),
                ]
            )

            stored = run_receiver_loop(backend, store, cfg, allowed_node_id=1, stop_on_empty=True)
            self.assertEqual(stored, 1)
            self.assertTrue(backend.closed)

            latest = store.get_latest_sensor_reading(1)
            self.assertIsNotNone(latest)
            self.assertEqual(latest.seq, 5)
            self.assertAlmostEqual(latest.temp_c, 8.25)
            self.assertAlmostEqual(latest.rssi_dbm, -79.5)
            self.assertAlmostEqual(latest.snr_db, 10.2)

    def test_simulate_mode_generates_3h_history_and_zambretti_forecast(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sim.db"
            exit_code = receiver_main(["--mode", "simulate", "--db", str(db_path), "--count", "4"])
            self.assertEqual(exit_code, 0)

            cfg = StationConfig(altitude_m=35.0, hemisphere="N", db_path=db_path, lora_node_id=1)
            store = WeatherStore(db_path)
            report = build_metrology_report(store, cfg, hours=24.0)

            self.assertIsNotNone(report.latest)
            self.assertEqual(report.latest.seq, 4)
            self.assertIsNotNone(report.delta_hpa_3h)
            self.assertLess(report.delta_hpa_3h, -2.0)
            self.assertIsNotNone(report.forecast)
            self.assertEqual(report.forecast.trend, "falling")

    def test_process_packet_accepts_all_nodes_when_filter_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "multi.db"
            cfg = StationConfig(db_path=db_path)
            store = WeatherStore(db_path)
            store.initialize()

            pkt = SimulatedRadioBackend(node_id=7, count=1).receive()
            self.assertIsNotNone(pkt)
            decoded = process_packet(pkt, store, cfg, allowed_node_id=None)
            self.assertIsNotNone(decoded)
            self.assertEqual(decoded.node_id, 7)

    def test_linux_deployment_files_use_strict_lf_and_placeholders(self) -> None:
        linux_files = [
            REPO_ROOT / "scripts" / "install_pi.sh",
            REPO_ROOT / "systemd" / "lora-weather-receiver.service",
            REPO_ROOT / "systemd" / "lora-weather-reference.service",
            REPO_ROOT / "systemd" / "lora-weather-reference.timer",
        ]
        for path in linux_files:
            self.assertTrue(path.is_file(), f"Missing deployment file: {path}")
            raw = path.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF line ending detected in {path}")

        for service in ("lora-weather-receiver.service", "lora-weather-reference.service"):
            text = (REPO_ROOT / "systemd" / service).read_text(encoding="utf-8")
            self.assertIn("__USER__", text)
            self.assertIn("__INSTALL_DIR__", text)
            self.assertIn("MemoryMax=", text)

        install_sh = (REPO_ROOT / "scripts" / "install_pi.sh").read_text(encoding="utf-8")
        self.assertIn("chown", install_sh)
        self.assertIn("chmod 600", install_sh)


if __name__ == "__main__":
    unittest.main()
