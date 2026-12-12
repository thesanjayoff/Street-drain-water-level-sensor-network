"""Tests for LoRaWAN/MQTT ingestion, time-series storage, deduplication, and demo seed."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from backend.app.config import settings
from backend.app.main import create_app
from backend.app.seed.demo_data import seed_demo_data
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc
from simulator.sensor_sim import SimNodeConfig, sign_webhook_body, simulate_scenario


def test_demo_seed_creates_12_sites_and_rollups(tmp_path):
    db = tmp_path / "demo.db"
    store = TimeSeriesStore(db)
    seed_demo_data(store)
    sites = store.list_sites()
    assert len(sites) == 12

    # Private property sites must generalize public coordinates
    priv = [s for s in sites if s["is_private_property"]]
    assert len(priv) >= 2
    for s in priv:
        assert s["public_lat"] == round(s["exact_lat"], settings.privacy_coord_decimals)
        assert s["public_lon"] == round(s["exact_lon"], settings.privacy_coord_decimals)

    readings = store.get_recent_readings("site-01", limit=500)
    assert len(readings) > 200
    hourly = store.get_hourly_readings("site-01", limit=500)
    assert len(hourly) > 50
    store.close()


def test_audit_log_is_immutable(tmp_path):
    store = TimeSeriesStore(tmp_path / "audit.db")
    store.append_audit("admin-1", "admin", "update_threshold", "site-01", {"watch_mm": 750})
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        store._conn.execute("UPDATE audit_log SET actor = 'attacker'")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        store._conn.execute("DELETE FROM audit_log")
    store.close()


def test_ingestion_chirpstack_tts_mqtt_dedup_delayed_and_spoof(tmp_path):
    app = create_app(db_path=str(tmp_path / "ingest.db"), seed_demo=False)
    store: TimeSeriesStore = app.state.store
    store.upsert_site(
        {
            "site_id": "site-test",
            "name": "Test Culvert",
            "name_ta": "சோதனை மதகு",
            "ward": "Ward 1",
            "structure_type": "culvert",
            "exact_lat": 13.00111,
            "exact_lon": 80.22111,
            "owner_authority": "Ward Office",
            "permission_doc_ref": "DOC-1",
            "installed_at": iso_utc(datetime(2026, 10, 1, tzinfo=timezone.utc)),
            "mounting_height_mm": 1800,
            "drain_depth_mm": 1200,
            "watch_threshold_mm": 720,
            "high_threshold_mm": 960,
            "overflow_threshold_mm": 1140,
        }
    )
    store.upsert_device({"dev_eui": "0080E11500010001", "site_id": "site-test", "device_id": "node-1"})

    client = TestClient(app)
    node = SimNodeConfig(dev_eui="0080E11500010001", device_id="node-1", site_id="site-test")

    # 1. Unsigned request rejected
    dup_msgs = simulate_scenario(node, "multi_gateway_duplicate", steps=4, transport="chirpstack_webhook", start_f_cnt=10)
    r_unauth = client.post("/api/v1/ingest/chirpstack", json=dup_msgs[0].envelope)
    assert r_unauth.status_code == 401

    # 2. Signed multi-gateway duplicate deduplicated
    statuses = []
    for m in dup_msgs:
        body = json.dumps(m.envelope).encode("utf-8")
        sig = sign_webhook_body(body, settings.ingest_secret)
        resp = client.post("/api/v1/ingest/chirpstack", content=body, headers={"X-Neermattam-Signature": sig})
        assert resp.status_code == 200
        statuses.append(resp.json()["status"])
    assert "deduplicated" in statuses

    # 3. Unknown device blocked
    unknown = SimNodeConfig(dev_eui="DEADBEEF00000001", device_id="rogue", site_id="site-test")
    u_msg = simulate_scenario(unknown, "normal", steps=1, transport="tts_webhook")[0]
    body = json.dumps(u_msg.envelope).encode("utf-8")
    sig = sign_webhook_body(body, settings.ingest_secret)
    r_unk = client.post("/api/v1/ingest/tts", content=body, headers={"X-Neermattam-Signature": sig})
    assert r_unk.status_code == 403
    assert r_unk.json()["status"] == "unknown_device_blocked"

    # 4. Delayed buffered replay shifts reading timestamp earlier
    delayed_msgs = simulate_scenario(node, "packet_loss_delayed", steps=10, transport="mqtt_json", start_f_cnt=50)
    for m in delayed_msgs:
        body = json.dumps(m.envelope).encode("utf-8")
        sig = sign_webhook_body(body, settings.ingest_secret)
        resp = client.post("/api/v1/ingest/mqtt", content=body, headers={"X-Neermattam-Signature": sig})
        assert resp.status_code == 200
    all_readings = store.get_recent_readings("site-test", limit=50)
    assert any(r["delayed_replay"] == 1 for r in all_readings)

    # 5. Frame counter rollback flagged as spoof_flagged
    spoof_msg = simulate_scenario(node, "spoofed_device", steps=1, transport="chirpstack_webhook", start_f_cnt=10)[0]
    body = json.dumps(spoof_msg.envelope).encode("utf-8")
    sig = sign_webhook_body(body, settings.ingest_secret)
    r_spoof = client.post("/api/v1/ingest/chirpstack", content=body, headers={"X-Neermattam-Signature": sig})
    assert r_spoof.status_code == 200
    assert r_spoof.json()["spoof_flagged"] is True


def test_sites_api_with_demo_data(tmp_path):
    app = create_app(db_path=str(tmp_path / "api.db"), seed_demo=True)
    client = TestClient(app)
    r_cfg = client.get("/api/v1/config")
    assert r_cfg.status_code == 200
    assert r_cfg.json()["advisory_only"] is True
    assert len(r_cfg.json()["emergency_numbers"]) >= 5

    r_sites = client.get("/api/v1/sites")
    assert r_sites.status_code == 200
    assert r_sites.json()["count"] == 12

    r_detail = client.get("/api/v1/sites/site-01")
    assert r_detail.status_code == 200
    assert len(r_detail.json()["readings"]) > 0
