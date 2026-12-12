# Pilot Evaluation & Usability Protocol

This template records **honest field evaluation results** for a minimum 5-node, 1-monsoon-season neighbourhood pilot (do not fill in synthetic or unmeasured values).

## 1. Controlled Tank & Field Calibration Accuracy
- Controlled water tank range tested: `250 mm – 1500 mm` (calm, ripples, surface foam, floating debris)
- Blind zone behavior observed: `< 220 mm` flagged `QF_BLIND_ZONE` (`quality_flag = blind_zone`)
- Field staff-gauge comparisons (>= 3 sites across bridge rail, culvert wall, pole):
  - Site 1 MAE / cause of error: `____ mm`
  - Site 2 MAE / cause of error: `____ mm`
  - Site 3 MAE / cause of error: `____ mm`

## 2. Reliability & Monsoon Endurance
- Pilot uptime per site (%): `____`
- Packet Delivery Ratio (PDR) vs RSSI/SNR: `____`
- Lowest LiFePO4 battery voltage reached during overcast monsoon spell: `____ mV`
- 3-month enclosure leak/corrosion inspection findings: `____`
- Watchdog resets / vandalism / maintenance visits: `____`

## 3. Alert Quality & Flood-Risk Map Validation
- Observed threshold crossings (manual / safe-distance volunteer photo): `____`
- Detection delay (threshold crossing -> volunteer receipt): `____ min`
- Rate-of-rise lead time before overflow: `____ min`
- Agreement / contradictions with Chennai flood-risk susceptibility ranking: `____`

## 4. Bilingual Usability Study (>= 8 Volunteers & Residents)
Test participants using both **English** and **Tamil** views on mobile phones and record misunderstandings on:
1. Advisory vs official warning distinction (`"Community sensor advisory"` / `"சமூக உணர்வி ஆலோசனை"`).
2. Data age interpretation (`"45 min ago"`).
3. Greyed-out `"No Recent Data"` marker during rain (verifying nobody reads it as `"clear"`).
4. Hardware safety & mounting checklist comprehension.
