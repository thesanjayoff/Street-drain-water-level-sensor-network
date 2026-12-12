"""Initial measurement normalization helper used during ingestion.

Full anomaly detection, smoothing, and quality scoring live in
backend/app/processing/measurement.py (added in the measurement milestone).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.app.config import settings
from backend.app.payload.codec import QualityFlag, UplinkPayload, decode_uplink
from backend.app.security.auth import check_cross_site_tamper_anomaly
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc, parse_iso


@dataclass
class IngestResult:
    accepted: bool
    status: str
    site_id: str | None = None
    dev_eui: str | None = None
    reading_ts: str | None = None
    duplicate: bool = False
    spoof_flagged: bool = False
    reason: str = ""


def verify_ingest_signature(body: bytes, signature_header: str | None, secret: str | None = None) -> bool:
    if not signature_header:
        return False
    expected = hmac.new((secret or settings.ingest_secret).encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=").strip()
    return hmac.compare_digest(provided, expected)


def _extract_envelope_fields(envelope: dict[str, Any], source_hint: str) -> tuple[str, str, int, datetime, str, int | None, float | None, bytes]:
    """Normalize ChirpStack v4, The Things Stack v3, and MQTT/Wi-Fi JSON envelopes."""
    if source_hint == "chirpstack" or "deviceInfo" in envelope:
        dev_info = envelope.get("deviceInfo", {})
        dev_eui = str(dev_info.get("devEui", "")).upper()
        f_cnt = int(envelope.get("fCnt", 0))
        rx_list = envelope.get("rxInfo") or [{}]
        gw_id = str(rx_list[0].get("gatewayId", "unknown-gw"))
        rssi = rx_list[0].get("rssi")
        snr = rx_list[0].get("snr")
        ts = parse_iso(envelope["time"]) if "time" in envelope else datetime.now(timezone.utc)
        raw = base64.b64decode(envelope["data"])
        return dev_eui, "lorawan_chirpstack", f_cnt, ts, gw_id, rssi, snr, raw

    if source_hint == "tts" or "end_device_ids" in envelope:
        ids = envelope.get("end_device_ids", {})
        dev_eui = str(ids.get("dev_eui", "")).upper()
        up = envelope.get("uplink_message", {})
        f_cnt = int(up.get("f_cnt", 0))
        rx_list = up.get("rx_metadata") or [{}]
        gw_id = str(rx_list[0].get("gateway_ids", {}).get("gateway_id", "unknown-gw"))
        rssi = rx_list[0].get("rssi")
        snr = rx_list[0].get("snr")
        ts = parse_iso(envelope["received_at"]) if "received_at" in envelope else datetime.now(timezone.utc)
        raw = base64.b64decode(up["frm_payload"])
        return dev_eui, "lorawan_tts", f_cnt, ts, gw_id, rssi, snr, raw

    # Wi-Fi / MQTT envelope
    dev_eui = str(envelope.get("dev_eui", "")).upper()
    f_cnt = int(envelope.get("seq", envelope.get("f_cnt", 0)))
    gw_id = str(envelope.get("gateway_id", envelope.get("transport", "wifi_mqtt")))
    rssi = envelope.get("rssi")
    snr = envelope.get("snr")
    ts = parse_iso(envelope["received_at"]) if "received_at" in envelope else datetime.now(timezone.utc)
    raw = base64.b64decode(envelope["payload_b64"])
    return dev_eui, "wifi_mqtt", f_cnt, ts, gw_id, rssi, snr, raw


class IngestionService:
    def __init__(self, store: TimeSeriesStore, processor: Any | None = None, alert_engine: Any | None = None) -> None:
        self.store = store
        self.processor = processor
        self.alert_engine = alert_engine

    def ingest_envelope(
        self,
        envelope: dict[str, Any],
        source_hint: str = "auto",
    ) -> IngestResult:
        try:
            dev_eui, transport, f_cnt, rx_ts, gw_id, rssi, snr, raw = _extract_envelope_fields(envelope, source_hint)
        except Exception as exc:
            return IngestResult(accepted=False, status="malformed_envelope", reason=str(exc))

        if not dev_eui:
            return IngestResult(accepted=False, status="missing_dev_eui", reason="Missing dev_eui")

        device = self.store.get_device(dev_eui)
        if not device:
            return IngestResult(accepted=False, status="unknown_device_blocked", dev_eui=dev_eui, reason="Device not in registry")
        if device.get("blocked"):
            return IngestResult(accepted=False, status="device_blocked", dev_eui=dev_eui, site_id=device["site_id"], reason="Device blocked")

        site = self.store.get_site(device["site_id"])
        if not site:
            return IngestResult(accepted=False, status="unknown_site", dev_eui=dev_eui, reason="Site missing")

        payload_hash = hashlib.sha256(raw).hexdigest()[:16]
        dedup_key = f"{dev_eui}:{f_cnt}:{payload_hash}"
        is_dup = self.store.has_recent_dedup(dedup_key, window_seconds=120, ref_time=rx_ts)

        self.store.record_raw_uplink(
            received_at=rx_ts,
            dev_eui=dev_eui,
            transport=transport,
            f_cnt=f_cnt,
            gateway_id=gw_id,
            rssi=rssi,
            snr=snr,
            payload_hex=raw.hex(),
            raw_json=envelope,
            dedup_key=dedup_key,
            is_duplicate=is_dup,
        )

        if is_dup:
            return IngestResult(
                accepted=True,
                status="deduplicated",
                site_id=site["site_id"],
                dev_eui=dev_eui,
                duplicate=True,
                reason="Multi-gateway duplicate recorded in raw_uplinks only",
            )

        try:
            decoded: UplinkPayload = decode_uplink(raw)
        except ValueError as exc:
            return IngestResult(accepted=False, status="invalid_payload", site_id=site["site_id"], dev_eui=dev_eui, reason=str(exc))

        # Check frame counter rollback / replay anomaly (allow reset only if f_cnt == 0 and gap > 1 hour or explicitly flagged)
        last_fcnt = int(device.get("last_f_cnt", -1))
        spoof_suspect = False
        if last_fcnt >= 0 and f_cnt <= last_fcnt:
            # Possible replay or spoofed frame counter rollback
            spoof_suspect = True

        # Handle delayed buffered measurements
        measurement_ts = rx_ts - timedelta(seconds=decoded.timestamp_offset_s)
        delayed_replay = decoded.timestamp_offset_s > 0 or bool(decoded.quality_flags & QualityFlag.BUFFERED_REPLAY)

        if self.processor is not None:
            reading = self.processor.process_reading(
                site=site,
                device=device,
                decoded=decoded,
                ts=measurement_ts,
                rssi=rssi,
                snr=snr,
                delayed_replay=delayed_replay,
                spoof_suspect=spoof_suspect,
            )
        else:
            reading = self._basic_reading(site, device, decoded, measurement_ts, rssi, snr, delayed_replay, spoof_suspect)

        if not spoof_suspect and check_cross_site_tamper_anomaly(self.store, site, reading):
            reading["quality_flag"] = "suspect"
            reading["confidence"] = min(float(reading["confidence"]), 0.45)

        self.store.insert_reading(reading)
        if not spoof_suspect:
            self.store.update_device_seen(dev_eui, f_cnt, rx_ts, decoded.fw_version)

        if self.alert_engine is not None and not spoof_suspect:
            self.alert_engine.evaluate_reading(site, reading, now=rx_ts)

        return IngestResult(
            accepted=True,
            status="spoof_flagged" if spoof_suspect else "ingested",
            site_id=site["site_id"],
            dev_eui=dev_eui,
            reading_ts=reading["ts"],
            spoof_flagged=spoof_suspect,
        )

    def _basic_reading(
        self,
        site: dict[str, Any],
        device: dict[str, Any],
        decoded: UplinkPayload,
        ts: datetime,
        rssi: int | None,
        snr: float | None,
        delayed_replay: bool,
        spoof_suspect: bool,
    ) -> dict[str, Any]:
        level_mm: float | None = None
        if decoded.raw_distance_mm is not None:
            raw_lvl = site["mounting_height_mm"] - decoded.raw_distance_mm
            level_mm = max(0.0, raw_lvl * site["calibration_scale"] + site["calibration_offset_mm"])
        elif decoded.water_level_mm is not None:
            level_mm = float(decoded.water_level_mm)

        depth = max(1, int(site["drain_depth_mm"]))
        cap_pct = round((level_mm / depth) * 100.0, 1) if level_mm is not None else None
        qflag = "spoof_suspect" if spoof_suspect else ("good" if (decoded.quality_flags & QualityFlag.VALID) else "suspect")
        conf = 0.1 if spoof_suspect else (0.9 if qflag == "good" else 0.4)

        state = "normal"
        if level_mm is not None:
            if level_mm >= site["overflow_threshold_mm"]:
                state = "overflow"
            elif level_mm >= site["high_threshold_mm"]:
                state = "high"
            elif level_mm >= site["watch_threshold_mm"]:
                state = "watch"

        return {
            "ts": iso_utc(ts),
            "site_id": site["site_id"],
            "dev_eui": device["dev_eui"],
            "raw_distance_mm": decoded.raw_distance_mm,
            "water_level_mm": level_mm,
            "capacity_pct": cap_pct,
            "rate_of_rise_cm_per_10m": None,
            "time_to_overflow_min": None,
            "time_to_overflow_uncertainty_min": None,
            "quality_flag": qflag,
            "quality_bits": int(decoded.quality_flags),
            "confidence": conf,
            "level_state": state,
            "battery_mv": decoded.battery_mv,
            "temp_c": decoded.temp_c,
            "rain_tips": decoded.rain_tips,
            "alarm_bits": int(decoded.alarm_bits),
            "rssi": rssi,
            "snr": snr,
            "delayed_replay": delayed_replay,
        }
