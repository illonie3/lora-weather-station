"""Zero-dependency Open-Meteo (Meteo-France model) reference weather collector."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from lora_weather.config import StationConfig
from lora_weather.storage import ReferenceObservation, WeatherStore, parse_utc_timestamp

LOGGER = logging.getLogger("lora_weather.reference_api")

DEFAULT_OPEN_METEO_URL = "https://api.open-meteo.com/v1/meteofrance"
CURRENT_FIELDS = (
    "temperature_2m,relative_humidity_2m,pressure_msl,surface_pressure,wind_speed_10m,weather_code"
)


def build_open_meteo_url(
    latitude: float,
    longitude: float,
    *,
    base_url: str = DEFAULT_OPEN_METEO_URL,
) -> str:
    """Build the Open-Meteo current-conditions request URL (UTC, no API key required)."""
    params = urllib.parse.urlencode(
        {
            "latitude": f"{latitude:.4f}",
            "longitude": f"{longitude:.4f}",
            "current": CURRENT_FIELDS,
            "timezone": "UTC",
        }
    )
    return f"{base_url}?{params}"


def parse_open_meteo_payload(
    payload: dict[str, Any],
    *,
    source: str = "open-meteo:meteofrance",
) -> ReferenceObservation:
    """Validate and convert an Open-Meteo JSON response into ReferenceObservation."""
    current = payload.get("current")
    if not isinstance(current, dict):
        raise ValueError("Missing 'current' object in Open-Meteo response")

    raw_time = current.get("time")
    raw_temp = current.get("temperature_2m")
    if not isinstance(raw_time, str) or raw_temp is None:
        raise ValueError("Incomplete 'current' observation in Open-Meteo response")

    iso_utc, epoch_ts = parse_utc_timestamp(raw_time)

    def _opt_float(key: str) -> float | None:
        val = current.get(key)
        return None if val is None else float(val)

    raw_code = current.get("weather_code")
    return ReferenceObservation(
        observed_at_utc=iso_utc,
        observed_ts=epoch_ts,
        source=source,
        temp_c=float(raw_temp),
        humidity_pct=_opt_float("relative_humidity_2m"),
        pressure_msl_hpa=_opt_float("pressure_msl"),
        surface_pressure_hpa=_opt_float("surface_pressure"),
        wind_speed_kmh=_opt_float("wind_speed_10m"),
        weather_code=None if raw_code is None else int(raw_code),
    )


def fetch_reference_observation(
    latitude: float,
    longitude: float,
    *,
    timeout: float = 15.0,
    base_url: str = DEFAULT_OPEN_METEO_URL,
    source: str = "open-meteo:meteofrance",
) -> ReferenceObservation:
    """Fetch current reference weather conditions from Open-Meteo."""
    url = build_open_meteo_url(latitude, longitude, base_url=base_url)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "lora-weather-station/0.1"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"Open-Meteo HTTP {exc.code}: {body}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Open-Meteo network error: {exc}") from exc

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from Open-Meteo: {exc}") from exc

    return parse_open_meteo_payload(payload, source=source)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch and store current reference weather from Open-Meteo (Meteo-France)."
    )
    parser.add_argument("--lat", type=float, help="Station latitude (overrides STATION_LAT).")
    parser.add_argument("--lon", type=float, help="Station longitude (overrides STATION_LON).")
    parser.add_argument("--db", help="SQLite database path (overrides WEATHER_DB_PATH).")
    parser.add_argument("--url", default=DEFAULT_OPEN_METEO_URL, help="Open-Meteo API endpoint URL.")
    parser.add_argument("--dry-run", action="store_true", help="Print observation without writing to SQLite.")
    parser.add_argument("--env-file", default=".env", help="Path to .env file (default: .env).")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _build_parser().parse_args(argv)
    cfg = StationConfig.from_env(args.env_file)

    lat = cfg.latitude if args.lat is None else args.lat
    lon = cfg.longitude if args.lon is None else args.lon
    db_path = args.db or cfg.db_path

    try:
        obs = fetch_reference_observation(
            lat,
            lon,
            timeout=cfg.api_timeout_seconds,
            base_url=args.url,
        )
    except Exception as exc:
        LOGGER.error("Reference weather fetch failed: %s", exc)
        return 1

    LOGGER.info(
        "Reference [%s] %s: T=%.2f C | RH=%s%% | MSLP=%s hPa | Wind=%s km/h",
        obs.source,
        obs.observed_at_utc,
        obs.temp_c,
        "N/A" if obs.humidity_pct is None else f"{obs.humidity_pct:.1f}",
        "N/A" if obs.pressure_msl_hpa is None else f"{obs.pressure_msl_hpa:.2f}",
        "N/A" if obs.wind_speed_kmh is None else f"{obs.wind_speed_kmh:.1f}",
    )

    if not args.dry_run:
        store = WeatherStore(db_path)
        store.initialize()
        store.upsert_reference_reading(obs)
        LOGGER.info("Stored reference observation in %s", store.db_path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
