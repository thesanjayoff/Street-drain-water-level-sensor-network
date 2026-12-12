#include "payload.h"
#include <cmath>

uint8_t crc8_ccitt(const uint8_t* data, size_t len) {
    uint8_t crc = 0x00;
    for (size_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x80) {
                crc = static_cast<uint8_t>((crc << 1) ^ 0x07);
            } else {
                crc = static_cast<uint8_t>(crc << 1);
            }
        }
    }
    return crc;
}

static uint8_t encode_battery_u8(uint16_t mv) {
    if (mv == 0) return 0xFF;
    if (mv < 2500) mv = 2500;
    if (mv > 5040) mv = 5040;
    return static_cast<uint8_t>((mv - 2500 + 5) / 10);
}

static int8_t encode_temp_i8(float temp_c) {
    if (std::isnan(temp_c)) return -128;
    if (temp_c < -63.5f) temp_c = -63.5f;
    if (temp_c > 63.5f) temp_c = 63.5f;
    return static_cast<int8_t>(std::lround(temp_c * 2.0f));
}

size_t encode_uplink_frame(const UplinkFrameData& frame, uint8_t* out_buf, size_t out_cap) {
    const size_t needed = frame.include_heartbeat ? PAYLOAD_HEARTBEAT_LEN : PAYLOAD_BASE_LEN;
    if (!out_buf || out_cap < needed) {
        return 0;
    }

    out_buf[0] = static_cast<uint8_t>((1u << 4) | (frame.sensor_type & 0x0F));
    out_buf[1] = static_cast<uint8_t>((frame.timestamp_offset_s >> 8) & 0xFF);
    out_buf[2] = static_cast<uint8_t>(frame.timestamp_offset_s & 0xFF);
    out_buf[3] = static_cast<uint8_t>((frame.water_level_mm >> 8) & 0xFF);
    out_buf[4] = static_cast<uint8_t>(frame.water_level_mm & 0xFF);
    out_buf[5] = static_cast<uint8_t>((frame.raw_distance_mm >> 8) & 0xFF);
    out_buf[6] = static_cast<uint8_t>(frame.raw_distance_mm & 0xFF);
    out_buf[7] = frame.quality_flags;
    out_buf[8] = encode_battery_u8(frame.battery_mv);
    out_buf[9] = static_cast<uint8_t>(encode_temp_i8(frame.temp_c));
    out_buf[10] = frame.alarm_bits;
    out_buf[11] = static_cast<uint8_t>((frame.rain_tips >> 8) & 0xFF);
    out_buf[12] = static_cast<uint8_t>(frame.rain_tips & 0xFF);
    out_buf[13] = crc8_ccitt(out_buf, 13);

    if (frame.include_heartbeat) {
        out_buf[14] = frame.fw_major;
        out_buf[15] = frame.fw_minor;
        out_buf[16] = frame.fw_patch;
        out_buf[17] = frame.last_error_code;
    }
    return needed;
}
