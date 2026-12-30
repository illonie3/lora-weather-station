# Changelog

All notable changes to this project are documented in this file.

The format follows Keep a Changelog and Semantic Versioning.

## [Unreleased]

### Fixed
- Prevented receiver crashes on `FLAG_SENSOR_ERROR` frames (`pressure_pa == 0`) by making `slp_hpa` nullable in `src/lora_weather/storage.py`, skipping derived calculations on error frames, filtering `slp_hpa IS NOT NULL` in `get_pressure_delta_3h()`, and printing `QNH=N/A` in `src/lora_weather/metrology.py`.
- Reset `bme_ready = false` in `firmware/feather_32u4_bme280/feather_32u4_bme280.ino` after invalid BME280 reads so the next wake cycle retries I2C initialization.
- Wired `LORA_SPREADING_FACTOR`, `LORA_BANDWIDTH_KHZ`, and `LORA_CODING_RATE` from `.env` through `StationConfig` into `RFM95RadioBackend` instead of hardcoding modem defaults.
- Handled probe counter resets (`seq` restarting near `0`) in `compute_packet_loss()` (`src/lora_weather/protocol.py`) and updated `tests/test_protocol.py`.
- Isolated `test_simulate_mode_generates_3h_history_and_zambretti_forecast` from local `.env` files by passing `--node-id 1` and a missing `--env-file` path.

### Changed
- Switched Raspberry Pi installation (`scripts/install_pi.sh`, `systemd/lora-weather-receiver.service`, and `README.md`) to a local `.venv` virtual environment for PEP 668 compatibility on Raspberry Pi OS Bookworm and newer.
- Added major-version upper bounds in `requirements-pi.txt` (`adafruit-blinka>=8.40.0,<9.0.0`, `adafruit-circuitpython-rfm9x>=2.2.0,<3.0.0`).
- Replaced `base_cfg.db_path.__class__(args.db)` with `Path(args.db)` and `dataclasses.replace()` in `src/lora_weather/receiver.py` and `src/lora_weather/metrology.py`.
- Removed the duplicate `.env` entry and added `*.pem` in `.gitignore`.
- Locked `LF` line endings for `*.ino` and `*.h` in `.gitattributes` to match `test_firmware_files_use_lf_line_endings`.
- Updated `README.md` test count from 18 to 21 tests and documented post-audit fixes and known limits.

## [0.1.0] - 2026-12-30

### Added
- Zero-dependency `.env` configuration loader (`src/lora_weather/config.py`), `pyproject.toml`, `.env.example`, and optional Raspberry Pi SPI dependencies (`requirements-pi.txt`).
- Compact 17-byte packed binary LoRa telemetry protocol with CRC-16/CCITT-FALSE validation and uint16 wrap-around packet-loss calculation (`src/lora_weather/protocol.py`).
- Meteorological physics module (`src/lora_weather/physics.py`) implementing Magnus-Tetens dew point, absolute humidity (g/m^3), QNH sea-level pressure reduction, and seasonal Zambretti short-term barometric forecasts.
- SQLite WAL storage layer (`src/lora_weather/storage.py`) with explicit connection cleanup, derived physical fields, 3-hour barometric delta queries, and CSV export.
- Open-Meteo (Meteo-France model) reference weather collector (`src/lora_weather/reference_api.py`) using standard-library `urllib` with network error handling.
- Metrology comparison and RF link report CLI (`src/lora_weather/metrology.py`) computing paired mean bias, MAE, RMSE, RSSI/SNR stats, and Zambretti forecast.
- Feather 32u4 RFM95 + BME280 Arduino C++ firmware (`firmware/feather_32u4_bme280/feather_32u4_bme280.ino` and `config.example.h`) matching the 17-byte wire layout with `ANTENNA_ATTACHED 0` default safety lock and deep sleep.
- Receive-only Raspberry Pi SPI backend (`RFM95RadioBackend`), deterministic simulator (`--mode simulate`), resource-capped `systemd` units (`systemd/`), and Pi setup script (`scripts/install_pi.sh`).
- Automated `unittest` suite (`tests/`, 18 tests) covering protocol, physics, storage, Open-Meteo parsing, metrology, firmware contract, receiver loop, and Linux `LF` deployment rules.

### Changed
- Configured `.gitattributes` to enforce `LF` line endings on `*.sh`, `*.service`, and `*.timer`.
- Updated `.gitignore` to exclude `.env`, local SQLite files (`data/`, `*.db`), logs, caches, and local firmware `config.h`, while keeping `src/lora_weather/config.py` tracked.
- Rewrote `README.md` in English to match the implemented Phase 0 layout, 17-byte wire specification, hardware safety constraints, live verification results, and known limitations.
