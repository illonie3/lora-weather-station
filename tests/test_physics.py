"""Automated unit tests for lora_weather.physics."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from lora_weather.physics import (  # noqa: E402
    absolute_humidity_gm3,
    classify_pressure_trend,
    dew_point_c,
    sea_level_pressure_hpa,
    zambretti_forecast,
)


class TestWeatherPhysics(unittest.TestCase):
    def test_dew_point_reference_values(self) -> None:
        self.assertAlmostEqual(dew_point_c(20.0, 100.0), 20.0, delta=0.05)
        self.assertAlmostEqual(dew_point_c(20.0, 50.0), 9.26, delta=0.1)
        self.assertAlmostEqual(dew_point_c(-5.0, 80.0), -7.9, delta=0.15)
        with self.assertRaises(ValueError):
            dew_point_c(20.0, 0.0)

    def test_absolute_humidity_reference_value(self) -> None:
        # At 20 C and 50% RH, standard absolute humidity is ~8.65 g/m^3
        self.assertAlmostEqual(absolute_humidity_gm3(20.0, 50.0), 8.64, delta=0.1)
        self.assertEqual(absolute_humidity_gm3(20.0, 0.0), 0.0)

    def test_sea_level_pressure_reduction(self) -> None:
        self.assertAlmostEqual(sea_level_pressure_hpa(1013.25, 0.0, 15.0), 1013.25, delta=0.01)
        # 100 m elevation adds ~11.9 hPa at 15 C
        self.assertAlmostEqual(sea_level_pressure_hpa(1001.2, 100.0, 15.0), 1013.1, delta=0.2)

    def test_zambretti_trends_and_extreme_clamping(self) -> None:
        self.assertEqual(classify_pressure_trend(-2.0), "falling")
        self.assertEqual(classify_pressure_trend(0.5), "steady")
        self.assertEqual(classify_pressure_trend(2.1), "rising")

        fine = zambretti_forecast(1035.0, 0.2, month=7, hemisphere="N")
        self.assertEqual(fine.code, "A")
        self.assertEqual(fine.trend, "steady")

        storm = zambretti_forecast(960.0, -3.5, month=1, hemisphere="N")
        self.assertEqual(storm.code, "X")
        self.assertEqual(storm.trend, "falling")

        improving = zambretti_forecast(1018.0, 2.5, month=7, hemisphere="N")
        self.assertEqual(improving.trend, "rising")
        self.assertIn(improving.code, {"B", "C", "F"})


if __name__ == "__main__":
    unittest.main()
