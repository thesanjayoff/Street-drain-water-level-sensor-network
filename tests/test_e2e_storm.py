"""Simulator-driven End-to-End Storm Test across the entire Neermattam stack."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from starlette.testclient import TestClient

from backend.app.config import settings
from backend.app.main import create_app
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc
from evaluation.evaluate_pilot import compute_alert_quality, evaluate_pilot_summary
from simulator.sensor_sim import SimNodeConfig, sign_webhook_body, simulate_scenario


def test_full_storm_end_to_end_pipeline(tmp_path):
    app = create_app(db_path=str(tmp_path / "e2e.db"), seed_demo=False)
    store: TimeSeriesStore = app.state.store
    t0 = (datetime.now(timezone.utc) - timedelta(hours=3, minutes=20)).replace(second=0, microsecond=0)

    # Register 3 sites: storm site, stuck/blocked site, offline site
    sites_cfg = [
        ("site-storm", "0080E11500AA0001", "Link Culvert Storm", "இணைப்பு மதகு", False),
        ("site-stuck", "0080E11500AA0002", "Blocked Side Drain", "அடைபட்ட வடிகால்", False),
        ("site-silent", "0080E11500AA0003", "Silent Underpass", "தொடர்பில்லா சுரங்கப்பாதை", False),
    ]
    for sid, eui, name, name_ta, susp in sites_cfg:
        store.upsert_site(
            {
                "site_id": sid,
                "name": name,
                "name_ta": name_ta,
                "ward": "Ward 142 Pilot",
                "structure_type": "culvert",
                "exact_lat": 12.982,
                "exact_lon": 80.222,
                "owner_authority": "GCC Ward 142",
                "permission_doc_ref": f"GCC-PILOT-{sid}",
                "installed_at": iso_utc(t0 - timedelta(days=10)),
                "mounting_height_mm": 1800,
                "drain_depth_mm": 1200,
                "watch_threshold_mm": 720,
                "high_threshold_mm": 960,
                "overflow_threshold_mm": 1140,
                "alerts_suspended": susp,
            }
        )
        store.upsert_device({"dev_eui": eui, "site_id": sid, "device_id": f"node-{sid}"})

    client = TestClient(app)

    # 1. Stream a cloudburst storm into site-storm via ChirpStack webhooks
    storm_node = SimNodeConfig(dev_eui="0080E11500AA0001", device_id="node-site-storm", site_id="site-storm")
    storm_msgs = simulate_scenario(storm_node, "storm_cloudburst", start_time=t0, steps=20, step_minutes=10, transport="chirpstack_webhook", start_f_cnt=1)
    for msg in storm_msgs:
        body = json.dumps(msg.envelope).encode("utf-8")
        sig = sign_webhook_body(body, settings.ingest_secret)
        r = client.post("/api/v1/ingest/chirpstack", content=body, headers={"X-Neermattam-Signature": sig})
        assert r.status_code == 200

    # 2. Stream blocked/stuck sensor readings into site-stuck via MQTT (recent up to now)
    stuck_node = SimNodeConfig(dev_eui="0080E11500AA0002", device_id="node-site-stuck", site_id="site-stuck")
    stuck_msgs = simulate_scenario(stuck_node, "blocked_stuck", start_time=datetime.now(timezone.utc) - timedelta(minutes=70), steps=8, step_minutes=10, transport="mqtt_json", start_f_cnt=1)
    for msg in stuck_msgs:
        body = json.dumps(msg.envelope).encode("utf-8")
        sig = sign_webhook_body(body, settings.ingest_secret)
        r = client.post("/api/v1/ingest/mqtt", content=body, headers={"X-Neermattam-Signature": sig})
        assert r.status_code == 200

    # 3. Verify bilingual alerts generated for site-storm with advisory & safety wording
    storm_alerts = store.list_alerts("site-storm", limit=50)
    assert len(storm_alerts) >= 2
    assert any(a["level_state"] == "watch" for a in storm_alerts)
    assert any(a["level_state"] in ("high", "overflow") for a in storm_alerts)
    assert all("not an official warning" in a["body_en"].lower() for a in storm_alerts)
    assert all("வடிகால்களில் இறங்காதீர்கள்" in a["body_ta"] for a in storm_alerts)

    # 4. Run maintainer watchdog -> site-silent must emit NO DATA alert (never 'all clear')
    maint_token = client.post("/api/v1/auth/login", json={"username": "maintainer", "password": "neermattam-maint-dev"}).json()["access_token"]
    r_wdg = client.post("/api/v1/alerts/watchdog?rain=true", headers={"Authorization": f"Bearer {maint_token}"})
    assert r_wdg.status_code == 200
    wdg_alerts = r_wdg.json()["alerts"]
    assert any(a["site_id"] == "site-silent" and a["level_state"] == "no_data" for a in wdg_alerts)

    # 5. Verify public map GeoJSON shows site-stuck as suspect and site-silent as no_data
    geo = client.get("/api/v1/public/sites.geojson").json()
    props_by_id = {f["properties"]["site_id"]: f["properties"] for f in geo["features"]}
    assert props_by_id["site-stuck"]["effective_state"] == "suspect"
    assert props_by_id["site-silent"]["effective_state"] == "no_data"

    # 6. Verify civic report draft & open CSV export & pilot evaluation metrics
    vol_token = client.post("/api/v1/auth/login", json={"username": "volunteer", "password": "neermattam-vol-dev"}).json()["access_token"]
    draft = client.get("/api/v1/sites/site-stuck/civic-report-draft", headers={"Authorization": f"Bearer {vol_token}"}).json()
    assert draft["auto_submitted"] is False
    assert draft["detected_pattern"] == "suspected_sensor_or_debris_blockage"

    csv_resp = client.get("/api/v1/public/sites/site-storm/readings.csv")
    assert csv_resp.status_code == 200
    assert len(csv_resp.text.splitlines()) >= 15

    # Pilot evaluation summary
    eval_summary = evaluate_pilot_summary(store)
    assert eval_summary["site_count"] == 3
    overflow_readings = [r["ts"] for r in store.get_recent_readings("site-storm", limit=50) if r["level_state"] == "overflow"]
    aq = compute_alert_quality(overflow_readings[:1], storm_alerts)
    assert aq["events"] == 1
    assert aq["missed"] == 0
