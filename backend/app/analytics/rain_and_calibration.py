"""Calibration math, drift detection, rain-to-level analytics, and Open-Meteo context."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from statistics import mean, stdev
from typing import Any

import httpx

from backend.app.config import settings
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso

MM_PER_RAIN_TIP = 0.2

OPEN_METEO_ATTRIBUTION = {
    "provider": "Open-Meteo.com",
    "license": "CC BY 4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "terms_note": "Non-commercial free tier only; external rainfall context, NOT an official IMD or GCC flood forecast.",
}


def compute_calibration_fit(records: list[dict[str, Any]], base_uncertainty_mm: float = 15.0) -> dict[str, Any]:
    """Compute recommended calibration offset, uncertainty, and drift alert from manual observations."""
    if not records:
        return {
            "sample_count": 0,
            "mean_error_mm": 0.0,
            "recommended_offset_mm": 0.0,
            "uncertainty_mm": base_uncertainty_mm,
            "drift_detected": False,
            "reason": "No manual calibration observations recorded yet.",
        }

    errors = [float(r["sensor_level_mm"]) - float(r["manual_level_mm"]) for r in records]
    mean_err = mean(errors)
    rmse = math.sqrt(sum(e * e for e in errors) / len(errors))
    spread = stdev(errors) if len(errors) >= 2 else base_uncertainty_mm
    uncertainty = max(10.0, round(max(rmse, spread * 1.96), 1))
    # Recommended offset corrects sensor bias: level_corr = level_raw + offset
    recommended_offset = round(-mean_err, 1)
    drift_detected = abs(mean_err) >= 25.0 or (len(errors) >= 3 and all(abs(e) >= 20.0 for e in errors[:3]))

    return {
        "sample_count": len(errors),
        "mean_error_mm": round(mean_err, 1),
        "rmse_mm": round(rmse, 1),
        "recommended_offset_mm": recommended_offset,
        "uncertainty_mm": uncertainty,
        "drift_detected": drift_detected,
        "reason": "Systematic offset >= 25 mm detected; inspect mounting and apply calibration." if drift_detected else "Within normal calibration tolerance.",
    }


def submit_calibration_observation(
    store: TimeSeriesStore,
    site_id: str,
    observer: str,
    manual_level_mm: float,
    sensor_level_mm: float,
    mounting_height_mm: int,
    photo_ref: str = "",
    notes: str = "",
    apply_offset: bool = False,
) -> dict[str, Any]:
    site = store.get_site(site_id)
    if not site:
        raise ValueError(f"Unknown site: {site_id}")

    now = datetime.now(timezone.utc)
    error_mm = round(float(sensor_level_mm) - float(manual_level_mm), 1)
    rec_id = store.add_calibration_record(
        {
            "ts": iso_utc(now),
            "site_id": site_id,
            "observer": observer,
            "manual_level_mm": manual_level_mm,
            "sensor_level_mm": sensor_level_mm,
            "error_mm": error_mm,
            "mounting_height_mm": mounting_height_mm,
            "photo_ref": photo_ref,
            "notes": notes,
        }
    )

    records = store.list_calibrations(site_id)
    fit = compute_calibration_fit(records, base_uncertainty_mm=float(site.get("calibration_uncertainty_mm", 15.0)))

    if fit["drift_detected"]:
        store.add_maintenance_log(
            {
                "ts": iso_utc(now),
                "site_id": site_id,
                "performed_by": "calibration-drift-detector",
                "action_type": "drift_attention_needed",
                "notes": f"Calibration drift detected (mean error {fit['mean_error_mm']} mm). Schedule 2-person daylight check.",
            }
        )

    if apply_offset:
        updated = dict(site)
        updated["calibration_offset_mm"] = float(site["calibration_offset_mm"]) + fit["recommended_offset_mm"]
        updated["calibration_uncertainty_mm"] = fit["uncertainty_mm"]
        store.upsert_site(updated)
        store.append_audit(observer, "maintainer", "apply_calibration", site_id, fit)

    return {"record_id": rec_id, "error_mm": error_mm, "fit": fit}


def compute_site_analytics(store: TimeSeriesStore, site_id: str) -> dict[str, Any]:
    """Compute rain-to-level response curve, peak lag, drain-down rate, and threshold counts."""
    site = store.get_site(site_id)
    if not site:
        raise ValueError(f"Unknown site: {site_id}")

    readings = [
        r for r in store.get_recent_readings(site_id, limit=2000)
        if r["water_level_mm"] is not None and r["quality_flag"] in ("good", "noisy_foam")
    ]
    if len(readings) < 4:
        return {
            "site_id": site_id,
            "readings_analyzed": len(readings),
            "rise_cm_per_mm_rain": None,
            "time_to_peak_min": None,
            "drain_down_cm_per_hour": None,
            "threshold_counts": {"watch": 0, "high": 0, "overflow": 0},
        }

    # Count threshold exceedances (transitions or readings in each state)
    counts = {"watch": 0, "high": 0, "overflow": 0}
    for r in readings:
        st = r["level_state"]
        if st in counts:
            counts[st] += 1

    # Detect primary storm peak window
    peak_idx = max(range(len(readings)), key=lambda i: readings[i]["water_level_mm"])
    peak_reading = readings[peak_idx]
    peak_ts = parse_iso(peak_reading["ts"])
    peak_level = float(peak_reading["water_level_mm"])

    # Rising window: up to 12 hours before peak
    pre_window = [
        r for r in readings[: peak_idx + 1]
        if (peak_ts - parse_iso(r["ts"])).total_seconds() <= 12 * 3600
    ]
    total_rain_mm = sum(r["rain_tips"] * MM_PER_RAIN_TIP for r in pre_window)
    min_pre_level = min(r["water_level_mm"] for r in pre_window)
    rise_cm = max(0.0, (peak_level - min_pre_level) / 10.0)
    rise_per_mm_rain = round(rise_cm / total_rain_mm, 3) if total_rain_mm >= 1.0 else None

    # Time from first rain tip in pre_window to peak
    rain_starts = [r for r in pre_window if r["rain_tips"] > 0]
    time_to_peak_min = None
    if rain_starts:
        t_start = parse_iso(rain_starts[0]["ts"])
        time_to_peak_min = round(max(0.0, (peak_ts - t_start).total_seconds() / 60.0), 1)

    # Drain-down rate after peak (first 6 hours post peak)
    post_window = [
        r for r in readings[peak_idx:]
        if 0 < (parse_iso(r["ts"]) - peak_ts).total_seconds() <= 6 * 3600
    ]
    drain_down_cm_per_hour = None
    if post_window:
        end_r = post_window[-1]
        dt_h = (parse_iso(end_r["ts"]) - peak_ts).total_seconds() / 3600.0
        if dt_h >= 0.25:
            drop_cm = (peak_level - float(end_r["water_level_mm"])) / 10.0
            drain_down_cm_per_hour = round(max(0.0, drop_cm / dt_h), 2)

    return {
        "site_id": site_id,
        "name": site["name"],
        "readings_analyzed": len(readings),
        "peak_level_mm": round(peak_level, 1),
        "peak_capacity_pct": peak_reading["capacity_pct"],
        "total_storm_rain_mm": round(total_rain_mm, 1),
        "rise_cm_per_mm_rain": rise_per_mm_rain,
        "time_to_peak_min": time_to_peak_min,
        "drain_down_cm_per_hour": drain_down_cm_per_hour,
        "threshold_counts": counts,
    }


def fetch_open_meteo_context(lat: float, lon: float) -> dict[str, Any]:
    """Fetch external rainfall context from Open-Meteo with attribution and safe offline fallback."""
    if not settings.enable_open_meteo:
        return {
            "source": "disabled",
            "attribution": OPEN_METEO_ATTRIBUTION,
            "hourly": [],
        }

    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat:.4f}&longitude={lon:.4f}"
        "&hourly=precipitation,rain&past_days=1&forecast_days=1&timezone=Asia%2FKolkata"
    )
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()
            hourly = payload.get("hourly", {})
            times = hourly.get("time", [])
            rain = hourly.get("rain", hourly.get("precipitation", []))
            series = [{"time": t, "rain_mm": r} for t, r in zip(times, rain)]
            return {
                "source": "open-meteo-live",
                "attribution": OPEN_METEO_ATTRIBUTION,
                "hourly": series,
            }
    except Exception as exc:
        return {
            "source": "offline-fallback",
            "warning": f"Open-Meteo unreachable ({type(exc).__name__}); using local node rain gauge data only.",
            "attribution": OPEN_METEO_ATTRIBUTION,
            "hourly": [],
        }
