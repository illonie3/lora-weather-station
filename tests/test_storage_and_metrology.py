"""Automated unit tests for storage, Open-Meteo reference client, and metrology."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lora_weather.config import StationConfig  # noqa: E402
from lora_weather.metrology import build_metrology_report, format_report  # noqa: E402
from lora_weather.protocol import WeatherReading  # noqa: E402
from lora_weather.reference_api import (  # noqa: E402
    fetch_reference_observation,
    parse_open_meteo_payload,
)
from lora_weather.storage import ReferenceObservation, WeatherStore  # noqa: E402


class TestStorageAndMetrology(unittest.TestCase):
    def test_store_roundtrip_3h_delta_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "weather.db"
            csv_path = Path(tmp) / "export.csv"
            store = WeatherStore(db_path)
            store.initialize()

            t0 = datetime(2026, 12, 30, 9, 0, 0, tzinfo=timezone.utc)
            t1 = t0 + timedelta(hours=3)

            store.insert_sensor_reading(
                WeatherReading(node_id=1, seq=10, temp_c=10.0, humidity_pct=70.0, pressure_pa=101500, vbat_mv=4100),
                altitude_m=35.0,
                rssi_dbm=-82.0,
                snr_db=9.5,
                received_at=t0,
            )
            store.insert_sensor_reading(
                WeatherReading(node_id=1, seq=12, temp_c=12.0, humidity_pct=65.0, pressure_pa=101200, vbat_mv=4090),
                altitude_m=35.0,
                rssi_dbm=-85.0,
                snr_db=8.0,
                received_at=t1,
            )

            delta_3h = store.get_pressure_delta_3h(node_id=1)
            self.assertIsNotNone(delta_3h)
            self.assertAlmostEqual(delta_3h, -3.0, delta=0.1)

            exported = store.export_sensor_csv(csv_path, node_id=1)
            self.assertEqual(exported, 2)
            lines = csv_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("slp_hpa", lines[0])

    def test_reference_upsert_is_idempotent_and_metrology_computes_exact_bias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "weather.db"
            store = WeatherStore(db_path)
            store.initialize()

            t0 = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
            t1 = t0 + timedelta(hours=3)

            # Sensor reads +1.5 C warmer at t0 and +0.5 C warmer at t1 -> mean bias = +1.0 C, MAE = 1.0 C
            store.insert_sensor_reading(
                WeatherReading(node_id=1, seq=1, temp_c=11.5, humidity_pct=60.0, pressure_pa=101600, vbat_mv=4120),
                altitude_m=0.0,
                rssi_dbm=-80.0,
                snr_db=10.0,
                received_at=t0,
            )
            store.insert_sensor_reading(
                WeatherReading(node_id=1, seq=3, temp_c=12.5, humidity_pct=55.0, pressure_pa=101300, vbat_mv=4100),
                altitude_m=0.0,
                rssi_dbm=-84.0,
                snr_db=8.0,
                received_at=t1,
            )

            ref0 = ReferenceObservation(
                observed_at_utc="2026-12-30T10:00:00Z",
                observed_ts=int(t0.timestamp()),
                source="open-meteo:meteofrance",
                temp_c=10.0,
                humidity_pct=62.0,
                pressure_msl_hpa=1016.0,
            )
            ref1 = ReferenceObservation(
                observed_at_utc="2026-12-30T13:00:00Z",
                observed_ts=int(t1.timestamp()),
                source="open-meteo:meteofrance",
                temp_c=12.0,
                humidity_pct=57.0,
                pressure_msl_hpa=1013.0,
            )
            store.upsert_reference_reading(ref0)
            store.upsert_reference_reading(ref0)  # Duplicate upsert must not double-count
            store.upsert_reference_reading(ref1)

            cfg = StationConfig(altitude_m=0.0, hemisphere="N", db_path=db_path, lora_node_id=1)
            report = build_metrology_report(store, cfg, hours=24.0, now_ts=int(t1.timestamp()) + 60)

            self.assertIsNotNone(report.temp_bias)
            self.assertEqual(report.temp_bias.count, 2)
            self.assertAlmostEqual(report.temp_bias.mean_bias, 1.0, delta=0.01)
            self.assertAlmostEqual(report.temp_bias.mae, 1.0, delta=0.01)
            self.assertAlmostEqual(report.radio.packet_loss.loss_rate, 1 / 3, delta=0.01)
            self.assertIsNotNone(report.forecast)
            self.assertEqual(report.forecast.trend, "falling")
            rendered = format_report(report)
            self.assertIn("Bias Temp (n=2): mean=+1.00 C", rendered)

    def test_open_meteo_parser_and_network_error_handling(self) -> None:
        sample = {
            "current": {
                "time": "2026-12-30T13:00",
                "temperature_2m": 7.4,
                "relative_humidity_2m": 81,
                "pressure_msl": 1021.8,
                "surface_pressure": 1017.2,
                "wind_speed_10m": 12.6,
                "weather_code": 3,
            }
        }
        obs = parse_open_meteo_payload(sample)
        self.assertEqual(obs.observed_at_utc, "2026-12-30T13:00:00Z")
        self.assertAlmostEqual(obs.temp_c, 7.4)
        self.assertAlmostEqual(obs.pressure_msl_hpa, 1021.8)
        self.assertEqual(obs.weather_code, 3)

        with patch(
            "lora_weather.reference_api.urllib.request.urlopen",
            side_effect=urllib.error.URLError("offline"),
        ):
            with self.assertRaises(RuntimeError):
                fetch_reference_observation(48.8566, 2.3522)


if __name__ == "__main__":
    unittest.main()
