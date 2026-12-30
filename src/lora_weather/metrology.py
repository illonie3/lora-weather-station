"""Metrological comparison (sensor vs reference station) and RF link quality metrics."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import sys

from lora_weather.config import StationConfig
from lora_weather.physics import ZambrettiForecast, zambretti_forecast
from lora_weather.protocol import PacketLossStats, compute_packet_loss
from lora_weather.storage import ReferenceObservation, StoredSensorReading, WeatherStore


@dataclass(frozen=True)
class BiasStats:
    """Error metrics for (sensor - reference) paired measurements."""

    count: int
    mean_bias: float
    mae: float
    rmse: float
    min_delta: float
    max_delta: float


@dataclass(frozen=True)
class RadioLinkSummary:
    """RF link quality metrics (packet loss, RSSI, SNR)."""

    packet_loss: PacketLossStats
    rssi_mean_dbm: float | None
    rssi_min_dbm: float | None
    snr_mean_db: float | None
    snr_min_db: float | None


@dataclass(frozen=True)
class MetrologyReport:
    """Consolidated station status, Zambretti forecast, RF link and bias summary."""

    latest: StoredSensorReading | None
    delta_hpa_3h: float | None
    forecast: ZambrettiForecast | None
    radio: RadioLinkSummary
    temp_bias: BiasStats | None
    humidity_bias: BiasStats | None
    pressure_bias: BiasStats | None


def pair_observations(
    sensor_rows: Sequence[StoredSensorReading],
    ref_rows: Sequence[ReferenceObservation],
    *,
    max_delta_seconds: int = 1800,
) -> list[tuple[StoredSensorReading, ReferenceObservation]]:
    """Pair each sensor sample with the closest reference sample within max_delta_seconds."""
    if not sensor_rows or not ref_rows:
        return []

    pairs: list[tuple[StoredSensorReading, ReferenceObservation]] = []
    for sensor in sensor_rows:
        best_ref: ReferenceObservation | None = None
        best_gap = max_delta_seconds + 1
        for ref in ref_rows:
            gap = abs(sensor.received_ts - ref.observed_ts)
            if gap < best_gap:
                best_gap = gap
                best_ref = ref
        if best_ref is not None and best_gap <= max_delta_seconds:
            pairs.append((sensor, best_ref))
    return pairs


def compute_bias_stats(deltas: Sequence[float]) -> BiasStats | None:
    """Compute mean bias, MAE, RMSE and extremes for a sequence of (sensor - ref) deltas."""
    if not deltas:
        return None
    n = len(deltas)
    mean_bias = sum(deltas) / n
    mae = sum(abs(d) for d in deltas) / n
    rmse = math.sqrt(sum(d * d for d in deltas) / n)
    return BiasStats(
        count=n,
        mean_bias=round(mean_bias, 3),
        mae=round(mae, 3),
        rmse=round(rmse, 3),
        min_delta=round(min(deltas), 3),
        max_delta=round(max(deltas), 3),
    )


def compute_radio_link_summary(sensor_rows: Sequence[StoredSensorReading]) -> RadioLinkSummary:
    """Summarize packet loss, RSSI and SNR over a window of received sensor frames."""
    loss = compute_packet_loss([r.seq for r in sensor_rows])
    rssis = [r.rssi_dbm for r in sensor_rows if r.rssi_dbm is not None]
    snrs = [r.snr_db for r in sensor_rows if r.snr_db is not None]
    return RadioLinkSummary(
        packet_loss=loss,
        rssi_mean_dbm=round(sum(rssis) / len(rssis), 1) if rssis else None,
        rssi_min_dbm=round(min(rssis), 1) if rssis else None,
        snr_mean_db=round(sum(snrs) / len(snrs), 1) if snrs else None,
        snr_min_db=round(min(snrs), 1) if snrs else None,
    )


def build_metrology_report(
    store: WeatherStore,
    cfg: StationConfig,
    *,
    hours: float = 24.0,
    max_pair_gap_seconds: int = 1800,
    now_ts: int | None = None,
) -> MetrologyReport:
    """Build an end-to-end metrology, forecast and RF link report from SQLite."""
    sensor_rows = store.get_recent_sensor_readings(cfg.lora_node_id, hours=hours, now_ts=now_ts)
    ref_rows = store.get_recent_reference_readings(hours=hours, now_ts=now_ts)
    latest = store.get_latest_sensor_reading(cfg.lora_node_id)
    delta_3h = store.get_pressure_delta_3h(cfg.lora_node_id)

    forecast: ZambrettiForecast | None = None
    if latest is not None and delta_3h is not None:
        month = datetime.fromtimestamp(latest.received_ts, tz=timezone.utc).month
        forecast = zambretti_forecast(
            latest.slp_hpa,
            delta_3h,
            month=month,
            hemisphere=cfg.hemisphere,
        )

    pairs = pair_observations(sensor_rows, ref_rows, max_delta_seconds=max_pair_gap_seconds)
    temp_deltas = [s.temp_c - r.temp_c for s, r in pairs]
    hum_deltas = [
        s.humidity_pct - r.humidity_pct
        for s, r in pairs
        if s.humidity_pct is not None and r.humidity_pct is not None
    ]
    pres_deltas = [
        s.slp_hpa - r.pressure_msl_hpa
        for s, r in pairs
        if r.pressure_msl_hpa is not None
    ]

    return MetrologyReport(
        latest=latest,
        delta_hpa_3h=delta_3h,
        forecast=forecast,
        radio=compute_radio_link_summary(sensor_rows),
        temp_bias=compute_bias_stats(temp_deltas),
        humidity_bias=compute_bias_stats(hum_deltas),
        pressure_bias=compute_bias_stats(pres_deltas),
    )


def format_report(report: MetrologyReport, *, hours: float = 24.0) -> str:
    """Render a compact plain-text engineering summary."""
    lines = [f"=== LoRa Weather Metrology Report (last {hours:g} h) ==="]
    if report.latest is None:
        lines.append("Latest sensor reading: none")
    else:
        lat = report.latest
        rh = "N/A" if lat.humidity_pct is None else f"{lat.humidity_pct:.1f}%"
        td = "N/A" if lat.dew_point_c is None else f"{lat.dew_point_c:.2f} C"
        ah = "N/A" if lat.abs_humidity_gm3 is None else f"{lat.abs_humidity_gm3:.2f} g/m3"
        lines.append(
            f"Latest [{lat.received_at_utc}] node={lat.node_id} seq={lat.seq}: "
            f"T={lat.temp_c:.2f} C | RH={rh} | QNH={lat.slp_hpa:.2f} hPa | "
            f"Td={td} | AH={ah} | Vbat={lat.vbat_mv / 1000.0:.3f} V"
        )

    if report.forecast is not None:
        fc = report.forecast
        lines.append(
            f"Zambretti (3h delta={fc.delta_hpa_3h:+.2f} hPa, {fc.trend}): "
            f"[{fc.code}] {fc.description} (Z={fc.z_number})"
        )
    else:
        lines.append("Zambretti: insufficient 3h barometric history")

    pl = report.radio.packet_loss
    rssi_str = "N/A" if report.radio.rssi_mean_dbm is None else f"mean={report.radio.rssi_mean_dbm:.1f} dBm (min={report.radio.rssi_min_dbm:.1f})"
    snr_str = "N/A" if report.radio.snr_mean_db is None else f"mean={report.radio.snr_mean_db:.1f} dB (min={report.radio.snr_min_db:.1f})"
    lines.append(
        f"RF Link: rx={pl.received}/{pl.expected} (loss={pl.loss_rate * 100:.1f}%, dup={pl.duplicates}) | "
        f"RSSI {rssi_str} | SNR {snr_str}"
    )

    def _fmt_bias(label: str, unit: str, stats: BiasStats | None) -> str:
        if stats is None:
            return f"Bias {label}: no paired reference data"
        return (
            f"Bias {label} (n={stats.count}): mean={stats.mean_bias:+.2f} {unit} | "
            f"MAE={stats.mae:.2f} {unit} | RMSE={stats.rmse:.2f} {unit} "
            f"[{stats.min_delta:+.2f}, {stats.max_delta:+.2f}]"
        )

    lines.append(_fmt_bias("Temp", "C", report.temp_bias))
    lines.append(_fmt_bias("Humidity", "%RH", report.humidity_bias))
    lines.append(_fmt_bias("QNH", "hPa", report.pressure_bias))
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Print station metrology and RF link report from SQLite.")
    parser.add_argument("--db", help="SQLite database path (overrides WEATHER_DB_PATH).")
    parser.add_argument("--node-id", type=int, help="Sensor node ID (overrides LORA_NODE_ID).")
    parser.add_argument("--hours", type=float, default=24.0, help="Lookback window in hours (default: 24).")
    parser.add_argument("--export-csv", help="Optional CSV output path for sensor readings.")
    parser.add_argument("--env-file", default=".env", help="Path to .env file (default: .env).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    base_cfg = StationConfig.from_env(args.env_file)
    cfg = StationConfig(
        latitude=base_cfg.latitude,
        longitude=base_cfg.longitude,
        altitude_m=base_cfg.altitude_m,
        hemisphere=base_cfg.hemisphere,
        db_path=base_cfg.db_path if not args.db else base_cfg.db_path.__class__(args.db).expanduser(),
        lora_frequency_mhz=base_cfg.lora_frequency_mhz,
        lora_node_id=base_cfg.lora_node_id if args.node_id is None else args.node_id,
        api_timeout_seconds=base_cfg.api_timeout_seconds,
    )
    store = WeatherStore(cfg.db_path)
    store.initialize()

    report = build_metrology_report(store, cfg, hours=args.hours)
    print(format_report(report, hours=args.hours))

    if args.export_csv:
        count = store.export_sensor_csv(args.export_csv, node_id=cfg.lora_node_id)
        print(f"Exported {count} sensor rows to {args.export_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
