#pragma once

#include "app_config.h"
#include <stdint.h>

enum LevelClass : uint8_t {
    LVL_NORMAL   = 0,
    LVL_WATCH    = 1,
    LVL_HIGH     = 2,
    LVL_OVERFLOW = 3
};

struct AdaptiveDecision {
    uint16_t next_sleep_s;
    bool     immediate_tx;
    uint8_t  alarm_bits;
    LevelClass level_class;
    float    rate_of_rise_cm_per_10m;
};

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
);
