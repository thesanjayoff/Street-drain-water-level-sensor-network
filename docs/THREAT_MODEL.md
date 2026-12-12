# Threat Model — Neermattam

## 1. Assets & Harm Scenarios
- **Volunteer & Public Trust:** False overflow alerts during a storm could cause panic or unsafe street travel; suppressed/missed alerts or tampered thresholds could hide rising water.
- **Sensor Integrity:** Physical tampering, RF replay, or cloned OTAA keys could inject fake flood spikes or fake low levels.
- **Volunteer Privacy:** Volunteer Telegram IDs, phone numbers, emails, and private-property homeowner coordinates must never leak.

## 2. Mitigations Implemented
| Threat | Mitigation |
|---|---|
| Cloned / unknown LoRaWAN node | Per-device OTAA `AppKey`/`NwkKey` (out of repo), DevEUI registry check, unknown/blocked devices rejected with HTTP 403. |
| RF Replay / frame counter rollback | `f_cnt <= last_f_cnt` flagged as `spoof_suspect` (confidence 0.05), excluded from public normal states and alerts. |
| Webhook spoofing / injection | Mandatory HMAC-SHA256 signature (`X-Neermattam-Signature`) on `/api/v1/ingest/{source}` + payload CRC-8 + bounds validation. |
| Cross-site impossible reading | `check_cross_site_tamper_anomaly` flags isolated zero-rain overflow spikes when ward peers are normal, holding alerts for human review. |
| False alert storm / compromise | RBAC (`viewer < volunteer < maintainer < admin`), JWT authentication, emergency `suspend-alerts` switch per site, immutable `audit_log` SQL trigger. |
| Remote config tampering | Downlink `fPort 10` authenticated with 4-byte HMAC-SHA256, monotonic `seq_nonce`, 300 s rate limit, and automatic rollback after 3 bad cycles. |
| Volunteer & homeowner PII leak | Public APIs strip `volunteer_owners`, contact details, and exact coordinates for `hide_exact_location` / private-property sites. |
