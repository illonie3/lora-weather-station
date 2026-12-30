# Changelog

All notable changes to this project are documented in this file.

The format follows Keep a Changelog and Semantic Versioning.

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
