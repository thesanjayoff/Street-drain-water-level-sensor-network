# Neermattam Hardware Build Guide & Bill of Materials

> **Safety & Regulatory First:** Read [SAFETY_AND_PERMISSIONS_CHECKLIST.md](./SAFETY_AND_PERMISSIONS_CHECKLIST.md) before buying, assembling, or mounting any node. **No mains AC wiring** is permitted in any design. Verify Indian WPC/DoT Equipment Type Approval (ETA) and IN865 band/power limits (`865–867 MHz`) before RF deployment.

## 1. Reference Design Overview
- **MCU:** ESP32-S3 (low-power deep sleep ~20–25 µA with GPIO-gated sensor power rail)
- **LoRa Radio:** Semtech SX1262 module (IN865 865–867 MHz) with external SMA whip antenna
- **Primary Level Sensor:** Waterproof ultrasonic probe (**AJ-SR04M** or **JSN-SR04T v3.0**) pointing vertically down
- **Environment Compensation:** BME280 (temperature + humidity) for speed-of-sound compensation (`v = 331.3 + 0.606 * T`)
- **Power:** 2 Wp monocrystalline 5V/6V solar panel -> CN3791/LiFePO4 MPPT charger -> **protected 3.2 V 3000 mAh LiFePO4** cell (safer thermal chemistry than LiPo/NMC)
- **Optional Field Inputs:** Tipping-bucket rain gauge (`0.2 mm/tip`), stainless-steel float switch as independent overflow backup alarm
- **Enclosure:** IP65/IP67 UV-stabilized polycarbonate box, bottom PG7/PG9 cable glands with drip loops, ePTFE pressure-equalizing vent, silica gel desiccant sachet, and conformal-coated PCB

## 2. Bill of Materials (Approximate Per-Node Cost)

| Item | Qty | Spec / Notes | Est. INR (₹) | Est. USD ($) |
|---|---:|---|---:|---:|
| ESP32-S3 + SX1262 LoRa Dev Module (or Heltec/Waveshare Core1262) | 1 | IN865 865–867 MHz compatible | 1,150 | $13.80 |
| AJ-SR04M / JSN-SR04T Waterproof Ultrasonic Sensor | 1 | 20–25 cm blind zone, 2.5 m probe cable | 320 | $3.85 |
| BME280 Temp/Humidity Breakout | 1 | I2C 3.3V speed-of-sound compensation | 160 | $1.90 |
| 3.2V 3000mAh Protected LiFePO4 Cell + Holder | 1 | Integrated PCM/BMS over/under-voltage | 420 | $5.05 |
| LiFePO4 Solar Charger Board (CN3791/CN3065-LFP) + PTC Fuse | 1 | 3.65V float charge cutoff | 190 | $2.30 |
| 2 Wp 5V/6V Monocrystalline Solar Panel | 1 | PET/glass epoxy weatherproof | 260 | $3.10 |
| IP65/IP67 Polycarbonate Enclosure (150×110×70 mm) | 1 | Hinged or gasketed lid | 340 | $4.10 |
| PG7/PG9 Cable Glands + ePTFE Vent + Silica Desiccant | 1 set | Moisture & condensation control | 180 | $2.15 |
| 865 MHz SMA Antenna + Pigtail + P-MOSFET Load Switch + Perfboard | 1 set | Gates sensor 5V boost during sleep | 280 | $3.35 |
| Stainless Brackets, Pipe Clamps & Tamper Screws | 1 set | Bridge rail / culvert / pole mount | 250 | $3.00 |
| **Total Core Node Cost** | | **Excludes optional rain gauge / float switch** | **₹3,550** | **~$42.60** |
| *Optional:* Tipping-bucket rain gauge + float switch | 1 | Extra storm & backup overflow trigger | +₹950 | +$11.40 |

## 3. Wiring & Assembly
See `docs/diagrams/wiring_diagram.svg` for exact pin connections (`firmware/include/app_config.h`).
1. Solder the P-MOSFET high-side load switch (`GPIO6`) between the 3.3V-to-5V boost converter and the ultrasonic VCC so sleep current stays `< 30 µA`.
2. Attach the `100k / 100k` battery voltage divider to `GPIO1` (`BATT_ADC`).
3. Brush **silicone conformal coating** over the main PCB and solder joints to resist monsoon humidity/salt air. **Mask off** the BME280 sensor hole, USB port, antenna SMA connector, and JST headers before coating.
4. Drill all cable glands (`PG7`/`PG9`) on the **bottom face** of the enclosure only, leave external drip loops, place a 10 g **silica gel desiccant** pack inside, and verify lid gasket seating.

## 4. Field Mounting (Bridge Rail, Culvert Wall, Pole)
See `docs/diagrams/mounting_clearance.svg`:
- **Never enter the drain or open manholes.** Mount from pavement/bridge level using a galvanized L-bracket or cantilever arm.
- **Blind Zone:** Keep the transducer at least **25 cm (preferably 40 cm)** above the highest expected overflow water level (`mounting_height_mm - overflow_threshold_mm >= 250 mm`).
- **Beam Cone Clearance:** The ultrasonic cone spreads ~50° (`radius ≈ 0.46 × distance`). Ensure no culvert ledges, side walls, rebar, or utility pipes enter the cone; keep at least 35–50 cm lateral clearance from vertical walls.
- **Bridge Rail:** Clamp a short horizontal arm projecting out over open water, clear of deck drip edges.
- **Culvert Wall:** Bolt bracket to the top parapet above the culvert mouth, angling the probe strictly plumb (vertical) using a spirit level.
- **Pole:** Clamp a cantilever arm onto an existing permitted municipal/RWA pole clear of overhead electrical wires (keep > 2 m from any power line!).

## 5. Optional Future Sensors & Cellular Fallback
- **60/80 GHz Radar Level Sensor (UART/Modbus):** Eliminates ultrasonic temperature drift and surface-foam scatter; fits the exact same `SensorType::RADAR (1)` binary payload.
- **Submersible Vented Pressure Sensor:** Useful where overhead mounting is impossible; uses `SensorType::PRESSURE (2)`.
- **Inlet/Outlet Flow Sensor:** Maps to `SensorType::FLOW (3)`.
- **LTE-M / NB-IoT Fallback (SIM7080G):** For critical underpasses without LoRaWAN gateway coverage, connect SIM7080G via UART to publish the identical 14/18-byte binary frame over MQTT/TLS (requires SIM data plan & higher 4W solar + 6000mAh LiFePO4 sizing).
