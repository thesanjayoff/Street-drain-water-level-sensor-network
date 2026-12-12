"""Neermattam ASGI backend application."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from backend.app.config import (
    APP_NAME,
    APP_NAME_TA,
    APP_TAGLINE_EN,
    APP_TAGLINE_TA,
    EMERGENCY_NUMBERS_VERIFIED_DATE,
    OFFICIAL_PORTALS,
    OPEN_DATA_LICENSE,
    OPEN_DATA_LICENSE_URL,
    VERIFIED_EMERGENCY_NUMBERS,
    settings,
)
from backend.app.ingest.service import IngestionService, verify_ingest_signature
from backend.app.processing.measurement import MeasurementProcessor, summarize_site_health
from backend.app.seed.demo_data import seed_demo_data
from backend.app.storage.timeseries import TimeSeriesStore, parse_iso


def build_site_summary(store: TimeSeriesStore, site: dict[str, Any], include_exact: bool = False, now: datetime | None = None) -> dict[str, Any]:
    ref_now = now or datetime.now(timezone.utc)
    latest = store.get_latest_reading(site["site_id"])
    data_age_min: float | None = None
    is_stale = True
    if latest:
        data_age_min = round(max(0.0, (ref_now - parse_iso(latest["ts"])).total_seconds() / 60.0), 1)
        is_stale = data_age_min > settings.stale_after_minutes

    hide_exact = bool(site.get("hide_exact_location")) or bool(site.get("is_private_property"))
    lat = site["exact_lat"] if (include_exact or not hide_exact) else site["public_lat"]
    lon = site["exact_lon"] if (include_exact or not hide_exact) else site["public_lon"]

    # Never present a reassuring state for stale or low-quality readings
    effective_state = "no_data"
    if latest and not is_stale:
        if latest["quality_flag"] in ("stuck", "spoof_suspect", "out_of_range", "blind_zone", "hardware_fault", "spike_suspect"):
            effective_state = "suspect"
        else:
            effective_state = latest["level_state"]

    health_summary = summarize_site_health(store, site["site_id"], now=ref_now)

    return {
        "site_id": site["site_id"],
        "name": site["name"],
        "name_ta": site["name_ta"],
        "ward": site["ward"],
        "structure_type": site["structure_type"],
        "lat": lat,
        "lon": lon,
        "location_generalized": hide_exact and not include_exact,
        "owner_authority": site["owner_authority"],
        "permission_doc_ref": site["permission_doc_ref"],
        "mounting_height_mm": site["mounting_height_mm"],
        "drain_depth_mm": site["drain_depth_mm"],
        "thresholds_mm": {
            "watch": site["watch_threshold_mm"],
            "high": site["high_threshold_mm"],
            "overflow": site["overflow_threshold_mm"],
        },
        "calibration": {
            "offset_mm": site["calibration_offset_mm"],
            "scale": site["calibration_scale"],
            "uncertainty_mm": site["calibration_uncertainty_mm"],
        },
        "alerts_suspended": bool(site["alerts_suspended"]),
        "known_limitations": site["known_limitations"],
        "is_demo": bool(site["is_demo"]),
        "effective_state": effective_state,
        "data_age_min": data_age_min,
        "is_stale": is_stale,
        "health": health_summary,
        "latest": latest,
    }


def create_app(db_path: str | None = None, seed_demo: bool | None = None) -> Starlette:
    store = TimeSeriesStore(db_path or settings.db_path)
    processor = MeasurementProcessor(store)
    ingest_service = IngestionService(store, processor=processor)

    should_seed = settings.seed_demo_on_startup if seed_demo is None else seed_demo
    if should_seed:
        seed_demo_data(store)

    @asynccontextmanager
    async def lifespan(app: Starlette):
        yield
        store.close()

    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "app_name": APP_NAME, "sites": store.count_sites()})

    async def get_config(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "app_name": APP_NAME,
                "app_name_ta": APP_NAME_TA,
                "tagline_en": APP_TAGLINE_EN,
                "tagline_ta": APP_TAGLINE_TA,
                "advisory_only": True,
                "no_ads_no_tracking": settings.no_ads_no_tracking,
                "stale_after_minutes": settings.stale_after_minutes,
                "license": OPEN_DATA_LICENSE,
                "license_url": OPEN_DATA_LICENSE_URL,
                "emergency_numbers_verified_date": EMERGENCY_NUMBERS_VERIFIED_DATE,
                "emergency_numbers": [
                    {
                        "label_en": n.label_en,
                        "label_ta": n.label_ta,
                        "number": n.number,
                        "source": n.source,
                        "verified_date": n.verified_date,
                    }
                    for n in VERIFIED_EMERGENCY_NUMBERS
                ],
                "official_portals": list(OFFICIAL_PORTALS),
            }
        )

    async def ingest_endpoint(request: Request) -> JSONResponse:
        source = request.path_params.get("source", "auto")
        body = await request.body()
        sig = request.headers.get("X-Neermattam-Signature")
        if not verify_ingest_signature(body, sig):
            return JSONResponse({"error": "Invalid ingest signature"}, status_code=401)
        try:
            envelope = json.loads(body.decode("utf-8"))
        except Exception:
            return JSONResponse({"error": "Invalid JSON"}, status_code=400)
        res = ingest_service.ingest_envelope(envelope, source_hint=source)
        status_code = 200 if res.accepted else (403 if "blocked" in res.status else 400)
        return JSONResponse(
            {
                "accepted": res.accepted,
                "status": res.status,
                "site_id": res.site_id,
                "dev_eui": res.dev_eui,
                "reading_ts": res.reading_ts,
                "duplicate": res.duplicate,
                "spoof_flagged": res.spoof_flagged,
                "reason": res.reason,
            },
            status_code=status_code,
        )

    async def list_sites_api(request: Request) -> JSONResponse:
        sites = [build_site_summary(store, s) for s in store.list_sites()]
        return JSONResponse({"app_name": APP_NAME, "count": len(sites), "sites": sites})

    async def get_site_detail(request: Request) -> JSONResponse:
        site_id = request.path_params["site_id"]
        site = store.get_site(site_id)
        if not site:
            return JSONResponse({"error": "Site not found"}, status_code=404)
        summary = build_site_summary(store, site)
        readings = store.get_recent_readings(site_id, limit=96)
        hourly = store.get_hourly_readings(site_id, limit=168)
        calibrations = store.list_calibrations(site_id)
        maintenance = store.list_maintenance_logs(site_id)
        events = store.list_events(site_id, limit=25)
        alerts = store.list_alerts(site_id, limit=20)
        return JSONResponse(
            {
                "site": summary,
                "readings": readings,
                "hourly": hourly,
                "calibrations": calibrations,
                "maintenance": maintenance,
                "events": events,
                "alerts": alerts,
            }
        )

    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/api/v1/config", get_config, methods=["GET"]),
        Route("/api/v1/ingest/{source}", ingest_endpoint, methods=["POST"]),
        Route("/api/v1/sites", list_sites_api, methods=["GET"]),
        Route("/api/v1/sites/{site_id}", get_site_detail, methods=["GET"]),
    ]

    app = Starlette(routes=routes, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
    app.state.store = store
    app.state.ingest_service = ingest_service
    return app


app = create_app()
