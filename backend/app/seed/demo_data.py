"""Demo monsoon dataset for Neermattam.

Populates 12 fictional sites across a fictional ward ("Ward 142 - Fictional
Adyar-Velachery Pilot Zone") with 45 days of monsoon season telemetry, storm
peaks, calibration checks, alerts, and maintenance logs so the dashboard works
immediately on first run without hardware.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from backend.app.config import APP_NAME
from backend.app.payload.codec import AlarmBit, QualityFlag
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc


DEMO_SITES = [
    ("site-01", "Velachery Link Culvert North", "வேளச்சேரி இணைப்பு மதகு வடக்கு", "culvert", 12.9815, 80.2209, False, "GCC Ward 142 Office (Demo Permission #GCC-142-01)", 1800, 1200, 720, 960, 1140),
    ("site-02", "Taramani Canal Inlet Bridge", "தரமணி கால்வாய் நுழைவுப் பாலம்", "lake_inlet", 12.9862, 80.2414, False, "TN WRD Canal Sub-Division (Demo #WRD-02)", 2200, 1500, 900, 1200, 1420),
    ("site-03", "Gandhi Salai Subway Underpass", "காந்தி சாலை சுரங்கப்பாதை", "underpass", 12.9781, 80.2255, False, "GCC Bridges Dept (Demo #GCC-BR-03)", 2400, 1600, 500, 900, 1300),
    ("site-04", "Bharathi Nagar 3rd Cross Drain", "பாரதி நகர் 3வது குறுக்குத் தெரு வடிகால்", "street_drain", 12.9838, 80.2182, False, "GCC Ward 142 Office (Demo #GCC-142-04)", 1500, 950, 550, 760, 900),
    ("site-05", "Kaveri Apartments Side Culvert", "காவேரி அடுக்குமாடி பக்க மதகு", "culvert", 12.9894, 80.2321, True, "Kaveri RWA Private Property Consent #RWA-05", 1600, 1000, 600, 800, 950),
    ("site-06", "Perungudi Marsh Inlet Weir", "பெருங்குடி சதுப்பு நில நுழைவாயில்", "lake_inlet", 12.9718, 80.2398, False, "TN WRD Lake Restoration Cell (Demo #WRD-06)", 2100, 1450, 870, 1160, 1380),
    ("site-07", "Anna Main Road Box Drain", "அண்ணா பிரதான சாலை பெட்டி வடிகால்", "street_drain", 12.9799, 80.2143, False, "GCC Storm Water Drain Dept (Demo #SWD-07)", 1550, 1000, 600, 820, 960),
    ("site-08", "Sastri Nagar Feeder Drain", "சாஸ்திரி நகர் இணைப்பு வடிகால்", "street_drain", 12.9942, 80.2512, False, "GCC Ward 142 Office (Demo #GCC-142-08)", 1650, 1100, 660, 880, 1040),
    ("site-09", "Thiruvanmiyur Rail Underpass", "திருவான்மியூர் ரயில் சுரங்கப்பாதை", "underpass", 12.9881, 80.2571, False, "GCC / Southern Railway Joint NOC (Demo #SR-09)", 2500, 1700, 550, 1000, 1450),
    ("site-10", "Indira Nagar 2nd Avenue Drain", "இந்திரா நகர் 2வது அவென்யூ வடிகால்", "street_drain", 12.9921, 80.2465, True, "Indira Nagar RWA Private Wall Consent #RWA-10", 1450, 900, 540, 720, 860),
    ("site-11", "Pallikaranai East Outfall", "பள்ளிக்கரணை கிழக்கு வெளியேற்றம்", "lake_inlet", 12.9685, 80.2284, False, "TN WRD / Forest Dept Joint Pilot #WRD-11", 2300, 1600, 960, 1280, 1520),
    ("site-12", "Adyar Canal Market Culvert", "அடையாறு கால்வாய் சந்தை மதகு", "culvert", 12.9975, 80.2489, False, "GCC Ward 142 Office (Demo #GCC-142-12)", 1750, 1150, 690, 920, 1090),
]


def seed_demo_data(store: TimeSeriesStore, now: datetime | None = None, days: int = 45) -> None:
    """Populate 12 fictional sites with a monsoon season of telemetry if empty."""
    if store.count_sites() > 0:
        return

    ref_now = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    rng = random.Random(20261212)

    for idx, row in enumerate(DEMO_SITES, start=1):
        (
            site_id, name, name_ta, stype, lat, lon, is_priv, perm_ref,
            mh, depth, w_th, h_th, o_th
        ) = row
        dev_eui = f"0080E1150014{idx:04X}"
        store.upsert_site(
            {
                "site_id": site_id,
                "name": name,
                "name_ta": name_ta,
                "ward": "Ward 142 (Fictional Demo Zone)",
                "structure_type": stype,
                "exact_lat": lat,
                "exact_lon": lon,
                "is_private_property": is_priv,
                "hide_exact_location": is_priv,
                "owner_authority": perm_ref.split("(")[0].strip(),
                "permission_doc_ref": perm_ref,
                "installed_at": iso_utc(ref_now - timedelta(days=60)),
                "mounting_height_mm": mh,
                "drain_depth_mm": depth,
                "street_level_offset_mm": 80,
                "watch_threshold_mm": w_th,
                "high_threshold_mm": h_th,
                "overflow_threshold_mm": o_th,
                "calibration_offset_mm": round(rng.uniform(-8.0, 8.0), 1),
                "calibration_scale": 1.0,
                "calibration_uncertainty_mm": 12.0,
                "volunteer_owners": [f"Volunteer-{idx:02d}A", f"Volunteer-{idx:02d}B"],
                "known_limitations": (
                    "Ultrasonic 25 cm blind zone below sensor face; turbulent foam during peak inflow can scatter echoes."
                ),
                "is_demo": True,
            }
        )
        store.upsert_device(
            {
                "dev_eui": dev_eui,
                "site_id": site_id,
                "device_id": f"{APP_NAME.lower()}-node-{idx:02d}",
                "transport": "lorawan_in865" if idx != 10 else "wifi_mqtt",
                "hw_revision": "rev1.2-esp32s3-sx1262",
                "fw_version": "1.2.0",
                "last_f_cnt": 500 + idx * 10,
                "last_seen_at": iso_utc(ref_now - timedelta(minutes=8 if idx != 8 else 185)),
            }
        )

        # Generate 45 days of 3-hourly baseline + recent 24h 15-min storm curve
        base_mm = depth * 0.14
        storm_centers = [ref_now - timedelta(days=28), ref_now - timedelta(days=14), ref_now - timedelta(hours=3)]
        timestamps: list[datetime] = []
        t_cursor = ref_now - timedelta(days=days)
        while t_cursor < ref_now - timedelta(hours=12):
            timestamps.append(t_cursor)
            t_cursor += timedelta(hours=3)
        t_recent = ref_now - timedelta(hours=12)
        while t_recent <= ref_now:
            if idx == 8 and t_recent > ref_now - timedelta(hours=3):
                # Site 08 simulates an offline/no-data sensor during active rain!
                break
            timestamps.append(t_recent)
            t_recent += timedelta(minutes=15)

        prev_lvl = base_mm
        prev_ts = timestamps[0]
        site_readings = []
        for ts in timestamps:
            storm_contrib = 0.0
            rain_tips = 0
            for sc_idx, sc in enumerate(storm_centers):
                dt_h = (ts - sc).total_seconds() / 3600.0
                if -2.0 <= dt_h <= 14.0:
                    # Asymmetric storm hydrograph
                    shape = math.exp(-((dt_h - 1.5) ** 2) / (6.5 if dt_h < 1.5 else 24.0))
                    intensity = (0.72 if sc_idx < 2 else (0.98 if idx in (1, 3, 12) else 0.78))
                    storm_contrib = max(storm_contrib, depth * intensity * shape)
                    if -1.5 <= dt_h <= 3.5:
                        rain_tips = int(round(12 * shape * intensity))

            lvl = base_mm + storm_contrib + rng.uniform(-10, 10)
            qflag = "good"
            qbits = int(QualityFlag.VALID)
            conf = 0.94

            # Special realistic edge cases across the 12 demo sites:
            if idx == 7 and ts > ref_now - timedelta(hours=2):
                # Site 07: spider-web / debris stuck inside blind zone
                lvl = float(mh - 140)
                qflag = "stuck"
                qbits = int(QualityFlag.BLIND_ZONE | QualityFlag.STUCK_ECHO)
                conf = 0.18
            elif idx == 4 and ts > ref_now - timedelta(hours=1):
                # Site 04: noisy turbulent foam reading
                lvl += rng.choice([-180, 160, -140, 190])
                qflag = "noisy_foam"
                qbits = int(QualityFlag.VALID | QualityFlag.HIGH_VARIANCE_FOAM)
                conf = 0.55

            lvl = max(20.0, round(lvl, 1))
            dt_min = max(1.0, (ts - prev_ts).total_seconds() / 60.0)
            ror = round(((lvl - prev_lvl) / 10.0) / (dt_min / 10.0), 2)
            prev_lvl = lvl
            prev_ts = ts

            cap_pct = round((lvl / depth) * 100.0, 1)
            state = "normal"
            if lvl >= o_th:
                state = "overflow"
            elif lvl >= h_th:
                state = "high"
            elif lvl >= w_th:
                state = "watch"

            batt = 3340 - (40 if ts > ref_now - timedelta(hours=8) else 0) - (120 if idx == 11 else 0)
            site_readings.append(
                {
                    "ts": iso_utc(ts),
                    "site_id": site_id,
                    "dev_eui": dev_eui,
                    "raw_distance_mm": max(0, int(round(mh - lvl))),
                    "water_level_mm": lvl,
                    "capacity_pct": cap_pct,
                    "rate_of_rise_cm_per_10m": ror,
                    "time_to_overflow_min": round(((o_th - lvl) / 10.0) / (ror / 10.0), 1) if (ror > 0.8 and lvl < o_th and qflag == "good") else None,
                    "time_to_overflow_uncertainty_min": 12.0 if (ror > 0.8 and lvl < o_th and qflag == "good") else None,
                    "quality_flag": qflag,
                    "quality_bits": qbits,
                    "confidence": conf,
                    "level_state": state,
                    "battery_mv": batt,
                    "temp_c": round(27.5 + 2.5 * math.sin(ts.hour / 4.0), 1),
                    "rain_tips": rain_tips,
                    "alarm_bits": int(AlarmBit.RAIN_ACTIVE) if rain_tips > 0 else 0,
                    "rssi": -82 - idx,
                    "snr": round(8.5 - idx * 0.4, 1),
                    "delayed_replay": False,
                }
            )
        store.insert_readings_batch(site_readings)

        # Calibration, maintenance, events & sample alerts
        store.add_calibration_record(
            {
                "ts": iso_utc(ref_now - timedelta(days=10)),
                "site_id": site_id,
                "observer": f"Volunteer-{idx:02d}A (staff gauge check)",
                "manual_level_mm": 210.0,
                "sensor_level_mm": 214.0,
                "error_mm": 4.0,
                "mounting_height_mm": mh,
                "photo_ref": f"demo/calibration/{site_id}_staff_gauge.jpg",
                "notes": "Measured from bridge railing in daylight with 2 volunteers.",
            }
        )
        store.add_maintenance_log(
            {
                "ts": iso_utc(ref_now - timedelta(days=18)),
                "site_id": site_id,
                "performed_by": f"Volunteer-{idx:02d}A, Maintainer-01",
                "action_type": "pre_monsoon_inspection",
                "notes": "Cleaned ultrasonic face, replaced silica desiccant pack, verified cable glands.",
                "next_due_at": iso_utc(ref_now + timedelta(days=45)),
            }
        )

        if idx in (1, 3, 12):
            store.record_event(
                ref_now - timedelta(hours=2),
                site_id,
                "threshold_crossed",
                "watch",
                "high" if idx != 3 else "overflow",
                float(h_th + 60),
                86.0,
                5.4,
                {"demo": True},
            )
            store.save_alert(
                {
                    "alert_id": f"demo-alert-{site_id}",
                    "ts": iso_utc(ref_now - timedelta(minutes=35)),
                    "site_id": site_id,
                    "level_state": "high" if idx != 3 else "overflow",
                    "title_en": f"[{APP_NAME}] Community Sensor Advisory: {name}",
                    "title_ta": f"[{APP_NAME}] சமூக உணர்வி ஆலோசனை: {name_ta}",
                    "body_en": (
                        f"Community sensor advisory (not an official warning): {name} is at 88% of capacity "
                        "and rising ~5.4 cm per 10 min. Safety reminder: do not enter drains, open manholes, "
                        "or approach flooded streets. Official GCC Helpline: 1913 | TNSDMA: 1070."
                    ),
                    "body_ta": (
                        f"சமூக உணர்வி ஆலோசனை (அதிகாரப்பூர்வ எச்சரிக்கை அல்ல): {name_ta} கொள்ளளவில் 88% "
                        "எட்டியுள்ளது. பாதுகாப்பு: வடிகால்களில் இறங்காதீர்கள், ம্যানஹோல்களைத் திறக்காதீர்கள். "
                        "சென்னை மாநகராட்சி உதவி எண்: 1913 | மாநில அவசர எண்: 1070."
                    ),
                    "data_age_min": 5.0,
                    "requires_confirmation": False,
                    "acknowledged": idx == 1,
                }
            )
            if idx == 1:
                store.acknowledge_alert(f"demo-alert-{site_id}", site_id, "Volunteer-01A", "checked_safe_distance", "Observed from pavement.")
