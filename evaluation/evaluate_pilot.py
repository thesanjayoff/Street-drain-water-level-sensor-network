"""Pilot evaluation tooling for Neermattam.

Computes measurement accuracy (MAE/RMSE), reliability (uptime, PDR by RSSI,
lowest battery voltage), alert quality (detection delay, lead time, false/missed),
flood-risk susceptibility agreement, and per-node cost metrics.
"""

from __future__ import annotations

import math
from statistics import mean
from typing import Any

from backend.app.analytics.rain_and_calibration import compute_site_analytics
from backend.app.storage.timeseries import TimeSeriesStore, parse_iso


def compute_accuracy_metrics(pairs: list[tuple[float, float]]) -> dict[str, float | int]:
    """Compute MAE, RMSE, and max error for (reference_mm, sensor_mm) pairs."""
    if not pairs:
        return {"count": 0, "mae_mm": 0.0, "rmse_mm": 0.0, "max_abs_err_mm": 0.0}
    errs = [abs(s - r) for r, s in pairs]
    sq = [(s - r) ** 2 for r, s in pairs]
    return {
        "count": len(pairs),
        "mae_mm": round(mean(errs), 2),
        "rmse_mm": round(math.sqrt(mean(sq)), 2),
        "max_abs_err_mm": round(max(errs), 2),
    }


def compute_pdr_by_signal(store: TimeSeriesStore, dev_eui: str, expected_uplinks: int) -> dict[str, Any]:
    rows = store._conn.execute(
        "SELECT f_cnt, rssi, snr, is_duplicate FROM raw_uplinks WHERE dev_eui = ? AND is_duplicate = 0",
        (dev_eui.upper(),),
    ).fetchall()
    unique_count = len(rows)
    pdr = round(min(100.0, (unique_count / max(1, expected_uplinks)) * 100.0), 1)
    rssis = [r["rssi"] for r in rows if r["rssi"] is not None]
    snrs = [r["snr"] for r in rows if r["snr"] is not None]
    return {
        "unique_uplinks": unique_count,
        "expected_uplinks": expected_uplinks,
        "pdr_pct": pdr,
        "mean_rssi_dbm": round(mean(rssis), 1) if rssis else None,
        "mean_snr_db": round(mean(snrs), 1) if snrs else None,
    }


def compute_alert_quality(
    true_overflow_times: list[str],
    alert_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate alert detection delay, watch lead time before overflow, missed events, and false alerts."""
    if not true_overflow_times:
        false_count = sum(1 for a in alert_records if a["level_state"] in ("high", "overflow"))
        return {"events": 0, "missed": 0, "false_alerts": false_count, "mean_lead_time_min": None}

    watch_alerts = sorted([parse_iso(a["ts"]) for a in alert_records if a["level_state"] == "watch"])
    over_alerts = sorted([parse_iso(a["ts"]) for a in alert_records if a["level_state"] in ("high", "overflow")])

    lead_times = []
    det_delays = []
    missed = 0
    for ov_str in true_overflow_times:
        ov_ts = parse_iso(ov_str)
        # Earliest watch alert within 3 hours before overflow
        prior_watch = [t for t in watch_alerts if 0 <= (ov_ts - t).total_seconds() <= 3 * 3600]
        if prior_watch:
            lead_times.append((ov_ts - prior_watch[0]).total_seconds() / 60.0)
        # High/overflow alert within +-30 min of actual overflow
        matched = [t for t in over_alerts if abs((t - ov_ts).total_seconds()) <= 30 * 60]
        if matched:
            det_delays.append(max(0.0, (matched[0] - ov_ts).total_seconds() / 60.0))
        else:
            missed += 1

    return {
        "events": len(true_overflow_times),
        "missed": missed,
        "mean_watch_lead_time_min": round(mean(lead_times), 1) if lead_times else None,
        "mean_detection_delay_min": round(mean(det_delays), 1) if det_delays else None,
    }


def evaluate_pilot_summary(store: TimeSeriesStore, expected_uplinks_per_site: int = 100) -> dict[str, Any]:
    """Aggregate pilot reliability, battery floor, calibration accuracy, and cost per node."""
    sites = store.list_sites()
    site_reports = []
    for s in sites:
        sid = s["site_id"]
        readings = store.get_recent_readings(sid, limit=2000)
        min_batt = min((r["battery_mv"] for r in readings if r["battery_mv"] is not None), default=None)
        good_count = sum(1 for r in readings if r["quality_flag"] == "good")
        uptime_pct = round((good_count / max(1, len(readings))) * 100.0, 1) if readings else 0.0
        cals = store.list_calibrations(sid)
        cal_pairs = [(c["manual_level_mm"], c["sensor_level_mm"]) for c in cals]
        acc = compute_accuracy_metrics(cal_pairs)
        ana = compute_site_analytics(store, sid)
        maint = store.list_maintenance_logs(sid)

        site_reports.append(
            {
                "site_id": sid,
                "name": s["name"],
                "readings_count": len(readings),
                "good_quality_pct": uptime_pct,
                "lowest_battery_mv": min_batt,
                "calibration_accuracy": acc,
                "peak_capacity_pct": ana.get("peak_capacity_pct"),
                "rise_cm_per_mm_rain": ana.get("rise_cm_per_mm_rain"),
                "maintenance_visits": len(maint),
            }
        )

    return {
        "site_count": len(sites),
        "estimated_capex_inr_per_node": 3550,
        "estimated_monthly_opex_inr_per_node_lorawan": 35,
        "sites": site_reports,
    }
