"""Tests for the Neermattam alert engine: cooldowns, escalation, suspension, confirmation hold, watchdog, and digests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.app.alerts.channels import ChannelDispatcher
from backend.app.alerts.engine import AlertEngine
from backend.app.main import create_app
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc


def _make_site(store: TimeSeriesStore, suspended: bool = False) -> dict:
    store.upsert_site(
        {
            "site_id": "site-a",
            "name": "Alert Test Drain",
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
            "alerts_suspended": suspended,
        }
    )
    return store.get_site("site-a")


def test_alert_cooldown_escalation_and_advisory_wording(tmp_path):
    store = TimeSeriesStore(tmp_path / "alert.db")
    site = _make_site(store)
    disp = ChannelDispatcher(dry_run=True)
    engine = AlertEngine(store, disp)
    t0 = datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc)

    # 1. Watch reading triggers bilingual advisory alert
    a1 = engine.evaluate_reading(
        site,
        {
            "ts": iso_utc(t0),
            "water_level_mm": 780,
            "capacity_pct": 65.0,
            "rate_of_rise_cm_per_10m": 4.2,
            "quality_flag": "good",
            "confidence": 0.95,
            "level_state": "watch",
        },
        now=t0,
    )
    assert a1 is not None
    assert "not an official warning" in a1["body_en"].lower()
    assert "do not approach flooded streets" in a1["body_en"].lower()
    assert "1913" in a1["body_en"]
    assert "will flood" not in a1["body_en"].lower()

    # 2. Same level 5 minutes later suppressed by cooldown
    a2 = engine.evaluate_reading(
        site,
        {
            "ts": iso_utc(t0 + timedelta(minutes=5)),
            "water_level_mm": 800,
            "capacity_pct": 66.7,
            "rate_of_rise_cm_per_10m": 4.0,
            "quality_flag": "good",
            "confidence": 0.95,
            "level_state": "watch",
        },
        now=t0 + timedelta(minutes=5),
    )
    assert a2 is None

    # 3. Escalation to HIGH within cooldown DOES fire immediately
    a3 = engine.evaluate_reading(
        site,
        {
            "ts": iso_utc(t0 + timedelta(minutes=10)),
            "water_level_mm": 1000,
            "capacity_pct": 83.3,
            "rate_of_rise_cm_per_10m": 6.0,
            "quality_flag": "good",
            "confidence": 0.95,
            "level_state": "high",
        },
        now=t0 + timedelta(minutes=10),
    )
    assert a3 is not None
    assert a3["level_state"] == "high"
    store.close()


def test_suspension_and_confirmation_hold_and_sms_opt_in(tmp_path):
    store = TimeSeriesStore(tmp_path / "hold.db")
    site = _make_site(store, suspended=False)
    disp = ChannelDispatcher(dry_run=True)
    engine = AlertEngine(store, disp)
    t0 = datetime(2026, 11, 14, 11, 0, tzinfo=timezone.utc)

    # Suspicious/noisy reading held pending volunteer confirmation
    held = engine.evaluate_reading(
        site,
        {
            "ts": iso_utc(t0),
            "water_level_mm": 1160,
            "capacity_pct": 96.7,
            "rate_of_rise_cm_per_10m": 8.0,
            "quality_flag": "noisy_foam",
            "confidence": 0.55,
            "level_state": "overflow",
        },
        now=t0,
    )
    assert held["requires_confirmation"] is True
    assert held["suppressed_reason"] == "held_pending_volunteer_confirmation"
    # Public broadcast (web_push) must not have happened yet
    assert not any(r.channel == "web_push" for r in disp.sent_log)

    # Confirm and release
    rel = engine.confirm_and_release_alert(held["alert_id"], "Volunteer-01A")
    assert rel["released"] is True
    assert any(r.channel == "web_push" for r in disp.sent_log)

    # Suspend site alerts -> stays suppressed
    store.set_site_alerts_suspended("site-a", True, "Maintainer-1", "maintainer", "Sensor damaged")
    site_susp = store.get_site("site-a")
    prev_push_count = sum(1 for r in disp.sent_log if r.channel == "web_push")
    a_susp = engine.evaluate_reading(
        site_susp,
        {
            "ts": iso_utc(t0 + timedelta(hours=2)),
            "water_level_mm": 1190,
            "capacity_pct": 99.0,
            "rate_of_rise_cm_per_10m": 5.0,
            "quality_flag": "good",
            "confidence": 0.95,
            "level_state": "overflow",
        },
        now=t0 + timedelta(hours=2),
    )
    assert a_susp["suppressed_reason"] == "site_alerts_suspended"
    assert sum(1 for r in disp.sent_log if r.channel == "web_push") == prev_push_count

    # SMS / WhatsApp are off by default
    sms_rec = disp.send_sms("vol-1", "test", opt_in=True)
    wa_rec = disp.send_whatsapp("vol-1", "test", opt_in=True)
    assert sms_rec.status == "blocked_disabled_or_no_opt_in"
    assert wa_rec.status == "blocked_disabled_or_no_opt_in"
    store.close()


def test_watchdog_no_data_and_digest(tmp_path):
    app = create_app(db_path=str(tmp_path / "wdg.db"), seed_demo=True)
    engine: AlertEngine = app.state.alert_engine
    generated = engine.evaluate_watchdog(rain_active_nearby=True)
    # site-08 in demo seed is stale (> 180 min old)
    assert any(a["site_id"] == "site-08" and a["level_state"] == "no_data" for a in generated)
    assert all("NO DATA" in a["body_en"] and "all clear" not in a["body_en"].lower() for a in generated)

    digest = engine.build_digest(hours=24)
    assert len(digest["sites"]) == 12
    assert "not an official warning" in digest["advisory_note"].lower()
