#pragma once

#include "app_config.h"
#include <stddef.h>
#include <stdint.h>

enum DownlinkCmdCode : uint8_t {
    DL_CMD_SET_SITE_CFG = 1,
    DL_CMD_ROLLBACK     = 2,
    DL_CMD_REBOOT_SAFE  = 3
};

struct DownlinkState {
    SiteGeometryConfig active_cfg;
    SiteGeometryConfig backup_cfg;
    bool     has_backup;
    uint16_t last_seq_nonce;
    uint32_t last_apply_epoch_s;
    uint8_t  post_cfg_bad_cycles;
    bool     pending_verify;
};

struct DownlinkApplyResult {
    bool accepted;
    uint8_t cmd_type;
    const char* reason;
};

// Portable HMAC-SHA256 truncated to 4 bytes (matches Python encode_downlink_config)
void compute_hmac_sha256_tag4(
    const uint8_t* key, size_t key_len,
    const uint8_t* data, size_t data_len,
    uint8_t out_tag[4]
);

DownlinkApplyResult apply_authenticated_downlink(
    DownlinkState& state,
    const uint8_t* raw,
    size_t len,
    const uint8_t* hmac_secret,
    size_t secret_len,
    uint32_t now_epoch_s,
    uint32_t min_interval_s = 300
);

// Automatic rollback check after measurement cycles following a config update
bool check_and_rollback_if_unhealthy(DownlinkState& state, bool measurement_valid);
