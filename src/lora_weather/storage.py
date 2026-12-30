"""SQLite WAL storage for LoRa telemetry and reference weather observations."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from lora_weather.physics import (
    absolute_humidity_gm3,
    dew_point_c,
    sea_level_pressure_hpa,
)
from lora_weather.protocol import WeatherReading


@dataclass(frozen=True)
class StoredSensorReading:
    """Hydrated sensor telemetry row loaded from SQLite."""

    id: int
    received_at_utc: str
    received_ts: int
    node_id: int
    seq: int
    temp_c: float
    humidity_pct: float | None
    pressure_pa: int
    slp_hpa: float | None
    dew_point_c: float | None
    abs_humidity_gm3: float | None
    vbat_mv: int
    flags: int
    rssi_dbm: float | None
    snr_db: float | None


@dataclass(frozen=True)
class ReferenceObservation:
    """Reference meteorological observation (e.g. Open-Meteo / Meteo-France)."""

    observed_at_utc: str
    observed_ts: int
    source: str
    temp_c: float
    humidity_pct: float | None
    pressure_msl_hpa: float | None
    surface_pressure_hpa: float | None = None
    wind_speed_kmh: float | None = None
    weather_code: int | None = None


def parse_utc_timestamp(raw: str) -> tuple[str, int]:
    """Parse an ISO-8601 UTC timestamp (Python 3.10+ safe) into (canonical_iso, epoch_s)."""
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), int(dt.timestamp())


class WeatherStore:
    """Lightweight SQLite store using WAL mode and explicit short transactions."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path).expanduser()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sensor_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at_utc TEXT NOT NULL,
                    received_ts INTEGER NOT NULL,
                    node_id INTEGER NOT NULL,
                    seq INTEGER NOT NULL,
                    temp_c REAL NOT NULL,
                    humidity_pct REAL,
                    pressure_pa INTEGER NOT NULL,
                    slp_hpa REAL,
                    dew_point_c REAL,
                    abs_humidity_gm3 REAL,
                    vbat_mv INTEGER NOT NULL,
                    flags INTEGER NOT NULL,
                    rssi_dbm REAL,
                    snr_db REAL
                );
                CREATE INDEX IF NOT EXISTS idx_sensor_node_ts
                    ON sensor_readings (node_id, received_ts);

                CREATE TABLE IF NOT EXISTS reference_readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    observed_at_utc TEXT NOT NULL,
                    observed_ts INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    temp_c REAL NOT NULL,
                    humidity_pct REAL,
                    pressure_msl_hpa REAL,
                    surface_pressure_hpa REAL,
                    wind_speed_kmh REAL,
                    weather_code INTEGER,
                    UNIQUE (source, observed_ts)
                );
                CREATE INDEX IF NOT EXISTS idx_reference_ts
                    ON reference_readings (observed_ts);
                """
            )

    def insert_sensor_reading(
        self,
        reading: WeatherReading,
        *,
        altitude_m: float = 0.0,
        rssi_dbm: float | None = None,
        snr_db: float | None = None,
        received_at: datetime | None = None,
    ) -> int:
        """Compute derived physical quantities and insert a decoded LoRa frame."""
        dt = (received_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        iso_utc = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        epoch_ts = int(dt.timestamp())

        slp: float | None = None
        if reading.pressure_pa > 0 and not reading.has_sensor_error:
            slp = sea_level_pressure_hpa(reading.pressure_hpa, altitude_m, reading.temp_c)
        td: float | None = None
        ah: float | None = None
        if reading.humidity_pct is not None and not reading.has_sensor_error:
            ah = absolute_humidity_gm3(reading.temp_c, reading.humidity_pct)
            if reading.humidity_pct > 0.0:
                td = dew_point_c(reading.temp_c, reading.humidity_pct)

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO sensor_readings (
                    received_at_utc, received_ts, node_id, seq,
                    temp_c, humidity_pct, pressure_pa, slp_hpa,
                    dew_point_c, abs_humidity_gm3, vbat_mv, flags,
                    rssi_dbm, snr_db
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iso_utc,
                    epoch_ts,
                    reading.node_id,
                    reading.seq,
                    reading.temp_c,
                    reading.humidity_pct,
                    reading.pressure_pa,
                    round(slp, 2) if slp is not None else None,
                    round(td, 2) if td is not None else None,
                    round(ah, 2) if ah is not None else None,
                    reading.vbat_mv,
                    reading.flags,
                    rssi_dbm,
                    snr_db,
                ),
            )
            return int(cursor.lastrowid)

    def upsert_reference_reading(self, obs: ReferenceObservation) -> None:
        """Insert or update a reference station observation keyed by (source, observed_ts)."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reference_readings (
                    observed_at_utc, observed_ts, source, temp_c, humidity_pct,
                    pressure_msl_hpa, surface_pressure_hpa, wind_speed_kmh, weather_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, observed_ts) DO UPDATE SET
                    observed_at_utc = excluded.observed_at_utc,
                    temp_c = excluded.temp_c,
                    humidity_pct = excluded.humidity_pct,
                    pressure_msl_hpa = excluded.pressure_msl_hpa,
                    surface_pressure_hpa = excluded.surface_pressure_hpa,
                    wind_speed_kmh = excluded.wind_speed_kmh,
                    weather_code = excluded.weather_code
                """,
                (
                    obs.observed_at_utc,
                    obs.observed_ts,
                    obs.source,
                    obs.temp_c,
                    obs.humidity_pct,
                    obs.pressure_msl_hpa,
                    obs.surface_pressure_hpa,
                    obs.wind_speed_kmh,
                    obs.weather_code,
                ),
            )

    @staticmethod
    def _row_to_sensor(row: sqlite3.Row) -> StoredSensorReading:
        return StoredSensorReading(
            id=int(row["id"]),
            received_at_utc=str(row["received_at_utc"]),
            received_ts=int(row["received_ts"]),
            node_id=int(row["node_id"]),
            seq=int(row["seq"]),
            temp_c=float(row["temp_c"]),
            humidity_pct=None if row["humidity_pct"] is None else float(row["humidity_pct"]),
            pressure_pa=int(row["pressure_pa"]),
            slp_hpa=None if row["slp_hpa"] is None else float(row["slp_hpa"]),
            dew_point_c=None if row["dew_point_c"] is None else float(row["dew_point_c"]),
            abs_humidity_gm3=None if row["abs_humidity_gm3"] is None else float(row["abs_humidity_gm3"]),
            vbat_mv=int(row["vbat_mv"]),
            flags=int(row["flags"]),
            rssi_dbm=None if row["rssi_dbm"] is None else float(row["rssi_dbm"]),
            snr_db=None if row["snr_db"] is None else float(row["snr_db"]),
        )

    @staticmethod
    def _row_to_reference(row: sqlite3.Row) -> ReferenceObservation:
        return ReferenceObservation(
            observed_at_utc=str(row["observed_at_utc"]),
            observed_ts=int(row["observed_ts"]),
            source=str(row["source"]),
            temp_c=float(row["temp_c"]),
            humidity_pct=None if row["humidity_pct"] is None else float(row["humidity_pct"]),
            pressure_msl_hpa=None if row["pressure_msl_hpa"] is None else float(row["pressure_msl_hpa"]),
            surface_pressure_hpa=(
                None if row["surface_pressure_hpa"] is None else float(row["surface_pressure_hpa"])
            ),
            wind_speed_kmh=None if row["wind_speed_kmh"] is None else float(row["wind_speed_kmh"]),
            weather_code=None if row["weather_code"] is None else int(row["weather_code"]),
        )

    def get_latest_sensor_reading(self, node_id: int) -> StoredSensorReading | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sensor_readings WHERE node_id = ? ORDER BY received_ts DESC, id DESC LIMIT 1",
                (node_id,),
            ).fetchone()
            return None if row is None else self._row_to_sensor(row)

    def get_pressure_delta_3h(
        self,
        node_id: int,
        *,
        tolerance_seconds: int = 1800,
    ) -> float | None:
        """Return (latest SLP - SLP ~3 hours earlier) in hPa, or None if history is missing."""
        latest = self.get_latest_sensor_reading(node_id)
        if latest is None or latest.slp_hpa is None:
            return None

        target_ts = latest.received_ts - 10800
        with self._connect() as conn:
            past = conn.execute(
                """
                SELECT slp_hpa FROM sensor_readings
                WHERE node_id = ? AND slp_hpa IS NOT NULL AND received_ts BETWEEN ? AND ?
                ORDER BY ABS(received_ts - ?) ASC
                LIMIT 1
                """,
                (node_id, target_ts - tolerance_seconds, target_ts + tolerance_seconds, target_ts),
            ).fetchone()
        if past is None:
            return None
        return round(latest.slp_hpa - float(past["slp_hpa"]), 2)

    def get_recent_sensor_readings(
        self,
        node_id: int,
        *,
        hours: float = 24.0,
        now_ts: int | None = None,
    ) -> list[StoredSensorReading]:
        ref_ts = int(datetime.now(timezone.utc).timestamp()) if now_ts is None else now_ts
        min_ts = ref_ts - int(hours * 3600)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM sensor_readings
                WHERE node_id = ? AND received_ts >= ?
                ORDER BY received_ts ASC, id ASC
                """,
                (node_id, min_ts),
            ).fetchall()
        return [self._row_to_sensor(r) for r in rows]

    def get_recent_reference_readings(
        self,
        *,
        hours: float = 24.0,
        now_ts: int | None = None,
    ) -> list[ReferenceObservation]:
        ref_ts = int(datetime.now(timezone.utc).timestamp()) if now_ts is None else now_ts
        min_ts = ref_ts - int(hours * 3600)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM reference_readings
                WHERE observed_ts >= ?
                ORDER BY observed_ts ASC, id ASC
                """,
                (min_ts,),
            ).fetchall()
        return [self._row_to_reference(r) for r in rows]

    def export_sensor_csv(self, output_path: Path | str, *, node_id: int | None = None) -> int:
        """Export sensor readings to a UTF-8 CSV file and return the exported row count."""
        out = Path(output_path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        query = "SELECT * FROM sensor_readings"
        params: tuple[int, ...] = ()
        if node_id is not None:
            query += " WHERE node_id = ?"
            params = (node_id,)
        query += " ORDER BY received_ts ASC, id ASC"

        columns = [
            "received_at_utc", "node_id", "seq", "temp_c", "humidity_pct",
            "pressure_pa", "slp_hpa", "dew_point_c", "abs_humidity_gm3",
            "vbat_mv", "flags", "rssi_dbm", "snr_db",
        ]
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([row[col] for col in columns])
        return len(rows)
