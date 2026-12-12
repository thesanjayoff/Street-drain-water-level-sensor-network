"""Tests for calibration math, drift detection, rain-to-level analytics, and Open-Meteo context."""

from __future__ import annotations

from starlette.testclient import TestClient

from backend.app.analytics.rain_and_calibration import (
    compute_calibration_fit,
    compute_site_analytics,
    submit_calibration_observation,
)
from backend.app.config import settings
from backend.app.main import create_app


def test_calibration_fit_and_drift_detection(tmp_path):
    app = create_app(db_path=str(tmp_path / "cal.db"), seed_demo=True)
    store = app.state.store

    # Submit 3 readings with ~+40 mm systematic sensor bias
    for manual, sensor in [(200, 240), (350, 392), (500, 538)]:
        res = submit_calibration_observation(
            store,
            "site-01",
            observer="Volunteer-01A",
            manual_level_mm=manual,
            sensor_level_mm=sensor,
            mounting_height_mm=1800,
            photo_ref="staff-gauge-1.jpg",
        )
    assert res["fit"]["drift_detected"] is True
    assert res["fit"]["recommended_offset_mm"] < -25.0

    # Maintenance drift attention should be logged
    logs = store.list_maintenance_logs("site-01")
    assert any(l["action_type"] == "drift_attention_needed" for l in logs)

    # Apply offset and confirm audit entry
    submit_calibration_observation(
        store,
        "site-01",
        observer="Maintainer-01",
        manual_level_mm=400,
        sensor_level_mm=440,
        mounting_height_mm=1800,
        apply_offset=True,
    )
    audits = store.list_audit_logs()
    assert any(a["action"] == "apply_calibration" for a in audits)


def test_site_analytics_and_open_meteo_attribution(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "enable_open_meteo", False)
    app = create_app(db_path=str(tmp_path / "ana.db"), seed_demo=True)
    client = TestClient(app)

    r_ana = client.get("/api/v1/sites/site-01/analytics")
    assert r_ana.status_code == 200
    data = r_ana.json()
    assert data["readings_analyzed"] > 100
    assert data["rise_cm_per_mm_rain"] is not None
    assert data["drain_down_cm_per_hour"] is not None

    r_cmp = client.get("/api/v1/analytics/compare")
    assert r_cmp.status_code == 200
    assert len(r_cmp.json()["sites"]) == 12

    r_rain = client.get("/api/v1/sites/site-01/rain-context")
    assert r_rain.status_code == 200
    assert r_rain.json()["attribution"]["license"] == "CC BY 4.0"
