#pragma once

#include <stdint.h>

// Single source of truth for firmware branding
#ifndef NEERMATTAM_APP_NAME
#define NEERMATTAM_APP_NAME "Neermattam"
#endif

#define NEERMATTAM_FW_MAJOR 1
#define NEERMATTAM_FW_MINOR 2
#define NEERMATTAM_FW_PATCH 0
#define NEERMATTAM_FW_VERSION "1.2.0"

// Hardware pin mapping (ESP32-S3 reference node)
namespace Pins {
constexpr int ULTRASONIC_TRIG = 4;   // Or UART TX for AJ-SR04M Mode 2
constexpr int ULTRASONIC_ECHO = 5;   // Or UART RX for AJ-SR04M Mode 2
constexpr int SENSOR_PWR_EN   = 6;   // P-MOSFET / load switch gating 5V boost
constexpr int RAIN_GAUGE_INT  = 7;   // Tipping-bucket reed switch (active LOW)
constexpr int FLOAT_SW_INT    = 8;   // Independent overflow float switch (active LOW)
constexpr int BATT_ADC        = 1;   // 100k/100k divider to LiFePO4 battery
constexpr int I2C_SDA         = 17;  // BME280 temp/humidity
constexpr int I2C_SCL         = 18;

// SX1262 LoRa SPI pins
constexpr int LORA_NSS        = 10;
constexpr int LORA_SCK        = 12;
constexpr int LORA_MOSI       = 11;
constexpr int LORA_MISO       = 13;
constexpr int LORA_RESET      = 14;
constexpr int LORA_DIO1       = 21;
constexpr int LORA_BUSY       = 47;
}

// Physical sensor constraints (JSN-SR04T / AJ-SR04M)
constexpr uint16_t ULTRASONIC_BLIND_ZONE_MM = 220;
constexpr uint16_t ULTRASONIC_MAX_RANGE_MM  = 4500;
constexpr uint8_t  DEFAULT_BURST_SAMPLES    = 9;
constexpr uint8_t  MIN_VALID_BURST_SAMPLES  = 3;

// Default per-site installation geometry (overridable via authenticated downlink)
struct SiteGeometryConfig {
    uint16_t mounting_height_mm;
    uint16_t drain_depth_mm;
    int16_t  street_level_offset_mm;
    uint16_t watch_threshold_mm;
    uint16_t high_threshold_mm;
    uint16_t overflow_threshold_mm;
    uint16_t calm_interval_s;
    uint16_t fast_interval_s;
    uint8_t  burst_samples;
};

constexpr SiteGeometryConfig DEFAULT_SITE_CONFIG = {
    1800,  // mounting_height_mm
    1200,  // drain_depth_mm
    80,    // street_level_offset_mm
    720,   // watch_threshold_mm
    960,   // high_threshold_mm
    1140,  // overflow_threshold_mm
    900,   // calm_interval_s (15 min)
    120,   // fast_interval_s (2 min)
    9      // burst_samples
};
