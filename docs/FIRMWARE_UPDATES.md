# Firmware Versioning & Safe Update Policy

- **Versioning:** Semantic versioning `MAJOR.MINOR.PATCH` (`NEERMATTAM_FW_VERSION` in `firmware/include/app_config.h`), reported in every 12-cycle heartbeat (`fPort 2`).
- **Primary Update Path (Recommended for Field Nodes):** Physical USB-C / UART update during safe daylight 2-person maintenance using signed PlatformIO/esptool binaries, followed by verifying the first heartbeat and a dry-distance sanity check.
- **Optional Over-the-Air (OTA) Updates (Wi-Fi Maintenance Mode Only):**
  - Do **not** run automatic unattended OTA over LoRaWAN.
  - If Wi-Fi OTA is triggered manually via authenticated maintenance button/command, use ESP-IDF dual OTA partitions (`ota_0` / `ota_1`) with ECDSA-P256 firmware signature verification (`CONFIG_SECURE_SIGNED_APPS_ECDSA_V2`) and `esp_ota_mark_app_valid_cancel_rollback()` only after a successful sensor burst + uplink health check.
