"""Tests for Open Data API (CSV/GeoJSON/JSON, rate limits) and flood-risk / civic handoff integrations."""

from __future__ import annotations

from starlette.testclient import TestClient

from backend.app.config import settings
from backend.app.main import create_app


def test_open_data_json_geojson_csv_and_docs(tmp_path):
    app = create_app(db_path=str(tmp_path / "open.db"), seed_demo=True)
    client = TestClient(app)

    r_docs = client.get("/api/v1/public/docs")
    assert r_docs.status_code == 200
    assert "CC BY 4.0" in r_docs.json()["license"]

    r_pub = client.get("/api/v1/public/sites")
    assert r_pub.status_code == 200
    assert r_pub.json()["count"] == 12
    assert r_pub.json()["advisory_only"] is True

    r_geo = client.get("/api/v1/public/sites.geojson")
    assert r_geo.status_code == 200
    geo = r_geo.json()
    assert geo["type"] == "FeatureCollection"
    assert len(geo["features"]) == 12

    r_csv = client.get("/api/v1/public/sites/site-01/readings.csv")
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "ts_utc,site_id,water_level_mm" in r_csv.text


def test_public_rate_limiter_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "public_rate_limit_per_min", 3)
    app = create_app(db_path=str(tmp_path / "rate.db"), seed_demo=True)
    client = TestClient(app)
    assert client.get("/api/v1/public/sites").status_code == 200
    assert client.get("/api/v1/public/sites").status_code == 200
    assert client.get("/api/v1/public/sites").status_code == 200
    assert client.get("/api/v1/public/sites").status_code == 429


def test_flood_risk_feed_and_human_in_the_loop_civic_draft(tmp_path):
    app = create_app(db_path=str(tmp_path / "int.db"), seed_demo=True)
    client = TestClient(app)

    r_feed = client.get("/api/v1/integrations/flood-risk-map/feed")
    assert r_feed.status_code == 200
    assert len(r_feed.json()["observations"]) == 12

    # Civic draft requires volunteer auth and never auto-submits
    assert client.get("/api/v1/sites/site-03/civic-report-draft").status_code == 401
    token = client.post("/api/v1/auth/login", json={"username": "volunteer", "password": "neermattam-vol-dev"}).json()["access_token"]
    r_draft = client.get("/api/v1/sites/site-03/civic-report-draft", headers={"Authorization": f"Bearer {token}"})
    assert r_draft.status_code == 200
    draft = r_draft.json()
    assert draft["auto_submitted"] is False
    assert draft["requires_human_review"] is True
    assert "dry pavement" in draft["safe_photo_instruction"].lower()

    r_ward = client.get("/api/v1/sites/site-03/ward-export", headers={"Authorization": f"Bearer {token}"})
    assert r_ward.status_code == 200
    assert r_ward.json()["auto_submitted"] is False
