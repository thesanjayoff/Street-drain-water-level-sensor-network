#pragma once

#include <stddef.h>
#include <stdint.h>

enum SensorTypeCode : uint8_t {
    SENSOR_ULTRASONIC = 0,
    SENSOR_RADAR      = 1,
    SENSOR_PRESSURE   = 2,
    SENSOR_FLOW       = 3
};

enum QualityFlagBits : uint8_t {
    QF_NONE               = 0x00,
    QF_VALID              = 0x01,
    QF_OUT_OF_RANGE       = 0x02,
    QF_BLIND_ZONE         = 0x04,
    QF_STUCK_ECHO         = 0x08,
    QF_HIGH_VARIANCE_FOAM = 0x10,
    QF_TEMP_FALLBACK      = 0x20,
    QF_BUFFERED_REPLAY    = 0x40,
    QF_HARDWARE_FAULT     = 0x80
};

enum AlarmFlagBits : uint8_t {
    ALM_NONE               = 0x00,
    ALM_RISING_THRESHOLD   = 0x01,
    ALM_HIGH_THRESHOLD     = 0x02,
    ALM_OVERFLOW_THRESHOLD = 0x04,
    ALM_FLOAT_SWITCH       = 0x08,
    ALM_TILT_OR_TAMPER     = 0x10,
    ALM_LOW_BATTERY        = 0x20,
    ALM_RAIN_ACTIVE        = 0x40,
    ALM_HEARTBEAT          = 0x80
};

struct MeasurementResult {
    bool     has_distance;
    uint16_t raw_distance_mm;
    bool     has_level;
    uint16_t water_level_mm;
    uint8_t  quality_flags;
    uint16_t spread_mm;
    uint8_t  valid_sample_count;
};

// Temperature compensation for ultrasonic distance calibrated at 20 C (343.42 m/s).
float speed_of_sound_mps(float temp_c);
uint16_t compensate_distance_for_temp(uint16_t raw_distance_mm, float temp_c);

// Process a burst of ultrasonic distance samples (mm).
// Rejects out-of-range readings, applies MAD outlier rejection, takes median,
// applies temperature compensation, checks blind zone and stuck-echo fouling,
// and computes water level = mounting_height_mm - compensated_distance_mm.
MeasurementResult process_distance_burst(
    const uint16_t* samples_mm,
    size_t count,
    float temp_c,
    bool temp_valid,
    uint16_t mounting_height_mm,
    uint16_t prev_distance_mm,
    uint8_t* consecutive_identical_counter
);
