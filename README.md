# 🌦️ lora-weather-station

![Status](https://img.shields.io/badge/status-in%20development-orange)
![MCU](https://img.shields.io/badge/MCU-Arduino%20ATmega32u4%20(3.3V)-00979D)
![Radio](https://img.shields.io/badge/radio-LoRa%20868%20MHz-brightgreen)
![Sensors](https://img.shields.io/badge/sensors-BME280%20%7C%20SCD4x-blue)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

**Battery-powered standalone outdoor weather station communicating via 868 MHz LoRa radio to a Raspberry Pi receiver, with a metrological approach (calibration, reference station comparison, Zambretti barometric trend) and indoor air quality extension ($\text{CO}_2$ NDIR).**

---

## 📑 Table of Contents

- [Objectives & Metrological Approach](#-objectives--metrological-approach)
- [Hardware Architecture & Data Flow](#-hardware-architecture--data-flow)
- [Hardware (BOM) & Electrical Constraints](#-hardware-bom--electrical-constraints)
- [Roadmap](#-roadmap)
- [Repository Structure](#-repository-structure)
- [Test Bench & Results](#-test-bench--results)
- [Installation & Quick Start](#-installation--quick-start)
- [Progress Log](#-progress-log)
- [License](#-license)

---

## 🎯 Objectives & Metrological Approach

Beyond simply reading a sensor, this project aims to design and characterize a complete low-power environmental acquisition chain:

1. **Battery power autonomy:** design of an Arduino C++ firmware (ATmega32u4 at 3.3 V / 8 MHz) leveraging *deep sleep* between each measurement cycle (5 to 10 minutes), with battery voltage monitoring via ADC and real power consumption measurements using a multimeter.
2. **868 MHz LoRa radio link characterization:** systematic receiver-side logging of **RSSI** (received signal strength in dBm), **SNR** (signal-to-noise ratio in dB), and packet loss rate through a wall / window.
3. **Metrology and bias quantification:** hourly comparison of readings against the nearest official weather station (Météo-France / Open-Meteo API) to identify the urban heat island effect, building thermal inertia, and solar radiation bias (*no shield vs ventilated white shield* test).
4. **Short-term physical calculations:** dew point, pressure reduced to sea level (QNH), and 3-hour barometric trend using the **Zambretti** algorithm.
5. **Phase 2 — Indoor air quality:** integration of an optical NDIR $\text{CO}_2$ sensor (Sensirion SCD40/SCD41) to study confinement kinetics (1,000 / 1,500 ppm thresholds) and compute indoor vs outdoor absolute humidity ($\text{g/m}^3$).

> **Related project:** the Python receiver runs as an isolated service on the same Raspberry Pi Zero 2 WH as the [`pi-guardian`](https://github.com/illonie3/pi-guardian) project.

---

## 🏗️ Hardware Architecture & Data Flow

```text
[OUTSIDE — Window Sill]                           [INSIDE — Linux Receiver]
┌──────────────────────────────────────┐          ┌──────────────────────────────────────────┐
│ Adafruit Feather 32u4 RFM95 (3.3 V)  │ LoRa 868 │ Raspberry Pi Zero 2 WH                   │
│ • BME280 on I2C bus (T°, RH%, P)     ├─────────►│ • RFM95W (SX1276) module on SPI bus      │
│ • Battery voltage reading (ADC)      │ (5–10 m) │ • Frame decoding + RSSI / SNR logging    │
│ • Deep sleep mode                    │          │ • Timestamped SQLite / CSV storage       │
│ • λ/4 antenna (8.6 cm)               │          │ • Météo-France / Open-Meteo API polling  │
└──────────────────────────────────────┘          │ • Dew point & Zambretti calculations     │
                                                  └──────────────────────────────────────────┘
[PHASE 2 — Desk]
┌──────────────────────────────────────┐
│ NDIR CO2 sensor (SCD40 / SCD41)      ├──────────► CO2 ppm & absolute humidity (g/m³) tracking
└──────────────────────────────────────┘
```

---

## 🔧 Hardware (BOM) & Electrical Constraints

### Phase 1 — LoRa Weather Station

| Component | Selected Part | Key Specifications | Role |
| :--- | :--- | :--- | :--- |
| **MCU + Radio Node** | Adafruit Feather 32u4 RFM95 | ATmega32u4 (3.3 V / 8 MHz), integrated 868 MHz LoRa & battery voltage divider | Sensor acquisition, *deep sleep*, LoRa transmission |
| **Weather Sensor** | BME280 | 3.3 V, I2C bus | Temperature, relative humidity, pressure |
| **Radio Receiver** | RFM95W Breakout (SX1276) | 868 MHz, 3.3 V, SPI bus (2.54 mm pitch) | Frame reception on Raspberry Pi |
| **Linux Gateway** | Raspberry Pi Zero 2 WH | *Headless* Linux, SPI enabled | Reception, storage, weather API, calculations |
| **Antennas** | 2× quarter-wave whips | 8.6 cm solid copper wire ($\lambda/4$ at 868 MHz) | Impedance matching for European ISM band |
| **Node Power Supply** | 3× AA battery holder | Standalone power | Outdoor energy source |

### Phase 2 — Air Quality (planned)
- **Sensirion SCD40 or SCD41**: true photoacoustic NDIR $\text{CO}_2$ sensor (unlike eCO2 sensors extrapolated from VOCs).

### Strict Hardware Precautions
- **3.3 V voltage only:** no 5 V signal on the RFM95W or BME280 modules.
- **868 MHz ISM band (Europe):** strict compliance with the duty cycle limit ($\le 1\,\%$).
- **RF protection:** never trigger a LoRa transmission without a soldered or connected antenna.

---

## 🗺️ Roadmap

### Phase 0 — Software Preparation (without hardware)
- [x] Specifications, hardware selection, and Phase 1 order
- [ ] Python weather reference module (Open-Meteo / Météo-France query, dew point, QNH, Zambretti)
- [ ] LoRa frame protocol definition (compact format + checksum/packet counter)
- [ ] Arduino C++ firmware skeleton (`BME280` + `RadioHead` + *deep sleep*)

### Phase 1 — Assembly, Radio & Metrology
- [ ] Soldering headers and 8.6 cm antennas + voltage checks with a multimeter
- [ ] LoRa radio link test (Feather 32u4 → Raspberry Pi SPI) and RSSI / SNR measurement
- [ ] Power consumption measurement campaign with a multimeter (deep sleep vs TX peak)
- [ ] 72-hour comparison with official weather station + ventilated white shield test (radiative bias)

### Phase 2 — Air Quality ($\text{CO}_2$) & Integration
- [ ] Integration of the SCD40/SCD41 sensor ($\text{CO}_2$ curves in ppm & absolute humidity)
- [ ] Query gateway and ventilation alerts on WhatsApp (via Nestor)

---

## 📂 Repository Structure

> *Target structure updated throughout development.*

```text
lora-weather-station/
├── docs/                  # Wiring diagrams, comparative plots, and metrology notes
├── firmware/              # Embedded Arduino (C++) code for Feather 32u4 + BME280
│   └── sonde_lora_bme280/
├── receiver/              # Python SPI receiver (RFM95W) and SQLite storage on Raspberry Pi
├── analytics/             # Reference weather API, dew point, Zambretti & charts
├── .gitignore
└── README.md
```

---

## 📊 Test Bench & Results

*Table populated as soon as hardware testing begins with the multimeter and in the field.*

| Parameter | Target / Reference | Measured Value | Conditions / Method |
| :--- | :---: | :---: | :--- |
| Current in *deep sleep* | $< 500\ \mu\text{A}$ | *To be measured* | Multimeter in series (µA/mA range) |
| LoRa TX peak current | $\sim 80\text{–}120\ \text{mA}$ | *To be measured* | 868 MHz transmission (measured duration) |
| Theoretical battery life (3× AA) | $> 3\text{ months}$ | *To be calculated* | Energy budget based on real measurements |
| Radio link (RSSI / SNR) | $> -110\ \text{dBm}$ | *To be measured* | Through wall / window outdoor → indoor |
| Thermal bias (without vs with shield) | $< \pm 1.0\ ^\circ\text{C}$ | *To be measured* | Hourly deviation vs local weather station |

---

## 🚀 Installation & Quick Start

*Compilation instructions (Arduino IDE, Adafruit AVR boards, `RadioHead` / `Adafruit_BME280` libraries) and Raspberry Pi Python deployment steps will be documented here at each validated milestone.*

---

## 📝 Progress Log

- **v0.1 — Initialization:** creation of the dedicated repository for the standalone 868 MHz LoRa weather station, definition of the Feather 32u4 + BME280 + Raspberry Pi architecture, and order of Phase 1 hardware.

---

## 📄 License

Project distributed under the **MIT** license.