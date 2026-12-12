"""Public read-only Open Data API (JSON, GeoJSON, CSV) with rate limiting and CC BY 4.0 metadata."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from backend.app.config import APP_NAME, OPEN_DATA_LICENSE, OPEN_DATA_LICENSE_URL, settings
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso


def _public_site_payload(store: TimeSeriesStore, site: dict[str, Any], now: datetime) -> dict[str, Any]:
    latest = store.get_latest_reading(site["site_id"])
    age_min = round(max(0.0, (now - parse_iso(latest["ts"])).total_seconds() / 60.0), 1) if latest else None
    is_stale = age_min is None or age_min > settings.stale_after_minutes

    eff_state = "no_data"
    if latest and not is_stale:
        eff_state = "suspect" if latest["quality_flag"] in ("stuck", "spoof_suspect", "out_of_range", "blind_zone", "hardware_fault", "spike_suspect") else latest["level_state"]

    hide = bool(site.get("hide_exact_location")) or bool(site.get("is_private_property"))
    return {
        "site_id": site["site_id"],
        "name": site["name"],
        "name_ta": site["name_ta"],
        "ward": site["ward"],
        "structure_type": site["structure_type"],
        "lat": site["public_lat"] if hide else site["exact_lat"],
        "lon": site["public_lon"] if hide else site["exact_lon"],
        "location_generalized": hide,
        "drain_depth_mm": site["drain_depth_mm"],
        "effective_state": eff_state,
        "data_age_min": age_min,
        "is_stale": is_stale,
        "water_level_mm": None if is_stale or not latest else latest["water_level_mm"],
        "capacity_pct": None if is_stale or not latest else latest["capacity_pct"],
        "rate_of_rise_cm_per_10m": None if is_stale or not latest else latest["rate_of_rise_cm_per_10m"],
        "quality_flag": "no_data" if is_stale or not latest else latest["quality_flag"],
        "confidence": 0.0 if is_stale or not latest else latest["confidence"],
        "known_limitations": site["known_limitations"],
    }


def build_public_sites_json(store: TimeSeriesStore, now: datetime | None = None) -> dict[str, Any]:
    ref_now = now or datetime.now(timezone.utc)
    items = [_public_site_payload(store, s, ref_now) for s in store.list_sites()]
    return {
        "app_name": APP_NAME,
        "advisory_only": True,
        "license": OPEN_DATA_LICENSE,
        "license_url": OPEN_DATA_LICENSE_URL,
        "generated_at": iso_utc(ref_now),
        "count": len(items),
        "sites": items,
    }


def build_public_geojson(store: TimeSeriesStore, now: datetime | None = None) -> dict[str, Any]:
    ref_now = now or datetime.now(timezone.utc)
    features = []
    for s in store.list_sites():
        props = _public_site_payload(store, s, ref_now)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [props["lon"], props["lat"]]},
                "properties": props,
            }
        )
    return {
        "type": "FeatureCollection",
        "license": OPEN_DATA_LICENSE,
        "license_url": OPEN_DATA_LICENSE_URL,
        "advisory_only": True,
        "generated_at": iso_utc(ref_now),
        "features": features,
    }


def build_site_readings_csv(store: TimeSeriesStore, site_id: str, limit: int = 1000) -> str:
    readings = store.get_recent_readings(site_id, limit=limit)
    buf = io.StringIO()
    buf.write(f"# {APP_NAME} Open Data Export ({OPEN_DATA_LICENSE}) - Community Sensor Advisory Only\n")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ts_utc",
            "site_id",
            "water_level_mm",
            "capacity_pct",
            "rate_of_rise_cm_per_10m",
            "level_state",
            "quality_flag",
            "confidence",
            "temp_c",
            "rain_tips",
            "delayed_replay",
        ]
    )
    for r in readings:
        writer.writerow(
            [
                r["ts"],
                r["site_id"],
                r["water_level_mm"],
                r["capacity_pct"],
                r["rate_of_rise_cm_per_10m"],
                r["level_state"],
                r["quality_flag"],
                r["confidence"],
                r["temp_c"],
                r["rain_tips"],
                r["delayed_replay"],
            ]
        )
    return buf.getvalue()
