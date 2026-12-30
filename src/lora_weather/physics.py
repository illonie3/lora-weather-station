"""Meteorological physics formulas and Zambretti short-term barometric forecaster."""

from __future__ import annotations

from dataclasses import dataclass
import math

# Alduchov & Eskridge (1996) Magnus coefficients (valid -40 C to +50 C)
_MAGNUS_A = 17.625
_MAGNUS_B = 243.04

# Classic Negretti & Zambra (1915) forecast codes A..Z
ZAMBRETTI_DESCRIPTIONS: dict[str, str] = {
    "A": "Settled fine",
    "B": "Fine weather",
    "C": "Becoming fine",
    "D": "Fine, becoming less settled",
    "E": "Fine, possible showers",
    "F": "Fairly fine, improving",
    "G": "Fairly fine, possible showers early",
    "H": "Fairly fine, showery later",
    "I": "Showery early, improving",
    "J": "Changeable, mending",
    "K": "Fairly fine, showers likely",
    "L": "Rather unsettled, clearing later",
    "M": "Unsettled, probably improving",
    "N": "Showery, bright intervals",
    "O": "Showery, becoming more unsettled",
    "P": "Changeable, some rain",
    "Q": "Unsettled, short fine intervals",
    "R": "Unsettled, rain later",
    "S": "Unsettled, rain at times",
    "T": "Very unsettled, finer at times",
    "U": "Rain at times, worse later",
    "V": "Rain at times, becoming very unsettled",
    "W": "Rain at frequent intervals",
    "X": "Very unsettled, rain",
    "Y": "Stormy, may improve",
    "Z": "Stormy, much rain",
}

_FALLING_LETTERS = ("A", "B", "D", "H", "O", "R", "U", "V", "X")  # Z = 1..9
_STEADY_LETTERS = ("A", "B", "E", "K", "N", "P", "S", "W", "X", "Z")  # Z = 10..19
_RISING_LETTERS = ("A", "B", "C", "F", "G", "I", "J", "L", "M", "Q", "T", "Y", "Z")  # Z = 20..32


@dataclass(frozen=True)
class ZambrettiForecast:
    """Short-term (3-12 h) barometric forecast output."""

    code: str
    description: str
    trend: str  # "falling", "steady", or "rising"
    z_number: int
    slp_hpa: float
    delta_hpa_3h: float


def dew_point_c(temp_c: float, rh_pct: float) -> float:
    """Compute dew point temperature in degrees Celsius via Magnus-Tetens."""
    if not (0.0 < rh_pct <= 100.0):
        raise ValueError(f"Relative humidity must be in (0, 100], got {rh_pct}")
    gamma = math.log(rh_pct / 100.0) + (_MAGNUS_A * temp_c) / (_MAGNUS_B + temp_c)
    return (_MAGNUS_B * gamma) / (_MAGNUS_A - gamma)


def saturation_vapor_pressure_hpa(temp_c: float) -> float:
    """Compute saturation vapor pressure over liquid water in hPa (Bolton 1980)."""
    return 6.112 * math.exp((17.67 * temp_c) / (temp_c + 243.5))


def absolute_humidity_gm3(temp_c: float, rh_pct: float) -> float:
    """Compute absolute humidity in g/m^3 (useful for indoor vs outdoor ventilation)."""
    if not (0.0 <= rh_pct <= 100.0):
        raise ValueError(f"Relative humidity must be in [0, 100], got {rh_pct}")
    es_hpa = saturation_vapor_pressure_hpa(temp_c)
    # 216.68 = (100 Pa/hPa * 1000 g/kg) / (461.5 J/(kg.K) specific gas constant for water vapor)
    return 2.1668 * es_hpa * rh_pct / (temp_c + 273.15)


def sea_level_pressure_hpa(
    station_pressure_hpa: float,
    altitude_m: float,
    temp_c: float,
) -> float:
    """Reduce local station pressure (hPa) to sea-level pressure (QNH/SLP, hPa)."""
    if station_pressure_hpa <= 0.0:
        raise ValueError(f"Station pressure must be positive, got {station_pressure_hpa}")
    temp_k_base = temp_c + 0.0065 * altitude_m + 273.15
    if temp_k_base <= 0.0:
        raise ValueError("Invalid temperature/altitude combination for barometric reduction")
    factor = 1.0 - (0.0065 * altitude_m) / temp_k_base
    return station_pressure_hpa * (factor ** -5.257)


def classify_pressure_trend(delta_hpa_3h: float, threshold_hpa: float = 1.6) -> str:
    """Classify 3-hour pressure change into 'falling', 'steady', or 'rising'."""
    if delta_hpa_3h <= -abs(threshold_hpa):
        return "falling"
    if delta_hpa_3h >= abs(threshold_hpa):
        return "rising"
    return "steady"


def _is_summer(month: int, hemisphere: str) -> bool:
    north_summer = 4 <= month <= 9
    return north_summer if hemisphere == "N" else not north_summer


def zambretti_forecast(
    slp_hpa: float,
    delta_hpa_3h: float,
    *,
    month: int | None = None,
    hemisphere: str = "N",
    trend_threshold_hpa: float = 1.6,
) -> ZambrettiForecast:
    """Compute a deterministic Zambretti forecast from SLP (hPa) and 3h pressure trend."""
    hemi = hemisphere.strip().upper()
    if hemi not in {"N", "S"}:
        raise ValueError(f"hemisphere must be 'N' or 'S', got {hemisphere!r}")
    if month is not None and not (1 <= month <= 12):
        raise ValueError(f"month must be in 1..12, got {month}")

    trend = classify_pressure_trend(delta_hpa_3h, threshold_hpa=trend_threshold_hpa)

    if trend == "falling":
        raw_z = round(127.0 - 0.12 * slp_hpa)
        if month is not None and not _is_summer(month, hemi):
            raw_z -= 1
        z_num = max(1, min(9, raw_z))
        code = _FALLING_LETTERS[z_num - 1]
    elif trend == "rising":
        raw_z = round(185.0 - 0.16 * slp_hpa)
        if month is not None and _is_summer(month, hemi):
            raw_z += 1
        z_num = max(20, min(32, raw_z))
        code = _RISING_LETTERS[z_num - 20]
    else:
        raw_z = round(144.0 - 0.13 * slp_hpa)
        z_num = max(10, min(19, raw_z))
        code = _STEADY_LETTERS[z_num - 10]

    return ZambrettiForecast(
        code=code,
        description=ZAMBRETTI_DESCRIPTIONS[code],
        trend=trend,
        z_number=z_num,
        slp_hpa=round(slp_hpa, 2),
        delta_hpa_3h=round(delta_hpa_3h, 2),
    )
