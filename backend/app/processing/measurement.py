"""Measurement processing, smoothing, time-to-overflow estimation, and quality flagging."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

from backend.app.config import settings
from backend.app.payload.codec import AlarmBit, QualityFlag, SensorType, UplinkPayload
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso


class MeasurementProcessor:
    """Validates, calibrates, smooths, and flags incoming water-level readings."""

    def __init__(self, store: TimeSeriesStore) -> None:
        self.store = store

    def process_reading(
        self,
        site: dict[str, Any],
        device: dict[str, Any],
        decoded: UplinkPayload,
        ts: datetime,
        rssi: int | None = None,
        snr: float | None = None,
        delayed_replay: bool = False,
        spoof_suspect: bool = False,
    ) -> dict[str, Any]:
        mh = int(site["mounting_height_mm"])
        depth = max(1, int(site["drain_depth_mm"]))
        cal_offset = float(site.get("calibration_offset_mm", 0.0))
        cal_scale = float(site.get("calibration_scale", 1.0))

        # 1. Convert distance -> water level with site calibration
        level_mm: float | None = None
        if decoded.raw_distance_mm is not None:
            raw_lvl = mh - decoded.raw_distance_mm
            level_mm = raw_lvl * cal_scale + cal_offset
        elif decoded.water_level_mm is not None:
            level_mm = float(decoded.water_level_mm) * cal_scale + cal_offset

        # 2. Fetch recent history for smoothing, rate-of-rise, and anomaly detection
        history = self.store.get_recent_readings(site["site_id"], limit=24)
        valid_hist = [
            r for r in history
            if r["water_level_mm"] is not None and r["quality_flag"] in ("good", "noisy_foam")
        ]

        # 3. Quality flag & anomaly classification
        qflag, confidence = self._classify_quality(
            site=site,
            decoded=decoded,
            level_mm=level_mm,
            ts=ts,
            history=history,
            valid_hist=valid_hist,
            spoof_suspect=spoof_suspect,
        )

        # Clamp physically slightly negative dry offsets to 0 only for good readings
        if level_mm is not None and qflag == "good" and -30.0 <= level_mm < 0.0:
            level_mm = 0.0

        cap_pct = round((level_mm / depth) * 100.0, 1) if (level_mm is not None and qflag != "out_of_range") else None

        # 4. Smoothed rate of rise (cm per 10 min) & rough time-to-overflow
        ror_cm_10m, tto_min, tto_unc_min = self._estimate_rate_and_overflow(
            site=site,
            current_level_mm=level_mm,
            current_ts=ts,
            current_qflag=qflag,
            valid_hist=valid_hist,
        )

        # 5. Classify site level state (watch can also trigger from rapid rate-of-rise)
        level_state = self._classify_level_state(
            site=site,
            level_mm=level_mm,
            qflag=qflag,
            ror_cm_10m=ror_cm_10m,
            alarm_bits=decoded.alarm_bits,
        )

        return {
            "ts": iso_utc(ts),
            "site_id": site["site_id"],
            "dev_eui": device["dev_eui"],
            "raw_distance_mm": decoded.raw_distance_mm,
            "water_level_mm": round(level_mm, 1) if level_mm is not None else None,
            "capacity_pct": cap_pct,
            "rate_of_rise_cm_per_10m": ror_cm_10m,
            "time_to_overflow_min": tto_min,
            "time_to_overflow_uncertainty_min": tto_unc_min,
            "quality_flag": qflag,
            "quality_bits": int(decoded.quality_flags),
            "confidence": round(confidence, 2),
            "level_state": level_state,
            "battery_mv": decoded.battery_mv,
            "temp_c": decoded.temp_c,
            "rain_tips": decoded.rain_tips,
            "alarm_bits": int(decoded.alarm_bits),
            "rssi": rssi,
            "snr": snr,
            "delayed_replay": delayed_replay,
        }

    def _classify_quality(
        self,
        site: dict[str, Any],
        decoded: UplinkPayload,
        level_mm: float | None,
        ts: datetime,
        history: list[dict[str, Any]],
        valid_hist: list[dict[str, Any]],
        spoof_suspect: bool,
    ) -> tuple[str, float]:
        if spoof_suspect:
            return "spoof_suspect", 0.05

        qf = decoded.quality_flags
        if qf & QualityFlag.HARDWARE_FAULT:
            return "hardware_fault", 0.1

        if level_mm is None or (qf & QualityFlag.OUT_OF_RANGE):
            return "out_of_range", 0.1

        mh = int(site["mounting_height_mm"])
        depth = int(site["drain_depth_mm"])
        if level_mm < -50.0 or level_mm > max(mh + 200, depth * 1.8):
            return "out_of_range", 0.12

        if qf & QualityFlag.STUCK_ECHO:
            return "stuck", 0.15

        if (qf & QualityFlag.BLIND_ZONE) or (
            decoded.sensor_type == SensorType.ULTRASONIC
            and decoded.raw_distance_mm is not None
            and decoded.raw_distance_mm < 220
        ):
            return "blind_zone", 0.22

        # Detect stuck sensor over last >= 5 readings when rain is active or variance == 0
        recent_levels = [r["water_level_mm"] for r in history[-5:] if r["water_level_mm"] is not None]
        if len(recent_levels) >= 5:
            spread = max(max(recent_levels), level_mm) - min(min(recent_levels), level_mm)
            if spread <= 1.0 and (decoded.rain_tips > 0 or level_mm > site["watch_threshold_mm"]):
                return "stuck", 0.2

        # Detect sudden impossible jump (> 500 mm in <= 15 minutes)
        if valid_hist:
            prev = valid_hist[-1]
            dt_min = max(0.5, (ts - parse_iso(prev["ts"])).total_seconds() / 60.0)
            delta = abs(level_mm - prev["water_level_mm"])
            if dt_min <= 15.0 and delta > 500.0 and not (qf & QualityFlag.HIGH_VARIANCE_FOAM):
                return "spike_suspect", 0.25

        # Foam / heavy rain scatter
        if qf & QualityFlag.HIGH_VARIANCE_FOAM:
            return "noisy_foam", 0.55
        if len(valid_hist) >= 3:
            last3 = [r["water_level_mm"] for r in valid_hist[-3:]] + [level_mm]
            diffs = [last3[i + 1] - last3[i] for i in range(3)]
            # Alternating sign flips > 120 mm indicate rain/foam echo scatter
            if all(abs(d) > 120 for d in diffs) and (diffs[0] * diffs[1] < 0 and diffs[1] * diffs[2] < 0):
                return "noisy_foam", 0.52

        conf = 0.95
        if qf & QualityFlag.TEMP_FALLBACK:
            conf -= 0.1
        if qf & QualityFlag.BUFFERED_REPLAY:
            conf -= 0.05
        if not (qf & QualityFlag.VALID):
            return "suspect", 0.35
        return "good", max(0.5, conf)

    def _estimate_rate_and_overflow(
        self,
        site: dict[str, Any],
        current_level_mm: float | None,
        current_ts: datetime,
        current_qflag: str,
        valid_hist: list[dict[str, Any]],
    ) -> tuple[float | None, float | None, float | None]:
        if current_level_mm is None or current_qflag not in ("good", "noisy_foam"):
            return None, None, None

        # Use last up to 6 valid points within 90 minutes
        cutoff = current_ts - timedelta(minutes=90)
        pts: list[tuple[float, float]] = []
        for r in valid_hist[-6:]:
            rt = parse_iso(r["ts"])
            if cutoff <= rt < current_ts and r["water_level_mm"] is not None:
                pts.append(((rt - current_ts).total_seconds() / 60.0, float(r["water_level_mm"])))
        pts.append((0.0, float(current_level_mm)))

        if len(pts) < 2:
            return 0.0, None, None

        # Ordinary least squares slope (mm / min)
        n = len(pts)
        mean_x = sum(x for x, _ in pts) / n
        mean_y = sum(y for _, y in pts) / n
        sxx = sum((x - mean_x) ** 2 for x, _ in pts)
        if sxx <= 1e-6:
            return 0.0, None, None
        sxy = sum((x - mean_x) * (y - mean_y) for x, y in pts)
        slope_mm_per_min = sxy / sxx
        ror_cm_10m = round(slope_mm_per_min, 2)  # (mm/min * 10 min) / 10 mm/cm == mm/min!

        # Compute R^2 stability before showing rough time-to-overflow
        syy = sum((y - mean_y) ** 2 for _, y in pts)
        if syy > 1e-6:
            ss_res = sum((y - (mean_y + slope_mm_per_min * (x - mean_x))) ** 2 for x, y in pts)
            r2 = max(0.0, 1.0 - ss_res / syy)
        else:
            r2 = 0.0

        overflow_mm = float(site["overflow_threshold_mm"])
        if (
            current_qflag == "good"
            and len(pts) >= 4
            and r2 >= 0.65
            and slope_mm_per_min >= 0.5
            and current_level_mm < overflow_mm
        ):
            remaining_mm = overflow_mm - current_level_mm
            tto_min = remaining_mm / slope_mm_per_min
            if tto_min <= 360.0:
                # Rough uncertainty: +/- 25% plus sensor calibration uncertainty converted via slope
                cal_unc_mm = float(site.get("calibration_uncertainty_mm", 15.0))
                unc_min = max(5.0, tto_min * 0.25 + cal_unc_mm / slope_mm_per_min)
                return ror_cm_10m, round(tto_min, 1), round(unc_min, 1)

        return ror_cm_10m, None, None

    def _classify_level_state(
        self,
        site: dict[str, Any],
        level_mm: float | None,
        qflag: str,
        ror_cm_10m: float | None,
        alarm_bits: AlarmBit,
    ) -> str:
        if level_mm is None or qflag in ("out_of_range", "hardware_fault", "spoof_suspect", "stuck", "blind_zone", "spike_suspect"):
            return "suspect"

        if (alarm_bits & AlarmBit.FLOAT_SWITCH_ACTIVE) or level_mm >= site["overflow_threshold_mm"]:
            return "overflow"
        if level_mm >= site["high_threshold_mm"]:
            return "high"
        if level_mm >= site["watch_threshold_mm"] or (ror_cm_10m is not None and ror_cm_10m >= 3.0 and level_mm >= site["watch_threshold_mm"] * 0.6):
            return "watch"
        return "normal"


def summarize_site_health(store: TimeSeriesStore, site_id: str, now: datetime | None = None) -> dict[str, Any]:
    """Compute battery trend, signal health, baseline drift, and data age for a site."""
    ref_now = now or datetime.now(timezone.utc)
    readings = store.get_recent_readings(site_id, limit=96)
    if not readings:
        return {"status": "no_data", "data_age_min": None, "battery_mv": None, "battery_trend_mv_per_day": None, "signal_health": "unknown", "baseline_drift_mm": None}

    latest = readings[-1]
    data_age_min = round(max(0.0, (ref_now - parse_iso(latest["ts"])).total_seconds() / 60.0), 1)
    is_stale = data_age_min > settings.stale_after_minutes

    # Battery trend
    batt_pts = [(parse_iso(r["ts"]), r["battery_mv"]) for r in readings if r["battery_mv"] is not None]
    batt_trend = None
    if len(batt_pts) >= 2:
        dt_days = (batt_pts[-1][0] - batt_pts[0][0]).total_seconds() / 86400.0
        if dt_days >= 0.05:
            batt_trend = round((batt_pts[-1][1] - batt_pts[0][1]) / dt_days, 1)

    rssi_vals = [r["rssi"] for r in readings if r["rssi"] is not None]
    avg_rssi = round(sum(rssi_vals) / len(rssi_vals), 1) if rssi_vals else None
    if avg_rssi is None:
        sig_health = "unknown"
    elif avg_rssi >= -95:
        sig_health = "good"
    elif avg_rssi >= -110:
        sig_health = "marginal"
    else:
        sig_health = "weak"

    # Baseline drift check on low-flow calm readings (bottom 20th percentile early vs recent)
    good_lvls = [r["water_level_mm"] for r in readings if r["quality_flag"] == "good" and r["water_level_mm"] is not None]
    drift_mm = None
    if len(good_lvls) >= 12:
        early = sorted(good_lvls[: len(good_lvls) // 2])
        recent = sorted(good_lvls[len(good_lvls) // 2 :])
        drift_mm = round(median(recent[: max(1, len(recent) // 4)]) - median(early[: max(1, len(early) // 4)]), 1)

    return {
        "status": "no_data" if is_stale else ("attention" if latest["quality_flag"] != "good" or (latest["battery_mv"] and latest["battery_mv"] < 3050) else "healthy"),
        "data_age_min": data_age_min,
        "battery_mv": latest["battery_mv"],
        "battery_trend_mv_per_day": batt_trend,
        "avg_rssi": avg_rssi,
        "signal_health": sig_health,
        "baseline_drift_mm": drift_mm,
        "latest_quality_flag": latest["quality_flag"],
    }
