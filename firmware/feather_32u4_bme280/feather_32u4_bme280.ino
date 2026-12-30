/*
 * lora-weather-station — Outdoor LoRa Telemetry Node Firmware
 *
 * Target hardware:
 *   - Adafruit Feather 32u4 RFM95 LoRa 868 MHz (ATmega32u4, 3.3 V, 8 MHz)
 *   - BME280 environmental sensor on I2C (strict 3.3 V; auto-detects 0x76 / 0x77)
 *   - 3.7 V LiPo battery monitored via built-in divider on A9
 *   - 8.6 cm quarter-wave wire antenna on ANT pad
 *
 * Required Arduino libraries:
 *   - RadioHead (RH_RF95)
 *   - Adafruit BME280 Library (+ Adafruit Unified Sensor)
 *   - Low-Power (by Rocket Scream Electronics)
 *
 * Wire protocol: 17-byte packed little-endian binary frame matching
 * src/lora_weather/protocol.py (PROTOCOL_VERSION = 1, CRC-16/CCITT-FALSE).
 */

#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <math.h>
#include <RH_RF95.h>
#include <Adafruit_BME280.h>
#include <LowPower.h>

#if defined(__has_include)
  #if __has_include("config.h")
    #include "config.h"
  #else
    #include "config.example.h"
  #endif
#else
  #include "config.example.h"
#endif

// Feather 32u4 RFM95 internal wiring
static constexpr uint8_t RFM95_CS = 8;
static constexpr uint8_t RFM95_RST = 4;
static constexpr uint8_t RFM95_INT = 7;
static constexpr uint8_t VBAT_PIN = A9;

// Shared binary protocol constants (see src/lora_weather/protocol.py)
static constexpr uint8_t PROTOCOL_VERSION = 1;
static constexpr uint16_t HUMIDITY_MISSING_RAW = 0xFFFF;
static constexpr uint8_t FLAG_LOW_BATTERY = (1U << 0);
static constexpr uint8_t FLAG_SENSOR_ERROR = (1U << 1);
static constexpr uint8_t FLAG_HUMIDITY_MISSING = (1U << 2);

struct __attribute__((packed)) WeatherFrame {
  uint8_t version;
  uint8_t node_id;
  uint16_t seq;
  int16_t temp_c_x100;
  uint16_t humidity_x100;
  uint32_t pressure_pa;
  uint16_t vbat_mv;
  uint8_t flags;
  uint16_t crc16;
};

static_assert(sizeof(WeatherFrame) == 17, "WeatherFrame must be exactly 17 bytes");

RH_RF95 rf95(RFM95_CS, RFM95_INT);
Adafruit_BME280 bme;

static bool bme_ready = false;
static bool radio_ready = false;
static uint16_t packet_seq = 0;

static uint16_t crc16_ccitt(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (uint8_t bit = 0; bit < 8; ++bit) {
      if (crc & 0x8000) {
        crc = static_cast<uint16_t>((crc << 1) ^ 0x1021);
      } else {
        crc = static_cast<uint16_t>(crc << 1);
      }
    }
  }
  return crc;
}

static uint16_t read_battery_mv() {
  // Feather 32u4 has an onboard 100k/100k divider on A9 (ratio 2x), Vref = 3300 mV.
  analogRead(VBAT_PIN);  // Discard first conversion after wake-up
  uint32_t sum = 0;
  for (uint8_t i = 0; i < 4; ++i) {
    sum += static_cast<uint32_t>(analogRead(VBAT_PIN));
  }
  uint32_t avg = sum / 4;
  return static_cast<uint16_t>((avg * 6600UL) / 1024UL);
}

static bool init_bme280() {
  bool ok = bme.begin(0x76, &Wire);
  if (!ok) {
    ok = bme.begin(0x77, &Wire);
  }
  if (!ok) {
    return false;
  }
  // Forced mode puts the BME280 back to sleep automatically after each reading.
  bme.setSampling(
      Adafruit_BME280::MODE_FORCED,
      Adafruit_BME280::SAMPLING_X1,
      Adafruit_BME280::SAMPLING_X1,
      Adafruit_BME280::SAMPLING_X1,
      Adafruit_BME280::FILTER_OFF);
  return true;
}

static bool init_radio() {
  pinMode(RFM95_RST, OUTPUT);
  digitalWrite(RFM95_RST, HIGH);
  delay(10);
  digitalWrite(RFM95_RST, LOW);
  delay(10);
  digitalWrite(RFM95_RST, HIGH);
  delay(10);

  if (!rf95.init()) {
    return false;
  }
  if (!rf95.setFrequency(LORA_FREQ_MHZ)) {
    return false;
  }
  // Explicit RadioHead default: BW 125 kHz, CR 4/5, SF7 (low Time-on-Air -> duty cycle << 1%)
  rf95.setModemConfig(RH_RF95::Bw125Cr45Sf128);
  rf95.setTxPower(LORA_TX_POWER_DBM, false);
  rf95.sleep();
  return true;
}

static void deep_sleep_cycles(uint16_t cycles_8s) {
  for (uint16_t i = 0; i < cycles_8s; ++i) {
    LowPower.powerDown(SLEEP_8S, ADC_OFF, BOD_OFF);
  }
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);

#if DEBUG_SERIAL
  Serial.begin(115200);
  uint32_t start_ms = millis();
  while (!Serial && (millis() - start_ms) < 3000) {
    delay(10);
  }
  Serial.println(F("[lora-weather-station] Feather 32u4 boot"));
#endif

  Wire.begin();
  bme_ready = init_bme280();
  radio_ready = init_radio();

#if DEBUG_SERIAL
  Serial.print(F("BME280: "));
  Serial.println(bme_ready ? F("OK") : F("NOT FOUND"));
  Serial.print(F("RFM95 : "));
  Serial.println(radio_ready ? F("OK") : F("INIT FAILED"));
  if (!ANTENNA_ATTACHED) {
    Serial.println(F("WARNING: TX blocked (ANTENNA_ATTACHED == 0). Solder 8.6 cm antenna first."));
  }
#endif
}

void loop() {
  WeatherFrame frame = {};
  frame.version = PROTOCOL_VERSION;
  frame.node_id = NODE_ID;
  frame.seq = packet_seq++;
  frame.vbat_mv = read_battery_mv();
  frame.flags = 0;

  if (frame.vbat_mv > 0 && frame.vbat_mv < LOW_BATTERY_MV) {
    frame.flags |= FLAG_LOW_BATTERY;
  }

  if (!bme_ready) {
    bme_ready = init_bme280();
  }

  if (bme_ready) {
    bme.takeForcedMeasurement();
    float temp_c = bme.readTemperature();
    float hum_pct = bme.readHumidity();
    float press_pa = bme.readPressure();

    if (isnan(temp_c) || isnan(press_pa) || press_pa <= 0.0f) {
      bme_ready = false;
      frame.flags |= FLAG_SENSOR_ERROR;
      frame.humidity_x100 = HUMIDITY_MISSING_RAW;
      frame.flags |= FLAG_HUMIDITY_MISSING;
    } else {
      frame.temp_c_x100 = static_cast<int16_t>(lround(temp_c * 100.0f));
      frame.pressure_pa = static_cast<uint32_t>(lround(press_pa));

      if (isnan(hum_pct) || hum_pct < 0.0f || hum_pct > 100.0f) {
        frame.humidity_x100 = HUMIDITY_MISSING_RAW;
        frame.flags |= FLAG_HUMIDITY_MISSING;
      } else {
        frame.humidity_x100 = static_cast<uint16_t>(lround(hum_pct * 100.0f));
      }
    }
  } else {
    frame.flags |= FLAG_SENSOR_ERROR | FLAG_HUMIDITY_MISSING;
    frame.humidity_x100 = HUMIDITY_MISSING_RAW;
  }

  const uint8_t* raw_bytes = reinterpret_cast<const uint8_t*>(&frame);
  frame.crc16 = crc16_ccitt(raw_bytes, sizeof(WeatherFrame) - sizeof(frame.crc16));

#if DEBUG_SERIAL
  Serial.print(F("seq="));
  Serial.print(frame.seq);
  Serial.print(F(" T="));
  Serial.print(frame.temp_c_x100 / 100.0f, 2);
  Serial.print(F("C RH="));
  if (frame.humidity_x100 == HUMIDITY_MISSING_RAW) {
    Serial.print(F("N/A"));
  } else {
    Serial.print(frame.humidity_x100 / 100.0f, 2);
    Serial.print(F("%"));
  }
  Serial.print(F(" P="));
  Serial.print(frame.pressure_pa / 100.0f, 2);
  Serial.print(F("hPa Vbat="));
  Serial.print(frame.vbat_mv);
  Serial.print(F("mV CRC=0x"));
  Serial.println(frame.crc16, HEX);
  Serial.flush();
#endif

#if ANTENNA_ATTACHED
  if (radio_ready) {
    digitalWrite(LED_BUILTIN, HIGH);
    rf95.send(raw_bytes, sizeof(WeatherFrame));
    rf95.waitPacketSent();
    rf95.sleep();
    digitalWrite(LED_BUILTIN, LOW);
  }
#endif

#if DEBUG_SERIAL
  // In USB debug mode, use short delay instead of powerDown so CDC serial stays alive.
  delay(10000);
#else
  deep_sleep_cycles(SLEEP_CYCLES_8S);
#endif
}
