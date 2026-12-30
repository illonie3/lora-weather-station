// Copy this file to "config.h" in the same folder before flashing.
// Hardware safety reminders (Feather 32u4 RFM95 868 MHz, PID 3078):
//   1. Strict 3.3 V logic only (connect BME280 VIN to Feather 3V pin, NEVER 5V/USB).
//   2. Check EEMB LiPo JST-PH polarity with a multimeter before plugging into the Feather.
//   3. Solder an 8.6 cm (lambda/4 at 868 MHz) wire antenna before setting ANTENNA_ATTACHED to 1.

#pragma once

// Safety lock: keep 0 while testing BME280 over USB without an antenna.
// Set to 1 ONLY after soldering the 8.6 cm quarter-wave antenna to the ANT pad.
#define ANTENNA_ATTACHED 0

// Station identity (0..255, must match LORA_NODE_ID on the Raspberry Pi)
#define NODE_ID 1

// EU 868 MHz ISM band parameters (must match receiver)
#define LORA_FREQ_MHZ 868.1f
#define LORA_TX_POWER_DBM 14  // Max +14 dBm ERP in EU 868 MHz sub-band (duty cycle <= 1%)

// Deep sleep interval: number of 8-second WDT sleep cycles
// 37 cycles ~= 296 s (~5 min) | 75 cycles ~= 600 s (~10 min)
#define SLEEP_CYCLES_8S 37

// Low-battery flag threshold in millivolts (LiPo 3.7 V nominal)
#define LOW_BATTERY_MV 3450

// Set to 1 for USB serial debugging (disable in field to save power and skip serial wait)
#define DEBUG_SERIAL 1
