"""Integrations for the Chennai flood-risk map and human-in-the-loop civic reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.app.analytics.rain_and_calibration import compute_site_analytics
from backend.app.config import APP_NAME, OPEN_DATA_LICENSE
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc


def build_flood_risk_validation_feed(store: TimeSeriesStore, now: datetime | None = None) -> dict[str, Any]:
    """Produce ground-truth observations to validate flood-risk susceptibility rankings."""
    ref_now = now or datetime.now(timezone.utc)
    records = []
    for s in store.list_sites():
        ana = compute_site_analytics(store, s["site_id"])
        latest = store.get_latest_reading(s["site_id"])
        hide = bool(s.get("hide_exact_location")) or bool(s.get("is_private_property"))
        records.append(
            {
                "site_id": s["site_id"],
                "name": s["name"],
                "ward": s["ward"],
                "structure_type": s["structure_type"],
                "lat": s["public_lat"] if hide else s["exact_lat"],
                "lon": s["public_lon"] if hide else s["exact_lon"],
                "peak_capacity_pct": ana.get("peak_capacity_pct"),
                "rise_cm_per_mm_rain": ana.get("rise_cm_per_mm_rain"),
                "drain_down_cm_per_hour": ana.get("drain_down_cm_per_hour"),
                "threshold_exceedances": ana.get("threshold_counts"),
                "latest_quality_flag": latest["quality_flag"] if latest else "no_data",
                "latest_confidence": latest["confidence"] if latest else 0.0,
            }
        )
    return {
        "source": APP_NAME,
        "purpose": "flood_risk_map_ground_truth_validation",
        "license": OPEN_DATA_LICENSE,
        "generated_at": iso_utc(ref_now),
        "observations": records,
    }


def generate_civic_report_draft(store: TimeSeriesStore, site_id: str, now: datetime | None = None) -> dict[str, Any]:
    """Prepare a human-in-the-loop civic issue draft when overflow or blockage is observed.

    NEVER auto-submits to municipal portals or authorities.
    """
    site = store.get_site(site_id)
    if not site:
        raise ValueError(f"Unknown site: {site_id}")

    ref_now = now or datetime.now(timezone.utc)
    readings = store.get_recent_readings(site_id, limit=16)
    ana = compute_site_analytics(store, site_id)
    latest = readings[-1] if readings else None

    pattern = "routine_observation"
    if latest and latest["level_state"] == "overflow":
        pattern = "drain_overflow_advisory"
    elif latest and latest["quality_flag"] == "stuck":
        pattern = "suspected_sensor_or_debris_blockage"
    elif ana.get("drain_down_cm_per_hour") is not None and ana["drain_down_cm_per_hour"] < 1.5 and (ana.get("peak_capacity_pct") or 0) >= 75:
        pattern = "slow_drainage_possible_blockage"

    hide = bool(site.get("hide_exact_location")) or bool(site.get("is_private_property"))
    return {
        "auto_submitted": False,
        "requires_human_review": True,
        "draft_created_at": iso_utc(ref_now),
        "target_portal": "Greater Chennai Corporation Civic Issue Reporter / Ward Office",
        "site_id": site["site_id"],
        "site_name": site["name"],
        "ward": site["ward"],
        "location": {
            "lat": site["public_lat"] if hide else site["exact_lat"],
            "lon": site["public_lon"] if hide else site["exact_lon"],
            "generalized": hide,
        },
        "detected_pattern": pattern,
        "summary_en": (
            f"Community sensor advisory observation at {site['name']} ({site['ward']}): "
            f"pattern={pattern}, latest level={latest['water_level_mm'] if latest else 'N/A'} mm "
            f"({latest['capacity_pct'] if latest else 'N/A'}% capacity). "
            "Prepared for human volunteer verification before manual civic submission."
        ),
        "safe_photo_instruction": (
            "If safe in daylight, attach a photo taken from dry pavement/safe vantage point. "
            "Do NOT enter drains, open manholes, or wade into floodwater."
        ),
        "recent_history": [
            {"ts": r["ts"], "level_mm": r["water_level_mm"], "capacity_pct": r["capacity_pct"], "quality": r["quality_flag"]}
            for r in readings[-8:]
        ],
    }


def build_ward_office_export(store: TimeSeriesStore, site_id: str) -> dict[str, Any]:
    site = store.get_site(site_id)
    if not site:
        raise ValueError(f"Unknown site: {site_id}")
    return {
        "auto_submitted": False,
        "advisory_disclaimer": "Community observation data — complements official GCC/WRD records.",
        "site": {
            "site_id": site["site_id"],
            "name": site["name"],
            "ward": site["ward"],
            "structure_type": site["structure_type"],
            "owner_authority": site["owner_authority"],
            "permission_doc_ref": site["permission_doc_ref"],
        },
        "analytics": compute_site_analytics(store, site_id),
        "calibrations": store.list_calibrations(site_id)[:10],
        "maintenance_logs": store.list_maintenance_logs(site_id)[:10],
        "events": store.list_events(site_id, limit=25),
    }
