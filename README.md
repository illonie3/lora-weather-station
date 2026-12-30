# lora-weather-station

Battery-powered outdoor weather probe (Adafruit Feather 32u4 RFM95, 868 MHz LoRa, BME280) paired with a Raspberry Pi Zero 2 WH receiver, SQLite WAL storage, Open-Meteo (Meteo-France model) reference collector, and barometric Zambretti forecaster.

## Overview

This repository implements an environmental telemetry and metrology pipeline built for constrained hardware (2 KB SRAM on ATmega32u4, 512 MB RAM on Raspberry Pi Zero 2 WH):

- Packs temperature, relative humidity, station pressure, LiPo battery voltage, status flags, and a CRC-16/CCITT-FALSE checksum into a fixed 17-byte little-endian binary LoRa frame shared between the C++ firmware and Python decoder.
- Stores decoded telemetry together with RF link metrics (RSSI, SNR, and 16-bit sequence packet-loss counts) in a local SQLite database configured in WAL mode.
- Fetches hourly reference data from Open-Meteo (Meteo-France endpoint, no API key required) and computes paired temperature, humidity, and sea-level pressure errors (mean bias, MAE, RMSE) to quantify radiation-shield and urban heat-island effects.
- Computes Magnus-Tetens dew point, absolute humidity (g/m^3), sea-level pressure reduction (QNH/SLP), and seasonal Zambretti short-term (3-12 h) forecasts using Python standard library only.
- Plans a Phase 2 indoor air-quality extension with a Sensirion SCD40/SCD41 NDIR CO2 sensor to compare indoor and outdoor absolute humidity and track CO2 buildup.

Related repository: the Raspberry Pi receiver runs as an isolated service alongside the companion node repository `pi-guardian`.

## Architecture

```mermaid
flowchart LR
    PROBE["Outdoor Probe<br/>Feather 32u4 RFM95 + BME280<br/>3.7 V LiPo, 8.6 cm antenna"]
    RX["Raspberry Pi Zero 2 WH<br/>RFM95W SPI Receiver (RX-only)"]
    API["Open-Meteo API<br/>Meteo-France Model (hourly)"]
    DB["SQLite WAL Store<br/>data/weather.db"]
    MET["Physics and Metrology CLI<br/>QNH, Dew Point, Zambretti, Bias"]

    PROBE -- "LoRa 868.1 MHz (SF7/BW125/CR4-5)<br/>17-byte binary frame + CRC-16" --> RX
    RX -- "Decode + RSSI / SNR" --> DB
    API -- "HTTPS GET (stdlib urllib)" --> DB
    DB -- "3h delta P + paired deltas" --> MET
```

## Features and Roadmap

### Phase 0: Core Software and Firmware Skeleton (completed on local workstation)
- [x] Zero-dependency `.env` configuration loader (`src/lora_weather/config.py`) and anonymized `.env.example` template
- [x] 17-byte packed binary LoRa protocol with CRC-16/CCITT-FALSE check and uint16 wrap-around packet-loss tracking (`src/lora_weather/protocol.py`)
- [x] Meteorological physics module: Magnus dew point, absolute humidity, QNH sea-level reduction, and seasonal Zambretti forecaster (`src/lora_weather/physics.py`)
- [x] SQLite WAL storage layer with derived physical fields, 3-hour pressure delta queries, and CSV export (`src/lora_weather/storage.py`)
- [x] Open-Meteo (Meteo-France) hourly reference collector with network error handling (`src/lora_weather/reference_api.py`)
- [x] Metrology CLI computing paired bias, MAE, RMSE, RF link summary, and Zambretti forecast (`src/lora_weather/metrology.py`)
- [x] Feather 32u4 C++ firmware with `static_assert` 17-byte wire check, BME280 forced mode, A9 LiPo monitoring, deep sleep, and default `ANTENNA_ATTACHED 0` RF lock (`firmware/feather_32u4_bme280/`)
- [x] Receive-only Raspberry Pi SPI backend (`RFM95RadioBackend`), local simulator (`--mode simulate`), resource-capped `systemd` units, and Pi setup script (`src/lora_weather/receiver.py`, `systemd/`, `scripts/install_pi.sh`)
- [x] Automated `unittest` suite covering protocol, physics, storage, API parsing, metrology, firmware contract, receiver loop, and Linux `LF` rules (`tests/`, 21 tests)

### Phase 1: Hardware Assembly, RF Link and Metrology (pending hardware delivery)
- [ ] Verify LiPo JST-PH connector polarity with a multimeter before first plug-in, solder headers and 8.6 cm quarter-wave antennas
- [ ] Compile and flash `firmware/feather_32u4_bme280/feather_32u4_bme280.ino` via Arduino IDE and verify BME280 humidity readings on 3.3 V
- [ ] Enable SPI on Raspberry Pi Zero 2 WH, install `requirements-pi.txt`, and run `scripts/install_pi.sh`
- [ ] Measure deep-sleep and TX currents with a multimeter and compute battery lifetime from measured values
- [ ] Run a 72-hour comparison against Open-Meteo (Meteo-France) with and without a ventilated white radiation shield

### Phase 2: Indoor Air Quality (planned)
- [ ] Integrate a Sensirion SCD40 or SCD41 NDIR CO2 sensor (ppm trends and indoor vs outdoor absolute humidity)
- [ ] Add optional ventilation alert forwarding

## Prerequisites

### Hardware Target (Phase 1)

| Component | Specification | Role |
| :--- | :--- | :--- |
| Outdoor MCU + radio | Adafruit Feather 32u4 RFM95 (868 MHz, 3.3 V / 8 MHz) | Sensor polling, deep sleep, LoRa TX |
| Weather sensor | BME280 (3.3 V, I2C) | Temperature, relative humidity, pressure |
| Battery | 3.7 V 2000 mAh LiPo (JST-PH) | Autonomous outdoor power |
| Receiver radio | RFM95W (SX1276) 868 MHz SPI breakout (3.3 V) | Receive-only LoRa demodulation on Pi |
| Linux gateway | Raspberry Pi Zero 2 WH (512 MB RAM) | SQLite storage, Open-Meteo API, metrology |
| Antennas | 2x 8.6 cm solid copper wire (lambda/4 at 868 MHz) | EU 868 MHz ISM impedance match |

### Hardware Safety Constraints
- Use strict 3.3 V logic and supply on both the BME280 and RFM95W breakout. Never connect 5 V signals.
- Check the LiPo JST-PH connector polarity with a multimeter before plugging it into the Feather 32u4.
- Solder the 8.6 cm antenna onto the ANT pad before setting `ANTENNA_ATTACHED` to `1`. Never transmit without an antenna.
- Stay within the EU 868 MHz ISM band limits (+14 dBm max ERP, duty cycle <= 1%).
- Charge the LiPo cell only between 0 C and +45 C (bring the outdoor probe indoors before USB charging in freezing weather).

### Software
- Python 3.10 or newer (tested on Python 3.13.5 on Windows 11); core package has zero third-party `pip` dependencies
- Optional Raspberry Pi SPI dependencies in `requirements-pi.txt`: `adafruit-blinka`, `adafruit-circuitpython-rfm9x`
- Arduino IDE libraries for the Feather 32u4 firmware: `RadioHead` (`RH_RF95`), `Adafruit BME280 Library` (+ `Adafruit Unified Sensor`), `Low-Power` (Rocket Scream)

## Binary Frame Format (17 Bytes, Little-Endian)

| Offset | Size (B) | Type | Field | Notes |
| :---: | :---: | :--- | :--- | :--- |
| 0 | 1 | `uint8` | `version` | Protocol version (`1`) |
| 1 | 1 | `uint8` | `node_id` | Station identifier (`0..255`) |
| 2 | 2 | `uint16` | `seq` | Monotonic packet counter (wraps at 65535) |
| 4 | 2 | `int16` | `temp_c_x100` | Centi-degrees Celsius (e.g. `-1845` = `-18.45 C`) |
| 6 | 2 | `uint16` | `humidity_x100` | Centi-percent RH (`0xFFFF` if missing) |
| 8 | 4 | `uint32` | `pressure_pa` | Station pressure in Pascals (e.g. `101325`) |
| 12 | 2 | `uint16` | `vbat_mv` | Battery voltage in millivolts (e.g. `4080`) |
| 14 | 1 | `uint8` | `flags` | Bit 0: low battery, Bit 1: sensor error, Bit 2: humidity missing |
| 15 | 2 | `uint16` | `crc16` | CRC-16/CCITT-FALSE (`poly=0x1021`, `init=0xFFFF`) over bytes `0..14` |

## Configuration

Copy `.env.example` to `.env`, set your coordinates and altitude, and lock permissions. Never commit `.env` or `firmware/feather_32u4_bme280/config.h`.

```bash
cp .env.example .env
chmod 600 .env
```

For the Arduino firmware, copy `firmware/feather_32u4_bme280/config.example.h` to `config.h`. Keep `ANTENNA_ATTACHED 0` during initial USB sensor tests and change it to `1` only after soldering the 8.6 cm antenna.

## Installation and Usage

### Run the unit test suite

```bash
python -m unittest discover -s tests -v
```

### Run an end-to-end simulation without RF hardware

Linux / macOS:

```bash
PYTHONPATH=src python3 -m lora_weather.receiver --mode simulate --db data/demo.db --count 4
PYTHONPATH=src python3 -m lora_weather.reference_api --lat 48.8566 --lon 2.3522 --db data/demo.db
PYTHONPATH=src python3 -m lora_weather.metrology --db data/demo.db --hours 24
```

Windows PowerShell:

```powershell
$env:PYTHONPATH="src"
python -m lora_weather.receiver --mode simulate --db data\demo.db --count 4
python -m lora_weather.reference_api --lat 48.8566 --lon 2.3522 --db data\demo.db
python -m lora_weather.metrology --db data\demo.db --hours 24
```

### Deploy on Raspberry Pi Zero 2 WH

```bash
chmod +x scripts/install_pi.sh
./scripts/install_pi.sh
# Edit .env with your station coordinates and altitude before starting services
sudo raspi-config nonint do_spi 0
.venv/bin/pip install -r requirements-pi.txt
sudo systemctl enable --now lora-weather-receiver.service
```

`scripts/install_pi.sh` creates `.env` (mode `600`) if missing, prepares `.venv`, fixes ownership when invoked under `sudo`, installs the three `systemd` units (`MemoryMax=96M` for the receiver daemon, `MemoryMax=64M` for the hourly Open-Meteo collector service), and enables `lora-weather-reference.timer`.

## Verification and Test Bench

Software checks measured on 2026-12-30 on Windows 11 (Python 3.13.5):

| Check | Scope | Result |
| :--- | :--- | :--- |
| Unit test suite | `tests/` (5 test modules) | 21/21 passed in 0.754 s |
| Live Open-Meteo (Meteo-France) | `48.8566, 2.3522` UTC current conditions | HTTP 200 parsed and stored (`10.70 C`, `86.0% RH`, `1006.50 hPa`, `21.4 km/h` wind) |
| Simulated end-to-end pipeline | 4x 17-byte frames over 3 h + live API + metrology CLI | Valid CRC-16 decode, `QNH=1016.56 hPa`, `Td=6.88 C`, `AH=7.56 g/m3`, Zambretti `[H]` (`-2.73 hPa/3h`) |

Hardware benchmarks (to be populated in Phase 1 after hardware delivery):

| Metric | Target | Measured | Method |
| :--- | :---: | :---: | :--- |
| Deep-sleep current | < 500 uA | Pending hardware | Series multimeter (uA/mA range) |
| LoRa TX peak current | ~80-120 mA | Pending hardware | 868.1 MHz +14 dBm TX pulse |
| Battery autonomy (2000 mAh LiPo) | > 3 months | Pending hardware | Calculated from measured duty cycle |
| Radio link (RSSI / SNR) | > -110 dBm | Pending hardware | Outdoor window to indoor Pi through wall/glass |
| Thermal bias (unshielded vs shielded) | < +/-1.0 C | Pending hardware | 72 h paired RMSE vs Meteo-France reference |

## Repository Structure

```text
lora-weather-station/
├── .env.example
├── .gitattributes
├── .gitignore
├── CHANGELOG.md
├── LICENSE
├── README.md
├── pyproject.toml
├── requirements-pi.txt
├── firmware/
│   └── feather_32u4_bme280/
│       ├── config.example.h
│       └── feather_32u4_bme280.ino
├── scripts/
│   └── install_pi.sh
├── src/
│   └── lora_weather/
│       ├── __init__.py
│       ├── config.py
│       ├── metrology.py
│       ├── physics.py
│       ├── protocol.py
│       ├── receiver.py
│       ├── reference_api.py
│       └── storage.py
├── systemd/
│   ├── lora-weather-receiver.service
│   ├── lora-weather-reference.service
│   └── lora-weather-reference.timer
└── tests/
    ├── test_firmware_contract.py
    ├── test_physics.py
    ├── test_protocol.py
    ├── test_receiver_and_deployment.py
    └── test_storage_and_metrology.py
```

## Progress Log

- **2026-12-28 (initialization):** Split `lora-weather-station` into a dedicated repository, selected the Feather 32u4 RFM95 + BME280 + Raspberry Pi Zero 2 WH architecture, and ordered Phase 1 hardware.
- **2026-12-30 (v0.1.0):** Completed Phase 0 software and firmware skeleton: 17-byte binary LoRa protocol with CRC-16, meteorological physics and Zambretti forecaster, SQLite WAL storage, live Open-Meteo (Meteo-France) collector, metrology report CLI, Feather 32u4 Arduino firmware, SPI/simulated receiver, `systemd` units, Pi install script, and 18 unit tests.
- **2026-12-30 (post-audit fixes):** Handled `FLAG_SENSOR_ERROR` frames with nullable `slp_hpa`, wired LoRa SF/BW/CR from `.env` to `RFM95RadioBackend`, added probe reboot handling in `compute_packet_loss()`, switched Pi setup to `.venv` (PEP 668), pinned upper bounds in `requirements-pi.txt`, locked `LF` endings on `*.ino`/`*.h`, and expanded the test suite to 21 tests.

## Design Trade-offs and Known Issues

- LoRa frames are integrity-checked with CRC-16 but are not encrypted or authenticated. This keeps payload size at 17 bytes and avoids cryptographic overhead on the ATmega32u4, which is acceptable for public outdoor weather telemetry.
- Transmission is fire-and-forget (no ACK or retransmission) to keep the probe in deep sleep and stay well below the 1% EU 868 MHz duty cycle; missed packets are tracked via gaps in the 16-bit sequence counter.
- `firmware/feather_32u4_bme280/feather_32u4_bme280.ino` has been checked for protocol layout and safety constants by unit tests, but has not yet been compiled with Arduino IDE or flashed onto physical Feather 32u4 hardware.
- `RFM95RadioBackend`, `scripts/install_pi.sh`, and the three `systemd` units have not yet been executed on Raspberry Pi OS Lite hardware.
- SQLite backup rotation is intentionally kept out of this repository because off-host backups are handled by the companion repository `pi-guardian`.
- Making `slp_hpa` nullable only applies to newly created SQLite databases; recreate any local `weather.db` generated before this change.
- Reboot detection in `compute_packet_loss()` uses a sequence-jump heuristic (`curr == 0` with `delta > 256`, or `curr < 64` after a backwards jump) instead of a persistent boot counter on the ATmega32u4.

## License

MIT. See `LICENSE`.
