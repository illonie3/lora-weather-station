"""Compact 17-byte binary LoRa telemetry protocol shared with the Feather 32u4 firmware.

Wire layout (little-endian, packed, 17 bytes total):
    Offset  Size  Type    Field
    0       1     uint8   protocol version (1)
    1       1     uint8   node_id (0..255)
    2       2     uint16  seq (monotonic packet counter, wraps at 65535)
    4       2     int16   temp_c_x100 (centi-degrees Celsius, e.g. 2145 -> 21.45 C)
    6       2     uint16  humidity_x100 (centi-percent RH, 0xFFFF if unavailable)
    8       4     uint32  pressure_pa (station pressure in Pascals, e.g. 101325)
    12      2     uint16  vbat_mv (battery voltage in millivolts, e.g. 4120)
    14      1     uint8   flags bitmask
    15      2     uint16  crc16 (CRC-16/CCITT-FALSE over bytes 0..14)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import struct

PROTOCOL_VERSION = 1
PAYLOAD_FORMAT = "<BBHhHIHB"
FRAME_FORMAT = "<BBHhHIHBH"
FRAME_SIZE = struct.calcsize(FRAME_FORMAT)  # 17 bytes

HUMIDITY_MISSING_RAW = 0xFFFF

FLAG_LOW_BATTERY = 1 << 0
FLAG_SENSOR_ERROR = 1 << 1
FLAG_HUMIDITY_MISSING = 1 << 2


@dataclass(frozen=True)
class WeatherReading:
    """Decoded telemetry packet emitted by the outdoor Feather 32u4 LoRa probe."""

    node_id: int
    seq: int
    temp_c: float
    humidity_pct: float | None
    pressure_pa: int
    vbat_mv: int
    flags: int = 0
    version: int = PROTOCOL_VERSION

    @property
    def pressure_hpa(self) -> float:
        return self.pressure_pa / 100.0

    @property
    def vbat_v(self) -> float:
        return self.vbat_mv / 1000.0

    @property
    def is_low_battery(self) -> bool:
        return bool(self.flags & FLAG_LOW_BATTERY)

    @property
    def has_sensor_error(self) -> bool:
        return bool(self.flags & FLAG_SENSOR_ERROR)


@dataclass(frozen=True)
class PacketLossStats:
    """Link reliability summary computed from monotonic 16-bit sequence numbers."""

    received: int
    expected: int
    lost: int
    duplicates: int

    @property
    def loss_rate(self) -> float:
        return 0.0 if self.expected == 0 else self.lost / self.expected


def crc16_ccitt(data: bytes) -> int:
    """Compute CRC-16/CCITT-FALSE (poly=0x1021, init=0xFFFF, no final XOR)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(reading: WeatherReading) -> bytes:
    """Serialize a WeatherReading into a 17-byte CRC-protected binary LoRa frame."""
    if reading.version != PROTOCOL_VERSION:
        raise ValueError(f"Unsupported protocol version: {reading.version}")
    if not (0 <= reading.node_id <= 255):
        raise ValueError(f"node_id out of range (0..255): {reading.node_id}")
    if not (0 <= reading.seq <= 65535):
        raise ValueError(f"seq out of range (0..65535): {reading.seq}")

    temp_raw = int(round(reading.temp_c * 100.0))
    if not (-32768 <= temp_raw <= 32767):
        raise ValueError(f"temp_c out of int16 centi-degree range: {reading.temp_c}")

    flags = reading.flags & 0xFF
    if reading.humidity_pct is None:
        hum_raw = HUMIDITY_MISSING_RAW
        flags |= FLAG_HUMIDITY_MISSING
    else:
        if not (0.0 <= reading.humidity_pct <= 100.0):
            raise ValueError(f"humidity_pct out of range (0..100): {reading.humidity_pct}")
        hum_raw = int(round(reading.humidity_pct * 100.0))

    if not (0 <= reading.pressure_pa <= 0xFFFFFFFF):
        raise ValueError(f"pressure_pa out of uint32 range: {reading.pressure_pa}")
    if not (0 <= reading.vbat_mv <= 65535):
        raise ValueError(f"vbat_mv out of uint16 range: {reading.vbat_mv}")

    body = struct.pack(
        PAYLOAD_FORMAT,
        reading.version,
        reading.node_id,
        reading.seq,
        temp_raw,
        hum_raw,
        reading.pressure_pa,
        reading.vbat_mv,
        flags,
    )
    crc = crc16_ccitt(body)
    return body + struct.pack("<H", crc)


def decode_frame(raw: bytes) -> WeatherReading:
    """Validate length, version and CRC-16 of a 17-byte binary LoRa frame."""
    if len(raw) != FRAME_SIZE:
        raise ValueError(f"Invalid frame length: expected {FRAME_SIZE} bytes, got {len(raw)}")

    body, expected_crc = raw[:-2], struct.unpack("<H", raw[-2:])[0]
    actual_crc = crc16_ccitt(body)
    if actual_crc != expected_crc:
        raise ValueError(f"CRC-16 mismatch: expected 0x{expected_crc:04X}, got 0x{actual_crc:04X}")

    version, node_id, seq, temp_raw, hum_raw, pressure_pa, vbat_mv, flags = struct.unpack(
        PAYLOAD_FORMAT, body
    )
    if version != PROTOCOL_VERSION:
        raise ValueError(f"Unsupported protocol version: {version}")

    if hum_raw == HUMIDITY_MISSING_RAW or (flags & FLAG_HUMIDITY_MISSING):
        humidity_pct: float | None = None
    else:
        if hum_raw > 10000:
            raise ValueError(f"Invalid humidity raw value: {hum_raw}")
        humidity_pct = hum_raw / 100.0

    return WeatherReading(
        node_id=node_id,
        seq=seq,
        temp_c=temp_raw / 100.0,
        humidity_pct=humidity_pct,
        pressure_pa=pressure_pa,
        vbat_mv=vbat_mv,
        flags=flags,
        version=version,
    )


def compute_packet_loss(seq_numbers: Sequence[int]) -> PacketLossStats:
    """Estimate lost packets from 16-bit sequence numbers (handles wrap-around and reboots)."""
    if not seq_numbers:
        return PacketLossStats(received=0, expected=0, lost=0, duplicates=0)

    received = 1
    lost = 0
    duplicates = 0
    prev = seq_numbers[0] & 0xFFFF

    for raw_seq in seq_numbers[1:]:
        curr = raw_seq & 0xFFFF
        delta = (curr - prev) & 0xFFFF
        if delta == 0:
            duplicates += 1
            continue
        if curr == 0 and delta > 256:
            # Probe rebooted and restarted its sequence counter at 0.
            received += 1
            prev = curr
            continue
        if delta > 32768:
            if curr < 64:
                # Probe rebooted and initial seq 0..(curr-1) frames were missed.
                received += 1
                lost += curr
                prev = curr
                continue
            # Out-of-order stale frame; ignore for forward gap estimation.
            duplicates += 1
            continue
        received += 1
        lost += delta - 1
        prev = curr

    return PacketLossStats(
        received=received,
        expected=received + lost,
        lost=lost,
        duplicates=duplicates,
    )
