"""Neermattam Alert Engine.

Enforces:
- Advisory-only bilingual messaging (never 'will flood' or 'safe')
- Safety reminder in every alert (do not approach flooded streets / open manholes)
- Verified emergency numbers with source & date
- Deduplication, cooldowns, escalation-only re-alerting
- Site alert suspension switch
- Confirmation hold for suspicious/noisy readings before broad notification
- Maintainer watchdog for offline/no-data sensors (never says 'all clear')
- Daily and storm-summary digest generation
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.app.alerts.channels import ChannelDispatcher
from backend.app.config import (
    APP_NAME,
    APP_NAME_TA,
    EMERGENCY_NUMBERS_VERIFIED_DATE,
    settings,
)
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso

SEVERITY_ORDER = {"normal": 0, "watch": 1, "high": 2, "overflow": 3, "no_data": 2}


class AlertEngine:
    def __init__(self, store: TimeSeriesStore, dispatcher: ChannelDispatcher | None = None) -> None:
        self.store = store
        self.dispatcher = dispatcher or ChannelDispatcher(dry_run=True)

    def evaluate_reading(self, site: dict[str, Any], reading: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
        ref_now = now or datetime.now(timezone.utc)
        site_id = site["site_id"]
        state = reading["level_state"]
        qflag = reading["quality_flag"]
        conf = float(reading["confidence"])

        # Only watch / high / overflow generate level advisories (suspect readings held or flagged separately)
        if state not in ("watch", "high", "overflow"):
            return None

        recent_alerts = self.store.list_alerts(site_id=site_id, limit=5)
        latest_alert = recent_alerts[0] if recent_alerts else None
        if latest_alert:
            age_min = (ref_now - parse_iso(latest_alert["ts"])).total_seconds() / 60.0
            prev_sev = SEVERITY_ORDER.get(latest_alert["level_state"], 0)
            curr_sev = SEVERITY_ORDER.get(state, 0)
            # Suppress if inside cooldown AND conditions have NOT worsened
            if age_min < settings.alert_cooldown_minutes and curr_sev <= prev_sev:
                return None

        data_age_min = round(max(0.0, (ref_now - parse_iso(reading["ts"])).total_seconds() / 60.0), 1)
        requires_conf = (qflag != "good") or (conf < 0.65)
        suspended = bool(site.get("alerts_suspended"))

        cap = reading.get("capacity_pct")
        ror = reading.get("rate_of_rise_cm_per_10m")
        cap_str = f"{cap:.0f}%" if cap is not None else "unknown %"
        ror_str = f"{ror:+.1f} cm per 10 minutes" if ror is not None else "trend unavailable"
        ror_ta = f"10 நிமிடத்திற்கு {ror:+.1f} செ.மீ" if ror is not None else "போக்கு கணக்கிடப்படவில்லை"

        title_en = f"[{APP_NAME}] Community Sensor Advisory ({state.upper()}): {site['name']}"
        title_ta = f"[{APP_NAME_TA}] சமூக உணர்வி ஆலோசனை ({state.upper()}): {site['name_ta']}"

        body_en = (
            f"Community sensor advisory (not an official warning system): {site['name']} level is {cap_str} of capacity "
            f"({ror_str}; data age {data_age_min} min; quality: {qflag}). "
            "Safety reminder: do not approach flooded streets, enter drains, or open manholes to check a sensor. "
            f"Official helplines (verified {EMERGENCY_NUMBERS_VERIFIED_DATE}): GCC 1913, TNSDMA 1070, District 1077, Emergency 112."
        )
        body_ta = (
            f"சமூக உணர்வி ஆலோசனை (அதிகாரப்பூர்வ எச்சரிக்கை அல்ல): {site['name_ta']} கொள்ளளவில் {cap_str} "
            f"({ror_ta}; தகவல் வயது {data_age_min} நிமிடம்; தரம்: {qflag}). "
            "பாதுகாப்பு நினைவூட்டல்: உணர்வியைச் சோதிக்க வெள்ளநீர் உள்ள தெருக்களுக்குச் செல்லாதீர்கள், வடிகால்களில் இறங்காதீர்கள், ம্যানஹோல்களைத் திறக்காதீர்கள். "
            f"அதிகாரப்பூர்வ எண்கள் (சரிபார்ப்பு {EMERGENCY_NUMBERS_VERIFIED_DATE}): GCC 1913, TNSDMA 1070, அவசரம் 112."
        )

        suppressed_reason = None
        if suspended:
            suppressed_reason = "site_alerts_suspended"
        elif requires_conf:
            suppressed_reason = "held_pending_volunteer_confirmation"

        alert_record = {
            "alert_id": f"alt-{uuid.uuid4().hex[:12]}",
            "ts": iso_utc(ref_now),
            "site_id": site_id,
            "level_state": state,
            "title_en": title_en,
            "title_ta": title_ta,
            "body_en": body_en,
            "body_ta": body_ta,
            "data_age_min": data_age_min,
            "requires_confirmation": requires_conf,
            "suppressed_reason": suppressed_reason,
            "acknowledged": False,
        }
        self.store.save_alert(alert_record)
        self.store.record_event(
            ref_now,
            site_id,
            "advisory_alert",
            latest_alert["level_state"] if latest_alert else "normal",
            state,
            reading.get("water_level_mm"),
            cap,
            ror,
            {"suppressed_reason": suppressed_reason},
        )

        if not suspended and not requires_conf:
            self._broadcast_to_volunteers(site, alert_record)
        elif requires_conf and not suspended:
            # Notify maintainers only to confirm suspicious reading
            self.dispatcher.send_telegram("maintainers-channel", f"[CONFIRM NEEDED] {title_en}\n{body_en}")

        return alert_record

    def confirm_and_release_alert(self, alert_id: str, actor: str) -> dict[str, Any]:
        alerts = [a for a in self.store.list_alerts(limit=200) if a["alert_id"] == alert_id]
        if not alerts:
            raise ValueError(f"Unknown alert: {alert_id}")
        alert = alerts[0]
        site = self.store.get_site(alert["site_id"])
        if site and site.get("alerts_suspended"):
            return {"released": False, "reason": "site_alerts_suspended"}
        with self.store._conn:
            self.store._conn.execute(
                "UPDATE alerts SET requires_confirmation = 0, confirmed_by = ?, suppressed_reason = NULL WHERE alert_id = ?",
                (actor, alert_id),
            )
        self.store.append_audit(actor, "volunteer", "confirm_suspect_alert", alert_id, {"site_id": alert["site_id"]})
        if site:
            self._broadcast_to_volunteers(site, alert)
        return {"released": True, "alert_id": alert_id}

    def evaluate_watchdog(self, now: datetime | None = None, rain_active_nearby: bool = False) -> list[dict[str, Any]]:
        """Identify offline/stale sensors and alert maintainers. Never marks offline as 'all clear'."""
        ref_now = now or datetime.now(timezone.utc)
        generated: list[dict[str, Any]] = []
        for site in self.store.list_sites():
            latest = self.store.get_latest_reading(site["site_id"])
            age_min = (
                round((ref_now - parse_iso(latest["ts"])).total_seconds() / 60.0, 1)
                if latest else 9999.0
            )
            if age_min <= settings.stale_after_minutes:
                continue

            recent = self.store.list_alerts(site_id=site["site_id"], limit=3)
            if recent and recent[0]["level_state"] == "no_data":
                prev_age = (ref_now - parse_iso(recent[0]["ts"])).total_seconds() / 60.0
                if prev_age < settings.alert_cooldown_minutes * 2:
                    continue

            rain_note = " (active rain reported nearby — treat as NO DATA, not clear)" if rain_active_nearby else ""
            alert = {
                "alert_id": f"wdg-{uuid.uuid4().hex[:12]}",
                "ts": iso_utc(ref_now),
                "site_id": site["site_id"],
                "level_state": "no_data",
                "title_en": f"[{APP_NAME}] Maintainer Watchdog — No Data: {site['name']}",
                "title_ta": f"[{APP_NAME_TA}] பராமரிப்பு எச்சரிக்கை — தகவல் இல்லை: {site['name_ta']}",
                "body_en": (
                    f"No recent sensor data from {site['name']} for {age_min} min{rain_note}. "
                    "Do not enter drains or open manholes. Wait for safe daylight 2-person inspection."
                ),
                "body_ta": (
                    f"{site['name_ta']} உணர்வியிலிருந்து {age_min} நிமிடங்களாக தகவல் இல்லை. "
                    "வடிகால்களில் இறங்காதீர்கள்; பகல் நேரத்தில் இருவர் இணைந்து பாதுகாப்பாகச் சரிபார்க்கவும்."
                ),
                "data_age_min": age_min,
                "requires_confirmation": False,
                "suppressed_reason": "site_alerts_suspended" if site.get("alerts_suspended") else None,
                "acknowledged": False,
            }
            self.store.save_alert(alert)
            if not site.get("alerts_suspended"):
                self.dispatcher.send_telegram("maintainers-channel", f"{alert['title_en']}\n{alert['body_en']}")
            generated.append(alert)
        return generated

    def build_digest(self, hours: int = 24, now: datetime | None = None) -> dict[str, Any]:
        """Build a daily or storm-summary digest across all sites."""
        ref_now = now or datetime.now(timezone.utc)
        cutoff = ref_now - timedelta(hours=hours)
        sites = self.store.list_sites()
        site_summaries = []
        for s in sites:
            latest = self.store.get_latest_reading(s["site_id"])
            recent = self.store.get_recent_readings(s["site_id"], limit=500, since_iso=iso_utc(cutoff))
            peak_mm = max((r["water_level_mm"] for r in recent if r["water_level_mm"] is not None), default=None)
            age_min = round((ref_now - parse_iso(latest["ts"])).total_seconds() / 60.0, 1) if latest else None
            site_summaries.append(
                {
                    "site_id": s["site_id"],
                    "name": s["name"],
                    "name_ta": s["name_ta"],
                    "current_state": "no_data" if (age_min is None or age_min > settings.stale_after_minutes) else latest["level_state"],
                    "peak_level_mm": peak_mm,
                    "data_age_min": age_min,
                }
            )
        alerts = [a for a in self.store.list_alerts(limit=100) if parse_iso(a["ts"]) >= cutoff]
        return {
            "app_name": APP_NAME,
            "generated_at": iso_utc(ref_now),
            "window_hours": hours,
            "advisory_note": "Community sensor digest — not an official warning system.",
            "alert_count": len(alerts),
            "sites": site_summaries,
        }

    def _broadcast_to_volunteers(self, site: dict[str, Any], alert: dict[str, Any]) -> None:
        msg = f"{alert['title_en']}\n{alert['body_en']}\n\n{alert['title_ta']}\n{alert['body_ta']}"
        self.dispatcher.send_telegram(f"ward-{site['ward']}", msg)
        self.dispatcher.send_web_push(site["site_id"], {"title": alert["title_en"], "body": alert["body_en"], "site_id": site["site_id"]})
