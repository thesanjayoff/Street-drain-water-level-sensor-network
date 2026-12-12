"""Tests for measurement calibration, rate-of-rise, time-to-overflow, and quality flags."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.app.payload.codec import AlarmBit, QualityFlag, SensorType, UplinkPayload
from backend.app.processing.measurement import MeasurementProcessor, summarize_site_health
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc


def _setup_site(tmp_path):
    store = TimeSeriesStore(tmp_path / "proc.db")
    site = {
        "site_id": "site-q",
        "name": "Quality Test Drain",
        "name_ta": "சோதனை வடிகால்",
        "ward": "Ward 142",
        "structure_type": "street_drain",
        "exact_lat": 13.0,
        "exact_lon": 80.22,
        "owner_authority": "GCC",
        "permission_doc_ref": "GCC-1",
        "installed_at": iso_utc(datetime(2026, 10, 1, tzinfo=timezone.utc)),
        "mounting_height_mm": 1800,
        "drain_depth_mm": 1200,
        "watch_threshold_mm": 720,
        "high_threshold_mm": 960,
        "overflow_threshold_mm": 1140,
        "calibration_offset_mm": 10.0,
        "calibration_scale": 1.0,
        "calibration_uncertainty_mm": 15.0,
    }
    store.upsert_site(site)
    device = {"dev_eui": "0080E11500090001", "site_id": "site-q", "device_id": "node-q"}
    store.upsert_device(device)
    return store, store.get_site("site-q"), store.get_device("0080E11500090001")


def test_steady_rising_gives_rate_and_time_to_overflow(tmp_path):
    store, site, device = _setup_site(tmp_path)
    proc = MeasurementProcessor(store)
    t0 = datetime(2026, 11, 14, 8, 0, tzinfo=timezone.utc)

    # Water rises steadily 50 mm every 10 minutes (5 cm / 10 min)
    last_reading = None
    for i in range(6):
        level = 500 + i * 50
        dist = 1800 - level + 10  # +10 because cal_offset=+10
        decoded = UplinkPayload(
            sensor_type=SensorType.ULTRASONIC,
            water_level_mm=level,
            raw_distance_mm=dist,
            quality_flags=QualityFlag.VALID,
            battery_mv=3350 - i * 5,
            temp_c=28.0,
            rain_tips=6,
        )
        r = proc.process_reading(site, device, decoded, t0 + timedelta(minutes=i * 10), rssi=-85, snr=7.0)
        store.insert_reading(r)
        last_reading = r

    assert last_reading["quality_flag"] == "good"
    assert last_reading["confidence"] >= 0.9
    assert last_reading["rate_of_rise_cm_per_10m"] == 5.0
    assert last_reading["time_to_overflow_min"] is not None
    assert last_reading["time_to_overflow_uncertainty_min"] is not None
    assert last_reading["level_state"] == "watch"

    health = summarize_site_health(store, "site-q", now=t0 + timedelta(minutes=55))
    assert health["status"] == "healthy"
    assert health["signal_health"] == "good"
    store.close()


def test_anomalies_flagged_and_never_shown_normal(tmp_path):
    store, site, device = _setup_site(tmp_path)
    proc = MeasurementProcessor(store)
    t0 = datetime(2026, 11, 14, 9, 0, tzinfo=timezone.utc)

    # Seed one valid baseline reading
    base = proc.process_reading(
        site,
        device,
        UplinkPayload(raw_distance_mm=1600, water_level_mm=200, quality_flags=QualityFlag.VALID),
        t0,
    )
    store.insert_reading(base)

    # 1. Impossible spike (> 500 mm in 10 min)
    spike = proc.process_reading(
        site,
        device,
        UplinkPayload(raw_distance_mm=800, water_level_mm=1000, quality_flags=QualityFlag.VALID),
        t0 + timedelta(minutes=10),
    )
    assert spike["quality_flag"] == "spike_suspect"
    assert spike["level_state"] == "suspect"
    assert spike["confidence"] < 0.4

    # 2. Blind zone
    blind = proc.process_reading(
        site,
        device,
        UplinkPayload(raw_distance_mm=150, water_level_mm=1650, quality_flags=QualityFlag.VALID),
        t0 + timedelta(minutes=20),
    )
    assert blind["quality_flag"] == "blind_zone"
    assert blind["level_state"] == "suspect"

    # 3. Foam / high variance noise
    foam = proc.process_reading(
        site,
        device,
        UplinkPayload(raw_distance_mm=1200, water_level_mm=600, quality_flags=QualityFlag.HIGH_VARIANCE_FOAM),
        t0 + timedelta(minutes=30),
    )
    assert foam["quality_flag"] == "noisy_foam"
    assert foam["time_to_overflow_min"] is None  # rough estimate suppressed for noisy data

    # 4. Out of range
    oor = proc.process_reading(
        site,
        device,
        UplinkPayload(raw_distance_mm=None, water_level_mm=None, quality_flags=QualityFlag.OUT_OF_RANGE),
        t0 + timedelta(minutes=40),
    )
    assert oor["quality_flag"] == "out_of_range"
    assert oor["level_state"] == "suspect"
    store.close()
