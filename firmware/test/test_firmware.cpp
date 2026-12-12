#include "app_config.h"
#include "measurement.h"
#include "adaptive_sampler.h"
#include "payload.h"
#include "ring_buffer.h"

#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>

static void test_burst_outlier_and_temp_comp() {
    // True ~1000 mm with 2 outliers (100, 4200) and temperature 34 C
    const uint16_t samples[] = {100, 998, 1002, 1000, 4200, 1001, 999, 1003, 997};
    uint8_t stuck = 0;
    MeasurementResult r = process_distance_burst(samples, 9, 34.0f, true, 1800, 0xFFFF, &stuck);
    assert(r.has_distance);
    assert(r.has_level);
    assert((r.quality_flags & QF_VALID) != 0);
    // At 34 C, v = 351.904 m/s vs 343.42 m/s => ~1025 mm distance => ~775 mm level
    assert(r.raw_distance_mm >= 1020 && r.raw_distance_mm <= 1030);
    assert(r.water_level_mm == 1800 - r.raw_distance_mm);
    assert(stuck == 0);
}

static void test_blind_zone_and_stuck_detection() {
    const uint16_t blind[] = {140, 141, 139, 140, 140};
    uint8_t stuck = 0;
    MeasurementResult r = process_distance_burst(blind, 5, 28.0f, true, 1800, 0xFFFF, &stuck);
    assert((r.quality_flags & QF_BLIND_ZONE) != 0);
    assert((r.quality_flags & QF_VALID) == 0);

    // Stuck constant echo across 6 cycles
    const uint16_t flat[] = {800, 800, 800, 800, 800};
    uint16_t prev = 800;
    MeasurementResult r_stuck{};
    for (int i = 0; i < 6; ++i) {
        r_stuck = process_distance_burst(flat, 5, 20.0f, true, 1800, prev, &stuck);
        prev = r_stuck.raw_distance_mm;
    }
    assert((r_stuck.quality_flags & QF_STUCK_ECHO) != 0);
    assert((r_stuck.quality_flags & QF_VALID) == 0);
}

static void test_adaptive_sampling_and_immediate_tx() {
    AdaptiveDecision calm = evaluate_adaptive_sampling(
        DEFAULT_SITE_CONFIG, 200, true, 195, 900, LVL_NORMAL, false, 3340, 0, false
    );
    assert(calm.level_class == LVL_NORMAL);
    assert(calm.next_sleep_s == 900);
    assert(!calm.immediate_tx);

    AdaptiveDecision rising = evaluate_adaptive_sampling(
        DEFAULT_SITE_CONFIG, 760, true, 650, 900, LVL_NORMAL, false, 3320, 4, false
    );
    assert(rising.level_class == LVL_WATCH);
    assert(rising.next_sleep_s == 120);
    assert(rising.immediate_tx);

    AdaptiveDecision overflow = evaluate_adaptive_sampling(
        DEFAULT_SITE_CONFIG, 1180, true, 1020, 120, LVL_HIGH, true, 3290, 10, false
    );
    assert(overflow.level_class == LVL_OVERFLOW);
    assert(overflow.next_sleep_s == 60);
    assert((overflow.alarm_bits & ALM_FLOAT_SWITCH) != 0);
    assert(overflow.immediate_tx);
}

static void test_payload_encoding_matches_python_vector() {
    UplinkFrameData f{};
    f.sensor_type = SENSOR_ULTRASONIC;
    f.timestamp_offset_s = 120;
    f.water_level_mm = 845;
    f.raw_distance_mm = 955;
    f.quality_flags = QF_VALID | QF_BUFFERED_REPLAY;
    f.battery_mv = 3340;
    f.temp_c = 29.5f;
    f.alarm_bits = ALM_RISING_THRESHOLD | ALM_RAIN_ACTIVE;
    f.rain_tips = 14;
    f.include_heartbeat = false;

    uint8_t buf[18]{};
    size_t len = encode_uplink_frame(f, buf, sizeof(buf));
    assert(len == 14);
    assert(buf[0] == 0x10);
    assert(buf[3] == 0x03 && buf[4] == 0x4D);  // 845 = 0x034D
    assert(buf[8] == 84);                       // (3340-2500)/10 = 84
    assert(buf[9] == 59);                       // 29.5 * 2 = 59
    assert(buf[13] == crc8_ccitt(buf, 13));

    // Print hex so pytest cross-checks exact byte equality with Python codec!
    for (size_t i = 0; i < len; ++i) {
        std::printf("%02x", buf[i]);
    }
    std::printf("\n");
}

static void test_ring_buffer_overwrite() {
    RingBuffer<int, 3> rb;
    rb.push(1);
    rb.push(2);
    rb.push(3);
    rb.push(4);
    assert(rb.size() == 3);
    int v = 0;
    assert(rb.pop(v) && v == 2);
    assert(rb.pop(v) && v == 3);
    assert(rb.pop(v) && v == 4);
    assert(rb.empty());
}

int main() {
    test_burst_outlier_and_temp_comp();
    test_blind_zone_and_stuck_detection();
    test_adaptive_sampling_and_immediate_tx();
    test_payload_encoding_matches_python_vector();
    test_ring_buffer_overwrite();
    return 0;
}
