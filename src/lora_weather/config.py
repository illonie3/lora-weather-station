"""Zero-dependency configuration loader for lora-weather-station."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


def load_dotenv(env_path: Path | str = ".env") -> None:
    """Load key=value pairs from a .env file without overriding existing env vars."""
    path = Path(env_path)
    if not path.is_file():
        return

    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]

        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class StationConfig:
    """Validated station location, storage and 868 MHz radio settings."""

    latitude: float = 48.8566
    longitude: float = 2.3522
    altitude_m: float = 35.0
    hemisphere: str = "N"
    db_path: Path = Path("./data/weather.db")
    lora_frequency_mhz: float = 868.1
    lora_node_id: int = 1
    lora_spreading_factor: int = 7
    lora_bandwidth_khz: int = 125
    lora_coding_rate: int = 5
    api_timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls, env_path: Path | str = ".env") -> StationConfig:
        load_dotenv(env_path)
        hemisphere = os.environ.get("STATION_HEMISPHERE", "N").strip().upper()
        if hemisphere not in {"N", "S"}:
            raise ValueError(f"STATION_HEMISPHERE must be 'N' or 'S', got {hemisphere!r}")

        freq = float(os.environ.get("LORA_FREQUENCY_MHZ", "868.1"))
        if not (863.0 <= freq <= 870.0):
            raise ValueError(f"LORA_FREQUENCY_MHZ must stay within EU 868 MHz ISM band, got {freq}")

        sf = int(os.environ.get("LORA_SPREADING_FACTOR", "7"))
        if not (7 <= sf <= 12):
            raise ValueError(f"LORA_SPREADING_FACTOR must be in 7..12, got {sf}")

        bw_khz = int(os.environ.get("LORA_BANDWIDTH_KHZ", "125"))
        if bw_khz not in {125, 250, 500}:
            raise ValueError(f"LORA_BANDWIDTH_KHZ must be 125, 250, or 500, got {bw_khz}")

        cr = int(os.environ.get("LORA_CODING_RATE", "5"))
        if not (5 <= cr <= 8):
            raise ValueError(f"LORA_CODING_RATE must be in 5..8, got {cr}")

        return cls(
            latitude=float(os.environ.get("STATION_LAT", "48.8566")),
            longitude=float(os.environ.get("STATION_LON", "2.3522")),
            altitude_m=float(os.environ.get("STATION_ALTITUDE_M", "35.0")),
            hemisphere=hemisphere,
            db_path=Path(os.environ.get("WEATHER_DB_PATH", "./data/weather.db")).expanduser(),
            lora_frequency_mhz=freq,
            lora_node_id=int(os.environ.get("LORA_NODE_ID", "1")),
            lora_spreading_factor=sf,
            lora_bandwidth_khz=bw_khz,
            lora_coding_rate=cr,
            api_timeout_seconds=max(1.0, float(os.environ.get("OPEN_METEO_TIMEOUT_SECONDS", "15"))),
        )
