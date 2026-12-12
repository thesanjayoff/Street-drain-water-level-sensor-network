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
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from backend.app.alerts.engine import AlertEngine
from backend.app.analytics.rain_and_calibration import (
    compute_site_analytics,
    fetch_open_meteo_context,
    submit_calibration_observation,
)
from backend.app.api.open_data import (
    build_public_geojson,
    build_public_sites_json,
    build_site_readings_csv,
)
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
from backend.app.integrations.handoff import (
    build_flood_risk_validation_feed,
    build_ward_office_export,
    generate_civic_report_draft,
)
from backend.app.processing.measurement import MeasurementProcessor, summarize_site_health
from backend.app.security.auth import (
    AuthError,
    SlidingWindowRateLimiter,
    issue_access_token,
    require_role,
    verify_login_credentials,
)
from backend.app.seed.demo_data import seed_demo_data
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso

DASHBOARD_DIR = Path(__file__).resolve().parents[2] / "dashboard"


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
    alert_engine = AlertEngine(store)
    ingest_service = IngestionService(store, processor=processor, alert_engine=alert_engine)
    public_limiter = SlidingWindowRateLimiter(max_requests=settings.public_rate_limit_per_min, window_seconds=60)
    ingest_limiter = SlidingWindowRateLimiter(max_requests=300, window_seconds=60)

    def _client_key(request: Request) -> str:
        return request.client.host if request.client else "local"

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

    async def auth_login_api(request: Request) -> JSONResponse:
        body = await request.json()
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
        role = verify_login_credentials(username, password)
        if not role:
            return JSONResponse({"error": "Invalid credentials"}, status_code=401)
        token = issue_access_token(username, role)
        return JSONResponse({"access_token": token, "token_type": "bearer", "role": role, "actor": username})

    async def ingest_endpoint(request: Request) -> JSONResponse:
        if not ingest_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Ingestion rate limit exceeded"}, status_code=429)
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

    async def list_alerts_api(request: Request) -> JSONResponse:
        site_id = request.query_params.get("site_id")
        return JSONResponse({"alerts": store.list_alerts(site_id=site_id, limit=50)})

    async def ack_alert_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        alert_id = request.path_params["alert_id"]
        body = await request.json()
        site_id = str(body.get("site_id", ""))
        ack_type = str(body.get("ack_type", "aware"))
        note = str(body.get("note", ""))
        store.acknowledge_alert(alert_id, site_id, ctx.actor, ack_type, note)
        store.append_audit(ctx.actor, ctx.role, "ack_alert", alert_id, {"site_id": site_id, "ack_type": ack_type})
        return JSONResponse({"status": "acknowledged", "alert_id": alert_id})

    async def add_maintenance_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        body = await request.json()
        log_id = store.add_maintenance_log(
            {
                "ts": iso_utc(datetime.now(timezone.utc)),
                "site_id": site_id,
                "performed_by": str(body.get("performed_by", ctx.actor)),
                "action_type": str(body.get("action_type", "inspection")),
                "notes": str(body.get("notes", "")),
                "next_due_at": body.get("next_due_at"),
            }
        )
        store.append_audit(ctx.actor, ctx.role, "log_maintenance", site_id, {"log_id": log_id})
        return JSONResponse({"status": "logged", "id": log_id})

    async def suspend_alerts_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "maintainer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        body = await request.json()
        suspended = bool(body.get("suspended", True))
        reason = str(body.get("reason", "manual toggle"))
        store.set_site_alerts_suspended(site_id, suspended, ctx.actor, ctx.role, reason)
        return JSONResponse({"site_id": site_id, "alerts_suspended": suspended})

    async def update_thresholds_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "admin")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        site = store.get_site(site_id)
        if not site:
            return JSONResponse({"error": "Site not found"}, status_code=404)
        body = await request.json()
        watch = int(body.get("watch_threshold_mm", site["watch_threshold_mm"]))
        high = int(body.get("high_threshold_mm", site["high_threshold_mm"]))
        overflow = int(body.get("overflow_threshold_mm", site["overflow_threshold_mm"]))
        if not (0 < watch < high <= overflow):
            return JSONResponse({"error": "Invalid threshold ordering"}, status_code=400)
        updated = dict(site)
        updated["watch_threshold_mm"] = watch
        updated["high_threshold_mm"] = high
        updated["overflow_threshold_mm"] = overflow
        store.upsert_site(updated)
        store.append_audit(ctx.actor, ctx.role, "update_thresholds", site_id, {"watch": watch, "high": high, "overflow": overflow})
        return JSONResponse({"site_id": site_id, "thresholds_mm": {"watch": watch, "high": high, "overflow": overflow}})

    async def calibrate_site_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        site = store.get_site(site_id)
        if not site:
            return JSONResponse({"error": "Site not found"}, status_code=404)
        body = await request.json()
        apply_offset = bool(body.get("apply_offset", False))
        if apply_offset and ctx.role not in ("maintainer", "admin"):
            return JSONResponse({"error": "Applying calibration offset requires maintainer or admin role"}, status_code=403)
        res = submit_calibration_observation(
            store=store,
            site_id=site_id,
            observer=str(body.get("observer", ctx.actor)),
            manual_level_mm=float(body["manual_level_mm"]),
            sensor_level_mm=float(body["sensor_level_mm"]),
            mounting_height_mm=int(body.get("mounting_height_mm", site["mounting_height_mm"])),
            photo_ref=str(body.get("photo_ref", "")),
            notes=str(body.get("notes", "")),
            apply_offset=apply_offset,
        )
        return JSONResponse(res)

    async def site_analytics_api(request: Request) -> JSONResponse:
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        return JSONResponse(compute_site_analytics(store, site_id))

    async def compare_analytics_api(request: Request) -> JSONResponse:
        items = [compute_site_analytics(store, s["site_id"]) for s in store.list_sites()]
        return JSONResponse({"sites": items})

    async def rain_context_api(request: Request) -> JSONResponse:
        site_id = request.path_params["site_id"]
        site = store.get_site(site_id)
        if not site:
            return JSONResponse({"error": "Site not found"}, status_code=404)
        return JSONResponse(fetch_open_meteo_context(site["public_lat"], site["public_lon"]))

    async def confirm_alert_api(request: Request) -> JSONResponse:
        try:
            ctx = require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        alert_id = request.path_params["alert_id"]
        return JSONResponse(alert_engine.confirm_and_release_alert(alert_id, ctx.actor))

    async def watchdog_api(request: Request) -> JSONResponse:
        try:
            require_role(request, "maintainer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        rain = request.query_params.get("rain", "false").lower() == "true"
        generated = alert_engine.evaluate_watchdog(rain_active_nearby=rain)
        return JSONResponse({"generated_count": len(generated), "alerts": generated})

    async def digest_api(request: Request) -> JSONResponse:
        hours = int(request.query_params.get("hours", "24"))
        return JSONResponse(alert_engine.build_digest(hours=hours))

    async def public_sites_api(request: Request) -> JSONResponse:
        if not public_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Public API rate limit exceeded"}, status_code=429)
        return JSONResponse(build_public_sites_json(store))

    async def public_geojson_api(request: Request) -> JSONResponse:
        if not public_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Public API rate limit exceeded"}, status_code=429)
        return JSONResponse(build_public_geojson(store))

    async def public_csv_api(request: Request) -> PlainTextResponse | JSONResponse:
        if not public_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Public API rate limit exceeded"}, status_code=429)
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        csv_text = build_site_readings_csv(store, site_id)
        return PlainTextResponse(csv_text, media_type="text/csv")

    async def public_events_api(request: Request) -> JSONResponse:
        if not public_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Public API rate limit exceeded"}, status_code=429)
        return JSONResponse({"license": OPEN_DATA_LICENSE, "events": store.list_events(limit=100)})

    async def public_docs_api(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "app_name": APP_NAME,
                "license": OPEN_DATA_LICENSE,
                "license_url": OPEN_DATA_LICENSE_URL,
                "rate_limit_per_min": settings.public_rate_limit_per_min,
                "endpoints": [
                    "/api/v1/public/sites",
                    "/api/v1/public/sites.geojson",
                    "/api/v1/public/sites/{site_id}/readings.csv",
                    "/api/v1/public/events",
                    "/api/v1/integrations/flood-risk-map/feed",
                ],
            }
        )

    async def flood_risk_feed_api(request: Request) -> JSONResponse:
        if not public_limiter.allow(_client_key(request)):
            return JSONResponse({"error": "Rate limit exceeded"}, status_code=429)
        return JSONResponse(build_flood_risk_validation_feed(store))

    async def civic_draft_api(request: Request) -> JSONResponse:
        try:
            require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        return JSONResponse(generate_civic_report_draft(store, site_id))

    async def ward_export_api(request: Request) -> JSONResponse:
        try:
            require_role(request, "volunteer")
        except AuthError as err:
            return JSONResponse({"error": err.detail}, status_code=err.status_code)
        site_id = request.path_params["site_id"]
        if not store.get_site(site_id):
            return JSONResponse({"error": "Site not found"}, status_code=404)
        return JSONResponse(build_ward_office_export(store, site_id))

    async def root_redirect(request: Request) -> FileResponse | RedirectResponse:
        index = DASHBOARD_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return RedirectResponse("/api/v1/sites")

    routes: list[Any] = [
        Route("/", root_redirect, methods=["GET"]),
        Route("/health", health, methods=["GET"]),
        Route("/api/v1/auth/login", auth_login_api, methods=["POST"]),
        Route("/api/v1/config", get_config, methods=["GET"]),
        Route("/api/v1/ingest/{source}", ingest_endpoint, methods=["POST"]),
        Route("/api/v1/sites", list_sites_api, methods=["GET"]),
        Route("/api/v1/sites/{site_id}", get_site_detail, methods=["GET"]),
        Route("/api/v1/alerts", list_alerts_api, methods=["GET"]),
        Route("/api/v1/alerts/watchdog", watchdog_api, methods=["POST"]),
        Route("/api/v1/alerts/digest", digest_api, methods=["GET"]),
        Route("/api/v1/alerts/{alert_id}/ack", ack_alert_api, methods=["POST"]),
        Route("/api/v1/alerts/{alert_id}/confirm", confirm_alert_api, methods=["POST"]),
        Route("/api/v1/sites/{site_id}/maintenance", add_maintenance_api, methods=["POST"]),
        Route("/api/v1/sites/{site_id}/suspend-alerts", suspend_alerts_api, methods=["POST"]),
        Route("/api/v1/sites/{site_id}/thresholds", update_thresholds_api, methods=["POST"]),
        Route("/api/v1/sites/{site_id}/calibrate", calibrate_site_api, methods=["POST"]),
        Route("/api/v1/sites/{site_id}/analytics", site_analytics_api, methods=["GET"]),
        Route("/api/v1/sites/{site_id}/rain-context", rain_context_api, methods=["GET"]),
        Route("/api/v1/analytics/compare", compare_analytics_api, methods=["GET"]),
        Route("/api/v1/public/sites", public_sites_api, methods=["GET"]),
        Route("/api/v1/public/sites.geojson", public_geojson_api, methods=["GET"]),
        Route("/api/v1/public/sites/{site_id}/readings.csv", public_csv_api, methods=["GET"]),
        Route("/api/v1/public/events", public_events_api, methods=["GET"]),
        Route("/api/v1/public/docs", public_docs_api, methods=["GET"]),
        Route("/api/v1/integrations/flood-risk-map/feed", flood_risk_feed_api, methods=["GET"]),
        Route("/api/v1/sites/{site_id}/civic-report-draft", civic_draft_api, methods=["GET"]),
        Route("/api/v1/sites/{site_id}/ward-export", ward_export_api, methods=["GET"]),
    ]
    if DASHBOARD_DIR.exists():
        routes.append(Mount("/dashboard", app=StaticFiles(directory=str(DASHBOARD_DIR)), name="dashboard"))

    app = Starlette(routes=routes, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
    app.state.store = store
    app.state.ingest_service = ingest_service
    app.state.alert_engine = alert_engine
    return app


app = create_app()
