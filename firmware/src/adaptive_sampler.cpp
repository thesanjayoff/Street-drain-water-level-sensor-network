#include "adaptive_sampler.h"
#include "measurement.h"

AdaptiveDecision evaluate_adaptive_sampling(
    const SiteGeometryConfig& cfg,
    uint16_t water_level_mm,
    bool has_valid_level,
    uint16_t prev_level_mm,
    uint16_t elapsed_s,
    LevelClass prev_class,
    bool float_switch_active,
    uint16_t battery_mv,
    uint16_t rain_tips,
    bool is_heartbeat_due
) {
    AdaptiveDecision d{};
    d.alarm_bits = ALM_NONE;
    d.next_sleep_s = cfg.calm_interval_s;
    d.level_class = LVL_NORMAL;

    if (float_switch_active) {
        d.alarm_bits |= ALM_FLOAT_SWITCH | ALM_OVERFLOW_THRESHOLD;
        d.level_class = LVL_OVERFLOW;
    }

    if (battery_mv > 0 && battery_mv <= 3050) {
        d.alarm_bits |= ALM_LOW_BATTERY;
    }
    if (rain_tips > 0) {
        d.alarm_bits |= ALM_RAIN_ACTIVE;
    }
    if (is_heartbeat_due) {
        d.alarm_bits |= ALM_HEARTBEAT;
    }

    if (has_valid_level) {
        if (elapsed_s > 0 && prev_level_mm != 0xFFFF) {
            float diff_mm = static_cast<float>(static_cast<int32_t>(water_level_mm) - static_cast<int32_t>(prev_level_mm));
            float mins = static_cast<float>(elapsed_s) / 60.0f;
            d.rate_of_rise_cm_per_10m = (diff_mm / 10.0f) * (10.0f / mins);
        }

        if (water_level_mm >= cfg.overflow_threshold_mm) {
            d.level_class = LVL_OVERFLOW;
            d.alarm_bits |= ALM_OVERFLOW_THRESHOLD | ALM_HIGH_THRESHOLD | ALM_RISING_THRESHOLD;
        } else if (water_level_mm >= cfg.high_threshold_mm) {
            if (d.level_class < LVL_HIGH) d.level_class = LVL_HIGH;
            d.alarm_bits |= ALM_HIGH_THRESHOLD | ALM_RISING_THRESHOLD;
        } else if (water_level_mm >= cfg.watch_threshold_mm || (d.rate_of_rise_cm_per_10m >= 3.0f && water_level_mm >= (cfg.watch_threshold_mm / 2))) {
            if (d.level_class < LVL_WATCH) d.level_class = LVL_WATCH;
            d.alarm_bits |= ALM_RISING_THRESHOLD;
        }
    }

    // Adaptive sleep selection
    if (d.level_class >= LVL_HIGH) {
        d.next_sleep_s = (cfg.fast_interval_s > 60) ? 60 : cfg.fast_interval_s;
    } else if (d.level_class == LVL_WATCH || rain_tips > 0 || d.rate_of_rise_cm_per_10m >= 1.5f) {
        d.next_sleep_s = cfg.fast_interval_s;
    } else if (d.alarm_bits & ALM_LOW_BATTERY) {
        d.next_sleep_s = (cfg.calm_interval_s < 1800) ? 1800 : cfg.calm_interval_s;
    } else {
        d.next_sleep_s = cfg.calm_interval_s;
    }

    // Immediate transmission if threshold escalated or float switch tripped
    d.immediate_tx = (d.level_class > prev_class) || float_switch_active || is_heartbeat_due;
    return d;
}
