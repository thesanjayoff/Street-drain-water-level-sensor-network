# Hardware-in-the-Loop (HIL) Test Plan

Run every item below on the bench before field deployment of any firmware or hardware revision:

1. **Controlled Water Tank Sweep:**
   - Mount node over a 1.5 m test tank with a millimeter ruler/staff gauge.
   - Measure across distances `250 mm` to `1500 mm` in `100 mm` steps (30 cycles per step).
   - Verify **Mean Absolute Error (MAE) <= 10 mm** in calm water.
   - Verify **Blind Zone (`< 220 mm`)** sets `QF_BLIND_ZONE` and clears `QF_VALID`.
2. **Surface Disturbance & Fouling Tests:**
   - Simulate falling rain droplets + surface ripples + soap foam; confirm `QF_HIGH_VARIANCE_FOAM` flags noisy bursts rather than reporting smooth normal readings.
   - Place cardboard/webbing 120 mm below transducer for 6 cycles; confirm `QF_STUCK_ECHO` triggers.
3. **Temperature Compensation Verification:**
   - Warm enclosure/air path from 22 °C to 40 °C while holding physical distance constant; verify compensated distance error stays `< 8 mm` vs uncompensated ~25 mm drift.
4. **Power Profiler & Brownout / Watchdog Test:**
   - Measure deep-sleep current with a Nordic PPK2 / uCurrent (`target <= 35 µA`).
   - Drop supply voltage to `2.6 V` and verify clean brownout reset without NVS/RTC corruption.
   - Inject an infinite loop in test build; verify ESP task watchdog resets cleanly within 20 s.
5. **LoRaWAN IN865 OTAA & Buffered Replay:**
   - Power off gateway for 1 hour (4 cycles), restore gateway, and confirm buffered uplinks replay with `QF_BUFFERED_REPLAY` and backend preserves chronological timestamps.
   - Send one invalid-HMAC downlink and one valid `SET_SITE_CFG` downlink on `fPort 10`; verify rejection/acceptance and automatic rollback after 3 synthetic bad cycles.
