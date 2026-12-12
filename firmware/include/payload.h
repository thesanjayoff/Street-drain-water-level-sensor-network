#pragma once

#include <stddef.h>
#include <stdint.h>

constexpr size_t PAYLOAD_BASE_LEN = 14;
constexpr size_t PAYLOAD_HEARTBEAT_LEN = 18;
constexpr size_t DOWNLINK_CFG_LEN = 20;
constexpr uint16_t PAYLOAD_INVALID_U16 = 0xFFFF;

struct UplinkFrameData {
    uint8_t  sensor_type;
    uint16_t timestamp_offset_s;
    uint16_t water_level_mm;    // 0xFFFF = invalid
    uint16_t raw_distance_mm;   // 0xFFFF = invalid
    uint8_t  quality_flags;
    uint16_t battery_mv;        // 0 = unknown
    float    temp_c;            // NAN = unknown
    uint8_t  alarm_bits;
    uint16_t rain_tips;
    bool     include_heartbeat;
    uint8_t  fw_major;
    uint8_t  fw_minor;
    uint8_t  fw_patch;
    uint8_t  last_error_code;
};

uint8_t crc8_ccitt(const uint8_t* data, size_t len);
size_t encode_uplink_frame(const UplinkFrameData& frame, uint8_t* out_buf, size_t out_cap);
