# Low-Power Engineering, Battery Safety & Monsoon Solar Sizing

## 1. Safer Battery Chemistry Choice: LiFePO4 (3.2 V)
Neermattam specifies a **3.2 V 3000 mAh protected LiFePO4 (Lithium Iron Phosphate)** cell (26650 or 18650 with onboard protection PCM/BMS) instead of standard 3.7 V Li-ion / LiPo pouch cells:
- **Thermal & fire safety:** LiFePO4 has a substantially higher thermal-runaway threshold (~270 °C vs ~150–210 °C for LiCoO2/NMC) and resists swelling inside sun-baked pole/bridge enclosures in Chennai summers (40–45 °C ambient, >55 °C enclosure internal).
- **Cycle life:** >2,000 charge cycles (~5+ years of daily solar cycling).
- **Mandatory protections:** Every node MUST include over-charge (3.65 V), over-discharge (2.5 V), over-current/short-circuit protection, and a resettable PTC polyfuse on the solar input.
- **No mains wiring:** Strictly extra-low-voltage (<6 V DC) solar/battery power only. Never tap streetlights or mains AC lines.

## 2. Measured & Modeled Current Budget
Using `tools/power_budget.py` with load-switched 5 V boost (`SENSOR_PWR_EN` MOSFET):
- **Deep sleep (`~25 µA`):** ESP32-S3 deep sleep + SX1262 sleep + pull-ups.
- **Measurement burst (`~38 mA` for `0.70 s`):** 9 ultrasonic pulses + BME280 I2C read.
- **LoRaWAN TX at +14 dBm, SF9 (`~95 mA` for `165 ms`) + RX1/RX2 (`16 mA` for `120 ms`).**
- **Daily draw (20 h calm @ 15 min + 4 h storm @ 2 min):** **~1.7–2.2 mAh/day** (~1100+ days theoretical sleep-only; >100 days with zero sun on a 3000 mAh cell; real self-discharge + Wi-Fi fallback draws more).
- Note: For the **Wi-Fi + MQTT development prototype**, average draw is ~5–12 mAh/day due to Wi-Fi association (~3–5 s at 120 mA), which reduces no-sun autonomy to ~20–40 days.

## 3. Monsoon Solar Sizing (7 Consecutive Overcast Days)
- Even under severe Northeast Monsoon overcast (`0.8` peak sun hours/day), a **2 Wp monocrystalline solar panel** paired with a LiFePO4 solar MPPT charger (e.g., CN3791 / CN3065-LiFePO4 variant) harvests **~340 mAh/day**, exceeding the LoRaWAN node's storm draw (~2.5 mAh/day) with >100× margin, and even supports frequent storm sampling or occasional Wi-Fi diagnostics.
- Mount the panel tilted ~15° south/open sky, away from tree canopy and pigeon roosts.
