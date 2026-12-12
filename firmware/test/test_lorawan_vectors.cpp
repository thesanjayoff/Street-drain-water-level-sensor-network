#include "downlink_auth.h"
#include <cassert>
#include <cstdio>
#include <cstring>

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return 0;
}

int main(int argc, char** argv) {
    // Expects hex of a 20-byte Python-encoded downlink packet as argv[1]
    assert(argc >= 2 && std::strlen(argv[1]) == 40);
    uint8_t pkt[20];
    for (int i = 0; i < 20; ++i) {
        pkt[i] = static_cast<uint8_t>((hex_val(argv[1][2 * i]) << 4) | hex_val(argv[1][2 * i + 1]));
    }

    const char* secret = "test-downlink-secret";
    DownlinkState state{DEFAULT_SITE_CONFIG, DEFAULT_SITE_CONFIG, false, 1, 0, 0, false};

    // 1. Wrong secret rejected
    auto bad_auth = apply_authenticated_downlink(state, pkt, 20, reinterpret_cast<const uint8_t*>("wrong"), 5, 1000);
    assert(!bad_auth.accepted && std::strcmp(bad_auth.reason, "hmac_auth_failed") == 0);

    // 2. Valid packet accepted
    auto ok = apply_authenticated_downlink(state, pkt, 20, reinterpret_cast<const uint8_t*>(secret), std::strlen(secret), 1000);
    assert(ok.accepted);
    assert(state.active_cfg.mounting_height_mm == 1950);
    assert(state.pending_verify);

    // 3. Replay of same seq_nonce rejected
    auto replay = apply_authenticated_downlink(state, pkt, 20, reinterpret_cast<const uint8_t*>(secret), std::strlen(secret), 2000);
    assert(!replay.accepted && std::strcmp(replay.reason, "replay_nonce_rejected") == 0);

    // 4. Three consecutive invalid readings trigger automatic rollback
    assert(!check_and_rollback_if_unhealthy(state, false));
    assert(!check_and_rollback_if_unhealthy(state, false));
    assert(check_and_rollback_if_unhealthy(state, false));
    assert(state.active_cfg.mounting_height_mm == DEFAULT_SITE_CONFIG.mounting_height_mm);
    return 0;
}
