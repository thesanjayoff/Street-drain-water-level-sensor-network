#pragma once

// Copy this file to firmware/include/secrets.h (gitignored) OR generate it via:
//   python scripts/provision_device.py --dev-eui <16-hex> --site-id <site-id>
// NEVER commit real OTAA keys or Wi-Fi/HMAC secrets to git!

#define WIFI_SSID "REPLACE_WITH_LOCAL_SSID"
#define WIFI_PASS "REPLACE_WITH_LOCAL_PASSWORD"
#define MQTT_HOST "192.168.1.10"
#define MQTT_PORT 1883

#define NODE_DEV_EUI  "0000000000000000"
#define NODE_SITE_ID  "site-01"

// LoRaWAN 1.0.4 / 1.1 OTAA credentials (unique per node!)
#define LORAWAN_JOIN_EUI  0x0000000000000000ULL
#define LORAWAN_DEV_EUI   0x0000000000000000ULL
#define LORAWAN_APP_KEY   { 0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00 }
#define LORAWAN_NWK_KEY   { 0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00 }

// Downlink authentication secret (must match NEERMATTAM_DOWNLINK_SECRET on backend)
#define DOWNLINK_HMAC_SECRET "REPLACE_WITH_32_CHAR_SECRET"
