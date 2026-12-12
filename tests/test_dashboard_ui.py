"""Tests for dashboard HTML/CSS/JS, Tamil & English translation parity, and UI APIs."""

from __future__ import annotations

import json
from pathlib import Path

from starlette.testclient import TestClient

from backend.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_translations_have_identical_keys_and_advisory_wording():
    en = json.loads((REPO_ROOT / "dashboard/i18n/en.json").read_text(encoding="utf-8"))
    ta = json.loads((REPO_ROOT / "dashboard/i18n/ta.json").read_text(encoding="utf-8"))
    assert set(en.keys()) == set(ta.keys())

    combined_en = " ".join(en.values()).lower()
    assert "not an official warning system" in combined_en
    assert "will flood" not in combined_en
    assert "safe" not in combined_en or "safe distance" in combined_en or "safety" in combined_en


def test_dashboard_served_and_volunteer_actions_work(tmp_path):
    app = create_app(db_path=str(tmp_path / "dash.db"), seed_demo=True)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/dashboard/app.js").status_code == 200
    assert client.get("/dashboard/styles.css").status_code == 200
    assert client.get("/dashboard/i18n/ta.json").status_code == 200

    alerts_res = client.get("/api/v1/alerts")
    assert alerts_res.status_code == 200
    alerts = alerts_res.json()["alerts"]
    assert len(alerts) >= 1

    # Sign in as volunteer
    login = client.post("/api/v1/auth/login", json={"username": "volunteer", "password": "neermattam-vol-dev"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Acknowledge an alert
    target_alert = alerts[0]
    ack_res = client.post(
        f"/api/v1/alerts/{target_alert['alert_id']}/ack",
        json={"site_id": target_alert["site_id"], "ack_type": "aware"},
        headers=headers,
    )
    assert ack_res.status_code == 200

    # Log maintenance
    maint_res = client.post(
        "/api/v1/sites/site-01/maintenance",
        json={"performed_by": "Volunteer-Test", "action_type": "cleaning_sensor_face", "notes": "Cleared cobwebs"},
        headers=headers,
    )
    assert maint_res.status_code == 200
    assert maint_res.json()["status"] == "logged"
