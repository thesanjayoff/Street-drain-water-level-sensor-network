# LoRaWAN IN865 Configuration, Security & Key Provisioning

## 1. Regional Parameters (IN865–867 MHz)
- **Band:** `865.0 – 867.0 MHz` (license-exempt SRD band in India; verify current WPC/DoT Equipment Type Approval (ETA) and power limits before field deployment).
- **Mandatory Default Channels (125 kHz, DR0–DR5):**
  1. `865.0625 MHz`
  2. `865.4025 MHz`
  3. `865.9850 MHz`
- **RX2 Window:** `866.550 MHz` at DR2.
- **Radio Mode:** LoRaWAN Class A, OTAA (`beginOTAA`), Adaptive Data Rate (ADR) enabled, conservative TX power cap (+14 dBm default; max allowed subject to WPC ETA).

## 2. Fair-Use & Airtime Limits
- Although LoRaWAN IN865 regional parameters do not specify an EU868-style 1% duty-cycle cap, community networks (e.g., The Things Network) enforce a **30 seconds/day uplink airtime fair-use limit** and **10 downlinks/day**.
- Firmware enforces `DAILY_AIRTIME_BUDGET_MS = 30000` and caps confirmed uplinks to **4/day** reserved strictly for `LVL_HIGH`/`LVL_OVERFLOW` escalations.

## 3. OTAA Key Hygiene & Provisioning
- Never commit `AppKey`, `NwkKey`, Wi-Fi passwords, or `DOWNLINK_HMAC_SECRET` to git (`firmware/include/secrets.h` is in `.gitignore`).
- Provision unique keys per node using:
  ```bash
  python scripts/provision_device.py --dev-eui 0080E11500140001 --site-id site-01
  ```
- Register the printed `DevEUI`, `JoinEUI`, `AppKey`, and `NwkKey` in ChirpStack v4 or The Things Stack v3, and configure the matching payload decoder from `decoders/chirpstack/decoder.js` or `decoders/ttn/decoder.js`.

## 4. Authenticated Downlink Config & Rollback
- Downlink commands on `fPort 10` carry a 20-byte frame with a strictly monotonic `seq_nonce` and a 4-byte `HMAC-SHA256` tag (`DOWNLINK_HMAC_SECRET`).
- Rate-limited to at most one configuration change per 300 seconds.
- Before applying a new geometry/threshold config, the node snapshots `backup_cfg`. If 3 consecutive measurement cycles fail validation after a remote config update, the node automatically rolls back to `backup_cfg`.
