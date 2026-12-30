"""LoRa 868 MHz receiver daemon (RFM95W SPI on Raspberry Pi + local simulator)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import logging
import math
import os
from pathlib import Path
import signal
import sys
import time
from typing import Protocol

from lora_weather.config import StationConfig
from lora_weather.protocol import WeatherReading, decode_frame, encode_frame
from lora_weather.storage import WeatherStore

LOGGER = logging.getLogger("lora_weather.receiver")


@dataclass(frozen=True)
class RadioPacket:
    """Raw received LoRa payload paired with radio link quality metrics."""

    payload: bytes
    rssi_dbm: float | None = None
    snr_db: float | None = None
    received_at: datetime | None = None


class RadioBackend(Protocol):
    """Minimal receive-only radio backend interface."""

    def receive(self, timeout_seconds: float = 1.0) -> RadioPacket | None:
        ...

    def close(self) -> None:
        ...


class RFM95RadioBackend:
    """Receive-only Raspberry Pi SPI backend for an Adafruit RFM95W (SX1276) breakout.

    Matches RadioHead RH_RF95 default modem configuration on the Feather 32u4:
    868.1 MHz, BW 125 kHz, CR 4/5, SF7, CRC enabled, 4-byte RadioHead header.
    """

    def __init__(
        self,
        *,
        frequency_mhz: float = 868.1,
        spreading_factor: int = 7,
        bandwidth_khz: int = 125,
        coding_rate: int = 5,
        cs_pin_name: str = "CE1",
        reset_pin_name: str = "D25",
    ) -> None:
        try:
            import adafruit_rfm9x  # type: ignore[import-not-found]
            import board  # type: ignore[import-not-found]
            import busio  # type: ignore[import-not-found]
            import digitalio  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "RFM95W hardware mode requires Raspberry Pi SPI libraries "
                "(install with: pip install -r requirements-pi.txt)"
            ) from exc

        if not hasattr(board, cs_pin_name):
            raise ValueError(f"Unknown board CS pin: {cs_pin_name!r}")
        if not hasattr(board, reset_pin_name):
            raise ValueError(f"Unknown board RESET pin: {reset_pin_name!r}")

        self._spi = busio.SPI(board.SCK, MOSI=board.MOSI, MISO=board.MISO)
        self._cs = digitalio.DigitalInOut(getattr(board, cs_pin_name))
        self._reset = digitalio.DigitalInOut(getattr(board, reset_pin_name))

        self._rfm9x = adafruit_rfm9x.RFM9x(
            self._spi,
            self._cs,
            self._reset,
            frequency_mhz,
            baudrate=1000000,
        )
        self._rfm9x.enable_crc = True
        self._rfm9x.signal_bandwidth = bandwidth_khz * 1000
        self._rfm9x.coding_rate = coding_rate
        self._rfm9x.spreading_factor = spreading_factor

    def receive(self, timeout_seconds: float = 1.0) -> RadioPacket | None:
        raw = self._rfm9x.receive(timeout=timeout_seconds, with_header=False)
        if raw is None:
            return None
        rssi = getattr(self._rfm9x, "last_rssi", None)
        snr = getattr(self._rfm9x, "last_snr", None)
        return RadioPacket(
            payload=bytes(raw),
            rssi_dbm=None if rssi is None else float(rssi),
            snr_db=None if snr is None else float(snr),
            received_at=datetime.now(timezone.utc),
        )

    def close(self) -> None:
        for obj in (self._cs, self._reset, self._spi):
            deinit = getattr(obj, "deinit", None)
            if callable(deinit):
                deinit()


class SimulatedRadioBackend:
    """Deterministic packet generator for testing the full pipeline without RF hardware."""

    def __init__(
        self,
        *,
        node_id: int = 1,
        count: int = 4,
        interval_seconds: float = 0.0,
        step_minutes: int = 60,
        start_time: datetime | None = None,
    ) -> None:
        self._node_id = node_id
        self._count = max(0, count)
        self._interval_seconds = max(0.0, interval_seconds)
        self._step_minutes = step_minutes
        base_end = (start_time or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self._start_time = base_end - timedelta(minutes=step_minutes * max(0, self._count - 1))
        self._index = 0

    def receive(self, timeout_seconds: float = 1.0) -> RadioPacket | None:
        del timeout_seconds
        if self._index >= self._count:
            return None
        if self._index > 0 and self._interval_seconds > 0.0:
            time.sleep(self._interval_seconds)

        i = self._index
        self._index += 1

        temp_c = round(10.5 + 1.4 * math.sin(i * 0.7), 2)
        rh_pct = round(74.0 - 2.0 * math.sin(i * 0.7), 2)
        # Mild barometric drop (-0.9 hPa per step) to exercise Zambretti trend calculation
        pressure_pa = 101500 - (i * 90)
        vbat_mv = max(3300, 4120 - (i * 5))
        reading = WeatherReading(
            node_id=self._node_id,
            seq=i + 1,
            temp_c=temp_c,
            humidity_pct=rh_pct,
            pressure_pa=pressure_pa,
            vbat_mv=vbat_mv,
        )
        return RadioPacket(
            payload=encode_frame(reading),
            rssi_dbm=round(-81.0 - (i * 0.5), 1),
            snr_db=round(9.5 - (i * 0.2), 1),
            received_at=self._start_time + timedelta(minutes=i * self._step_minutes),
        )

    def close(self) -> None:
        return None


def process_packet(
    packet: RadioPacket,
    store: WeatherStore,
    cfg: StationConfig,
    *,
    allowed_node_id: int | None = None,
) -> WeatherReading | None:
    """Decode, validate and store a single LoRa packet; return None if rejected."""
    try:
        reading = decode_frame(packet.payload)
    except ValueError as exc:
        LOGGER.warning("Dropped invalid LoRa packet (%d bytes): %s", len(packet.payload), exc)
        return None

    if allowed_node_id is not None and reading.node_id != allowed_node_id:
        LOGGER.debug(
            "Ignored packet from node_id=%d (expected node_id=%d)",
            reading.node_id,
            allowed_node_id,
        )
        return None

    row_id = store.insert_sensor_reading(
        reading,
        altitude_m=cfg.altitude_m,
        rssi_dbm=packet.rssi_dbm,
        snr_db=packet.snr_db,
        received_at=packet.received_at,
    )

    rh_str = "N/A" if reading.humidity_pct is None else f"{reading.humidity_pct:.1f}%"
    rssi_str = "N/A" if packet.rssi_dbm is None else f"{packet.rssi_dbm:.1f} dBm"
    snr_str = "N/A" if packet.snr_db is None else f"{packet.snr_db:.1f} dB"
    LOGGER.info(
        "Stored row=%d node=%d seq=%d: T=%.2f C | RH=%s | P=%.2f hPa | Vbat=%.3f V | RSSI=%s | SNR=%s",
        row_id,
        reading.node_id,
        reading.seq,
        reading.temp_c,
        rh_str,
        reading.pressure_hpa,
        reading.vbat_v,
        rssi_str,
        snr_str,
    )
    if reading.is_low_battery:
        LOGGER.warning("Node %d reported LOW BATTERY (%.3f V)", reading.node_id, reading.vbat_v)
    if reading.has_sensor_error:
        LOGGER.warning("Node %d reported BME280 SENSOR ERROR (flags=0x%02X)", reading.node_id, reading.flags)

    return reading


def run_receiver_loop(
    backend: RadioBackend,
    store: WeatherStore,
    cfg: StationConfig,
    *,
    allowed_node_id: int | None = None,
    poll_timeout_seconds: float = 1.0,
    max_packets: int | None = None,
    stop_on_empty: bool = False,
) -> int:
    """Continuously receive and persist LoRa packets until interrupted or limit reached."""
    stop_requested = False

    def _handle_signal(signum: int, _frame: object) -> None:
        nonlocal stop_requested
        LOGGER.info("Received signal %d; stopping receiver loop.", signum)
        stop_requested = True

    prev_int = signal.getsignal(signal.SIGINT)
    prev_term = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None
    try:
        signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handle_signal)
    except ValueError:
        # Running outside main thread (e.g. unit test harness).
        prev_int = None
        prev_term = None

    stored_count = 0
    try:
        while not stop_requested:
            packet = backend.receive(timeout_seconds=poll_timeout_seconds)
            if packet is None:
                if stop_on_empty:
                    break
                continue
            if process_packet(packet, store, cfg, allowed_node_id=allowed_node_id) is not None:
                stored_count += 1
                if max_packets is not None and stored_count >= max_packets:
                    break
    finally:
        backend.close()
        if prev_int is not None:
            signal.signal(signal.SIGINT, prev_int)
        if prev_term is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_term)

    return stored_count


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Receive 868 MHz LoRa telemetry frames and store them in SQLite."
    )
    parser.add_argument(
        "--mode",
        choices=("rfm9x", "simulate"),
        default="rfm9x",
        help="Radio backend: 'rfm9x' (Raspberry Pi SPI) or 'simulate' (local test).",
    )
    parser.add_argument("--db", help="SQLite database path (overrides WEATHER_DB_PATH).")
    parser.add_argument("--freq", type=float, help="LoRa frequency in MHz (overrides LORA_FREQUENCY_MHZ).")
    parser.add_argument("--node-id", type=int, help="Filter to a single node ID (0 accepts all nodes).")
    parser.add_argument("--cs-pin", help="Raspberry Pi SPI CS pin name (default: LORA_CS_PIN or CE1).")
    parser.add_argument("--reset-pin", help="Raspberry Pi RESET GPIO pin name (default: LORA_RESET_PIN or D25).")
    parser.add_argument("--count", type=int, default=4, help="Number of frames in simulate mode (default: 4).")
    parser.add_argument(
        "--interval",
        type=float,
        default=0.0,
        help="Delay in seconds between simulated packets (default: 0).",
    )
    parser.add_argument("--env-file", default=".env", help="Path to .env file (default: .env).")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _build_parser().parse_args(argv)
    base_cfg = StationConfig.from_env(args.env_file)

    freq = base_cfg.lora_frequency_mhz if args.freq is None else args.freq
    if not (863.0 <= freq <= 870.0):
        LOGGER.error("Frequency %.2f MHz is outside EU 868 MHz ISM band (863-870 MHz).", freq)
        return 2

    db_path = base_cfg.db_path if not args.db else Path(args.db).expanduser()
    node_filter: int | None
    if args.node_id is None:
        node_filter = base_cfg.lora_node_id
    elif args.node_id == 0:
        node_filter = None
    else:
        node_filter = args.node_id

    cfg = replace(
        base_cfg,
        db_path=db_path,
        lora_frequency_mhz=freq,
        lora_node_id=base_cfg.lora_node_id if node_filter is None else node_filter,
    )

    store = WeatherStore(cfg.db_path)
    store.initialize()

    if args.mode == "simulate":
        backend: RadioBackend = SimulatedRadioBackend(
            node_id=cfg.lora_node_id,
            count=args.count,
            interval_seconds=args.interval,
        )
        stored = run_receiver_loop(
            backend,
            store,
            cfg,
            allowed_node_id=node_filter,
            stop_on_empty=True,
        )
        LOGGER.info("Simulation complete: %d valid frame(s) persisted in %s", stored, store.db_path)
        return 0

    cs_pin = args.cs_pin or os.environ.get("LORA_CS_PIN", "CE1")
    reset_pin = args.reset_pin or os.environ.get("LORA_RESET_PIN", "D25")
    try:
        backend = RFM95RadioBackend(
            frequency_mhz=cfg.lora_frequency_mhz,
            spreading_factor=cfg.lora_spreading_factor,
            bandwidth_khz=cfg.lora_bandwidth_khz,
            coding_rate=cfg.lora_coding_rate,
            cs_pin_name=cs_pin,
            reset_pin_name=reset_pin,
        )
    except Exception as exc:
        LOGGER.error("Failed to initialize RFM95W SPI radio: %s", exc)
        return 1

    LOGGER.info(
        "Listening on %.2f MHz (SF%d/BW%d/CR4-%d, CS=%s, RST=%s, node_filter=%s)",
        cfg.lora_frequency_mhz,
        cfg.lora_spreading_factor,
        cfg.lora_bandwidth_khz,
        cfg.lora_coding_rate,
        cs_pin,
        reset_pin,
        "all" if node_filter is None else node_filter,
    )
    run_receiver_loop(backend, store, cfg, allowed_node_id=node_filter)
    return 0


if __name__ == "__main__":
    sys.exit(main())
