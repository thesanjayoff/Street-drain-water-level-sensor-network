# Neermattam (நீர்மட்டம்) — Community Street-Drain Water-Level Advisory Network

> **Community Advisory Only — Not an Official Warning System.**  
> Neermattam complements official flood monitoring (Greater Chennai Corporation / TNSDMA / IMD) and never replaces it. Nobody should ever enter drains, open manholes, or wade into floodwater to install or inspect a sensor.

The application name is centralized in a single constant (`APP_NAME` in `backend/app/config.py` and `NEERMATTAM_APP_NAME` in `firmware/include/app_config.h`) so deployments can rename it from one place. **No ads, no tracking, no data sales.**

---

## Quick Start (Runs Immediately With Demo Data & Simulator)

```bash
# 1. Start backend + mobile-first bilingual dashboard (auto-seeds 12 fictional demo sites)
uvicorn backend.app.main:app --reload --port 8000

# 2. Open dashboard in browser:
#    http://127.0.0.1:8000/

# 3. Run the sensor simulator against the live backend or stdout
python -m simulator.sensor_sim --scenario storm_cloudburst --steps 12

# 4. Run full automated unit, C++ firmware, security, and E2E storm tests
pytest -v
```

---

## Architecture

1. **Firmware & Hardware (`firmware/`, `decoders/`, `docs/`):**
   - ESP32-S3 + **SX1262 LoRaWAN (IN865)** firmware using **RadioLib** (`firmware/src/main_lorawan.cpp`) with Class A OTAA, ADR, fair-use airtime cap, RTC deep-sleep ring buffer, and HMAC-authenticated downlink config updates with auto-rollback.
   - **Wi-Fi + MQTT** development firmware (`firmware/src/main_wifi_mqtt.cpp`) sharing the exact 14/18-byte binary payload, N-sample MAD outlier filter, temperature-compensated speed of sound, blind-zone/stuck-echo detection, and adaptive sampling.
   - Matching JavaScript payload decoders for **ChirpStack v4** (`decoders/chirpstack/decoder.js`) and **The Things Stack** (`decoders/ttn/decoder.js`).
   - Low-cost BOM (~₹3,550 / ~$42.60 per node), safer **3.2 V LiFePO4** solar power sizing (`tools/power_budget.py`), SVG wiring/mounting diagrams (`docs/diagrams/`), and Tamil/English safety & permissions checklists.
2. **Backend, Quality Engine & Alerts (`backend/app/`):**
   - Multi-transport ingestion (`ChirpStack`, `TTS`, `MQTT`), multi-gateway deduplication, delayed replay handling, and TimescaleDB (`migrations/timescaledb_init.sql`) + zero-config SQLite WAL time-series store.
   - Calibration & drift detection, rain-to-level analytics, optional Open-Meteo rainfall context (`CC BY 4.0`, non-commercial), bilingual alert engine with cooldowns/escalation/confirmation-hold/suspension, and maintainer no-data watchdog.
   - RBAC (`viewer`, `volunteer`, `maintainer`, `admin`), immutable `audit_log`, DPDP-aligned privacy controls, Open Data API (`/api/v1/public/sites`, `.geojson`, `.csv`), and human-in-the-loop civic report drafts.
3. **Mobile-First Bilingual Dashboard (`dashboard/`):**
   - Tamil & English UI (`dashboard/i18n/ta.json`, `en.json`), MapLibre GL JS map (with offline SVG spatial fallback), Storm View, Station Detail graphs, Volunteer Console, and prominent verified emergency numbers (`1913`, `1070`, `1077`, `044-4567 4567`, `112`, `1912`, verified `2026-12-12`).

---

## Honest Evaluation Status & Limitations
- **Verified in this repository:** Binary payload test vectors across Python, C++, and JS; C++ firmware filtering, temperature compensation, blind-zone/stuck detection, adaptive sampling, and HMAC downlink rollback; LoRaWAN 7-day overcast solar power budget; RBAC, replay/spoof/cross-site tamper rejection, alert suspension lock, PII non-leakage; and full simulator-driven E2E storm flow.
- **Pending physical field pilot:** Controlled water-tank MAE sweeps, multi-site field staff-gauge accuracy, 3-month monsoon endurance/PDR, flood-risk susceptibility correlation against live municipal data, and >= 8-volunteer Tamil/English usability trials are structured in `evaluation/evaluate_pilot.py` and `evaluation/PILOT_EVALUATION_REPORT_TEMPLATE.md` for physical deployment.
- See [docs/HOW_IT_WORKS_AND_LIMITS.md](docs/HOW_IT_WORKS_AND_LIMITS.md) for full technical limitations.

---

## Licenses
- Software & Firmware: **MIT License** (`LICENSE`)
- Open Data Exports & Documentation: **CC BY 4.0**
