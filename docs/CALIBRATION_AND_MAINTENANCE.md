# Calibration & Maintenance Guide

## 1. Site Calibration Procedure (Safe Above-Ground Method)
1. Measure `mounting_height_mm` from the drain/culvert floor vertically up to the ultrasonic transducer face using a laser distance meter or weighted plumb tape from above (never entering the drain).
2. Where safe and visible from above, mount or read a marked staff gauge / painted wall reference at known water depths (`0 mm`, `200 mm`, `500 mm`).
3. Take a timestamped photo from a safe pavement vantage point (`photo_ref`).
4. Submit the simultaneous manual reading and sensor reading via `POST /api/v1/sites/{site_id}/calibrate` (or Volunteer Console).
5. The backend computes `error_mm`, updates `calibration_uncertainty_mm`, and raises a drift flag if `|mean_error_mm| >= 25 mm`.

## 2. Pre-Monsoon Checklist (Before October Northeast Monsoon)
- [ ] Inspect enclosure gasket, PG cable glands, and replace silica gel desiccant pack.
- [ ] Gently wipe ultrasonic transducer face (remove spider webs, mud splatter, wasp nests).
- [ ] Check solar panel cleanliness, bracket bolts, and antenna SMA tightness.
- [ ] Measure LiFePO4 battery resting voltage (`>= 3.25 V` healthy) and verify solar charge current in sunlight.
- [ ] Verify dry-floor distance vs `mounting_height_mm` and record a fresh calibration check.
- [ ] Confirm site alert thresholds (`watch`, `high`, `overflow`) with local ward volunteers.

## 3. Post-Storm & Post-Monsoon Review Template
- **Site ID / Name:**
- **Inspection Date & 2-Person Team:**
- **Physical Condition:** Enclosure dry? Any corrosion, insect nesting, or bracket looseness?
- **Lowest Battery Voltage During Monsoon:** ____ mV
- **Sensor Accuracy Check (Manual vs Sensor):** ____ mm error
- **Thresholds Crossed & Volunteer Actions Taken:**
- **Follow-up Repairs Needed:**
