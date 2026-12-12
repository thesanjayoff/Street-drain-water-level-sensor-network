"""Security & spoofing tests: RBAC, replay/spoof rejection, false-alert injection, suspension lock, PII non-leak, and backup/restore."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from starlette.testclient import TestClient

from backend.app.config import settings
from backend.app.main import create_app
from backend.app.payload.codec import AlarmBit, QualityFlag, SensorType, UplinkPayload, encode_uplink
from backend.app.storage.timeseries import iso_utc
from scripts.backup_restore_test import backup_and_verify
from simulator.sensor_sim import SimNodeConfig, build_chirpstack_envelope, sign_webhook_body


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_rbac_blocks_unauthenticated_and_underprivileged_actions(tmp_path):
    app = create_app(db_path=str(tmp_path / "rbac.db"), seed_demo=True)
    client = TestClient(app)

    # Unauthenticated admin/volunteer calls rejected with 401
    assert client.post("/api/v1/sites/site-01/suspend-alerts", json={"suspended": True}).status_code == 401
    assert client.post("/api/v1/sites/site-01/thresholds", json={"watch_threshold_mm": 600}).status_code == 401
    assert client.post("/api/v1/sites/site-01/maintenance", json={"notes": "x"}).status_code == 401

    viewer_h = _login(client, "viewer", "neermattam-viewer-dev")
    vol_h = _login(client, "volunteer", "neermattam-vol-dev")
    maint_h = _login(client, "maintainer", "neermattam-maint-dev")
    admin_h = _login(client, "admin", "neermattam-admin-dev")

    # Viewer cannot ack or suspend
    assert client.post("/api/v1/alerts/demo-alert-site-01/ack", json={"site_id": "site-01"}, headers=viewer_h).status_code == 403
    # Volunteer cannot suspend alerts or change thresholds
    assert client.post("/api/v1/sites/site-01/suspend-alerts", json={"suspended": True}, headers=vol_h).status_code == 403
    assert client.post("/api/v1/sites/site-01/thresholds", json={"watch_threshold_mm": 600}, headers=vol_h).status_code == 403
    # Maintainer can suspend alerts, cannot change thresholds (admin only)
    assert client.post("/api/v1/sites/site-01/suspend-alerts", json={"suspended": True, "reason": "storm check"}, headers=maint_h).status_code == 200
    assert client.post("/api/v1/sites/site-01/thresholds", json={"watch_threshold_mm": 600}, headers=maint_h).status_code == 403
    # Admin can update thresholds and audit log captures it
    r_th = client.post(
        "/api/v1/sites/site-01/thresholds",
        json={"watch_threshold_mm": 700, "high_threshold_mm": 950, "overflow_threshold_mm": 1150},
        headers=admin_h,
    )
    assert r_th.status_code == 200
    audits = app.state.store.list_audit_logs()
    assert any(a["action"] == "update_thresholds" and a["actor"] == "admin" for a in audits)


def test_spoof_replay_cross_site_tamper_and_suspension_lock(tmp_path):
    app = create_app(db_path=str(tmp_path / "sec.db"), seed_demo=False)
    store = app.state.store
    t0 = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    # Create 3 sites in the same ward
    for i in range(1, 4):
        sid = f"site-w{i}"
        store.upsert_site(
            {
                "site_id": sid,
                "name": f"Ward Site {i}",
                "name_ta": f"தளம் {i}",
                "ward": "Ward-Sec",
                "structure_type": "street_drain",
                "exact_lat": 13.001234,
                "exact_lon": 80.221234,
                "is_private_property": i == 1,
                "hide_exact_location": i == 1,
                "owner_authority": "GCC",
                "permission_doc_ref": "DOC",
                "installed_at": iso_utc(t0),
                "mounting_height_mm": 1800,
                "drain_depth_mm": 1200,
                "watch_threshold_mm": 720,
                "high_threshold_mm": 960,
                "overflow_threshold_mm": 1140,
                "volunteer_owners": ["secret-volunteer-alias-phone-99999"],
            }
        )
        store.upsert_device({"dev_eui": f"0080E1150000000{i}", "site_id": sid, "device_id": f"n-{i}", "last_f_cnt": 50})
        if i > 1:
            store.insert_reading(
                {
                    "ts": iso_utc(t0),
                    "site_id": sid,
                    "dev_eui": f"0080E1150000000{i}",
                    "raw_distance_mm": 1650,
                    "water_level_mm": 150.0,
                    "capacity_pct": 12.5,
                    "quality_flag": "good",
                    "confidence": 0.95,
                    "level_state": "normal",
                    "rain_tips": 0,
                }
            )

    client = TestClient(app)

    # 1. Forged signature injection attempt
    raw = encode_uplink(UplinkPayload(water_level_mm=1180, raw_distance_mm=620, quality_flags=QualityFlag.VALID, rain_tips=0))
    env = build_chirpstack_envelope("0080E11500000001", "n-1", 55, 1, raw, t0)
    body = json.dumps(env).encode("utf-8")
    assert client.post("/api/v1/ingest/chirpstack", content=body, headers={"X-Neermattam-Signature": "deadbeef"}).status_code == 401

    # 2. Cross-site zero-rain overflow mismatch flagged suspect -> requires confirmation
    sig = sign_webhook_body(body, settings.ingest_secret)
    r_tamper = client.post("/api/v1/ingest/chirpstack", content=body, headers={"X-Neermattam-Signature": sig})
    assert r_tamper.status_code == 200
    latest = store.get_latest_reading("site-w1")
    assert latest["quality_flag"] == "suspect"
    assert latest["confidence"] <= 0.45

    # 3. Replay old f_cnt=10 (< last_f_cnt=50) flagged as spoof_flagged
    env_replay = build_chirpstack_envelope("0080E11500000001", "n-1", 10, 1, raw, t0)
    b_rep = json.dumps(env_replay).encode("utf-8")
    r_rep = client.post("/api/v1/ingest/chirpstack", content=b_rep, headers={"X-Neermattam-Signature": sign_webhook_body(b_rep, settings.ingest_secret)})
    assert r_rep.status_code == 200
    assert r_rep.json()["spoof_flagged"] is True

    # 4. Public API never leaks volunteer PII or exact hidden coordinates
    pub_sites = client.get("/api/v1/sites").json()["sites"]
    pub_text = json.dumps(pub_sites)
    assert "secret-volunteer-alias-phone-99999" not in pub_text
    assert "volunteer_owners" not in pub_text
    priv_site = [s for s in pub_sites if s["site_id"] == "site-w1"][0]
    assert priv_site["location_generalized"] is True
    assert priv_site["lat"] == round(13.001234, settings.privacy_coord_decimals)

    # 5. Suspend alerts stays suspended across subsequent overflow uplinks
    maint_h = _login(client, "maintainer", "neermattam-maint-dev")
    assert client.post("/api/v1/sites/site-w1/suspend-alerts", json={"suspended": True, "reason": "tamper test"}, headers=maint_h).status_code == 200
    raw_rain = encode_uplink(UplinkPayload(water_level_mm=1180, raw_distance_mm=620, quality_flags=QualityFlag.VALID, rain_tips=20))
    env2 = build_chirpstack_envelope("0080E11500000001", "n-1", 60, 1, raw_rain, t0 + timedelta(minutes=45))
    b2 = json.dumps(env2).encode("utf-8")
    client.post("/api/v1/ingest/chirpstack", content=b2, headers={"X-Neermattam-Signature": sign_webhook_body(b2, settings.ingest_secret)})
    alerts = store.list_alerts("site-w1")
    assert alerts[0]["suppressed_reason"] == "site_alerts_suspended"


def test_backup_and_verified_restore(tmp_path):
    app = create_app(db_path=str(tmp_path / "live.db"), seed_demo=True)
    app.state.store.close()
    backup_file = backup_and_verify(tmp_path / "live.db", tmp_path / "backups")
    assert backup_file.exists()
