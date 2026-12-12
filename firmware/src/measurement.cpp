#include "measurement.h"
#include "app_config.h"

#include <algorithm>
#include <cmath>

namespace {
constexpr size_t MAX_BURST = 31;

uint16_t abs_diff_u16(uint16_t a, uint16_t b) {
    return (a > b) ? (a - b) : (b - a);
}
}  // namespace

float speed_of_sound_mps(float temp_c) {
    return 331.3f + 0.606f * temp_c;
}

uint16_t compensate_distance_for_temp(uint16_t raw_distance_mm, float temp_c) {
    // Most JSN-SR04T / AJ-SR04M boards calculate distance assuming ~343.42 m/s (20 C).
    constexpr float BASELINE_SPEED_MPS = 343.42f;
    float v = speed_of_sound_mps(temp_c);
    if (v < 280.0f || v > 390.0f) {
        return raw_distance_mm;
    }
    float corrected = static_cast<float>(raw_distance_mm) * (v / BASELINE_SPEED_MPS);
    if (corrected < 0.0f) corrected = 0.0f;
    if (corrected > 65000.0f) corrected = 65000.0f;
    return static_cast<uint16_t>(std::lround(corrected));
}

MeasurementResult process_distance_burst(
    const uint16_t* samples_mm,
    size_t count,
    float temp_c,
    bool temp_valid,
    uint16_t mounting_height_mm,
    uint16_t prev_distance_mm,
    uint8_t* consecutive_identical_counter
) {
    MeasurementResult res{};
    res.raw_distance_mm = 0xFFFF;
    res.water_level_mm = 0xFFFF;

    if (!samples_mm || count == 0) {
        res.quality_flags = QF_OUT_OF_RANGE;
        return res;
    }

    uint16_t valid[MAX_BURST];
    size_t n_valid = 0;
    size_t limit = std::min(count, MAX_BURST);
    for (size_t i = 0; i < limit; ++i) {
        uint16_t s = samples_mm[i];
        if (s > 0 && s <= ULTRASONIC_MAX_RANGE_MM) {
            valid[n_valid++] = s;
        }
    }

    if (n_valid < MIN_VALID_BURST_SAMPLES) {
        res.quality_flags = QF_OUT_OF_RANGE;
        res.valid_sample_count = static_cast<uint8_t>(n_valid);
        return res;
    }

    std::sort(valid, valid + n_valid);
    uint16_t rough_med = valid[n_valid / 2];

    // Compute MAD (Median Absolute Deviation) for outlier rejection
    uint16_t devs[MAX_BURST];
    for (size_t i = 0; i < n_valid; ++i) {
        devs[i] = abs_diff_u16(valid[i], rough_med);
    }
    std::sort(devs, devs + n_valid);
    uint16_t mad = devs[n_valid / 2];
    uint16_t threshold = std::max<uint16_t>(35, static_cast<uint16_t>(mad * 3));

    uint16_t filtered[MAX_BURST];
    size_t n_filt = 0;
    for (size_t i = 0; i < n_valid; ++i) {
        if (abs_diff_u16(valid[i], rough_med) <= threshold) {
            filtered[n_filt++] = valid[i];
        }
    }
    if (n_filt == 0) {
        filtered[0] = rough_med;
        n_filt = 1;
    }

    uint16_t med_raw = filtered[n_filt / 2];
    uint16_t spread = filtered[n_filt - 1] - filtered[0];
    uint16_t raw_spread = valid[n_valid - 1] - valid[0];

    float effective_temp = temp_valid ? temp_c : 28.0f;
    uint16_t comp_dist = compensate_distance_for_temp(med_raw, effective_temp);

    res.has_distance = true;
    res.raw_distance_mm = comp_dist;
    res.spread_mm = raw_spread;
    res.valid_sample_count = static_cast<uint8_t>(n_filt);

    uint8_t qf = QF_VALID;
    if (!temp_valid) {
        qf |= QF_TEMP_FALLBACK;
    }
    if (raw_spread > 180 || spread > 120) {
        qf |= QF_HIGH_VARIANCE_FOAM;
    }
    if (comp_dist < ULTRASONIC_BLIND_ZONE_MM) {
        qf |= QF_BLIND_ZONE;
        qf &= ~QF_VALID;
    }

    if (consecutive_identical_counter != nullptr) {
        if (prev_distance_mm != 0xFFFF && abs_diff_u16(comp_dist, prev_distance_mm) <= 1 && comp_dist < mounting_height_mm - 200) {
            if (*consecutive_identical_counter < 255) {
                ++(*consecutive_identical_counter);
            }
        } else {
            *consecutive_identical_counter = 0;
        }
        if (*consecutive_identical_counter >= 6) {
            qf |= QF_STUCK_ECHO;
            qf &= ~QF_VALID;
        }
    }

    if (comp_dist <= mounting_height_mm) {
        res.has_level = true;
        res.water_level_mm = mounting_height_mm - comp_dist;
    } else if (comp_dist <= mounting_height_mm + 40) {
        // Minor dry-floor tolerance
        res.has_level = true;
        res.water_level_mm = 0;
    } else {
        res.has_level = false;
        qf |= QF_OUT_OF_RANGE;
        qf &= ~QF_VALID;
    }

    res.quality_flags = qf;
    return res;
}
