"""SQLite WAL Time-Series Store for Neermattam.

Provides zero-dependency first-run storage with time-series downsampling tables,
deduplication indexes, immutable audit log triggers, calibration, maintenance,
alerts, and retention management. Mirrors migrations/timescaledb_init.sql.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.app.config import settings


def iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TimeSeriesStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = str(db_path or settings.db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self.init_schema()

    def close(self) -> None:
        self._conn.close()

    def init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sites (
                site_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_ta TEXT NOT NULL,
                ward TEXT NOT NULL,
                structure_type TEXT NOT NULL,
                exact_lat REAL NOT NULL,
                exact_lon REAL NOT NULL,
                public_lat REAL NOT NULL,
                public_lon REAL NOT NULL,
                is_private_property INTEGER NOT NULL DEFAULT 0,
                hide_exact_location INTEGER NOT NULL DEFAULT 0,
                owner_authority TEXT NOT NULL,
                permission_doc_ref TEXT NOT NULL,
                installed_at TEXT NOT NULL,
                photo_url TEXT NOT NULL DEFAULT '',
                mounting_height_mm INTEGER NOT NULL,
                drain_depth_mm INTEGER NOT NULL,
                street_level_offset_mm INTEGER NOT NULL DEFAULT 0,
                watch_threshold_mm INTEGER NOT NULL,
                high_threshold_mm INTEGER NOT NULL,
                overflow_threshold_mm INTEGER NOT NULL,
                calibration_offset_mm REAL NOT NULL DEFAULT 0.0,
                calibration_scale REAL NOT NULL DEFAULT 1.0,
                calibration_uncertainty_mm REAL NOT NULL DEFAULT 15.0,
                alerts_suspended INTEGER NOT NULL DEFAULT 0,
                volunteer_owners TEXT NOT NULL DEFAULT '[]',
                known_limitations TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS devices (
                dev_eui TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                device_id TEXT NOT NULL,
                transport TEXT NOT NULL DEFAULT 'lorawan_in865',
                hw_revision TEXT NOT NULL DEFAULT 'rev1.0',
                fw_version TEXT NOT NULL DEFAULT '1.0.0',
                last_f_cnt INTEGER NOT NULL DEFAULT -1,
                last_downlink_seq INTEGER NOT NULL DEFAULT 0,
                last_seen_at TEXT,
                blocked INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS raw_uplinks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT NOT NULL,
                dev_eui TEXT NOT NULL,
                transport TEXT NOT NULL,
                f_cnt INTEGER NOT NULL,
                gateway_id TEXT NOT NULL,
                rssi INTEGER,
                snr REAL,
                payload_hex TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                dedup_key TEXT NOT NULL,
                is_duplicate INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_raw_dedup ON raw_uplinks(dedup_key, received_at);

            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                dev_eui TEXT NOT NULL,
                raw_distance_mm INTEGER,
                water_level_mm REAL,
                capacity_pct REAL,
                rate_of_rise_cm_per_10m REAL,
                time_to_overflow_min REAL,
                time_to_overflow_uncertainty_min REAL,
                quality_flag TEXT NOT NULL,
                quality_bits INTEGER NOT NULL DEFAULT 0,
                confidence REAL NOT NULL,
                level_state TEXT NOT NULL,
                battery_mv INTEGER,
                temp_c REAL,
                rain_tips INTEGER NOT NULL DEFAULT 0,
                alarm_bits INTEGER NOT NULL DEFAULT 0,
                rssi INTEGER,
                snr REAL,
                delayed_replay INTEGER NOT NULL DEFAULT 0,
                UNIQUE(site_id, ts)
            );
            CREATE INDEX IF NOT EXISTS idx_readings_site_ts ON readings(site_id, ts DESC);

            CREATE TABLE IF NOT EXISTS readings_15m (
                bucket TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                avg_level_mm REAL,
                max_level_mm REAL,
                avg_capacity_pct REAL,
                total_rain_tips INTEGER NOT NULL DEFAULT 0,
                min_battery_mv INTEGER,
                avg_confidence REAL,
                sample_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (site_id, bucket)
            );

            CREATE TABLE IF NOT EXISTS readings_hourly (
                bucket TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                avg_level_mm REAL,
                max_level_mm REAL,
                max_capacity_pct REAL,
                total_rain_tips INTEGER NOT NULL DEFAULT 0,
                min_battery_mv INTEGER,
                sample_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (site_id, bucket)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                event_type TEXT NOT NULL,
                previous_state TEXT NOT NULL,
                new_state TEXT NOT NULL,
                water_level_mm REAL,
                capacity_pct REAL,
                rate_of_rise_cm_per_10m REAL,
                details_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_events_site_ts ON events(site_id, ts DESC);

            CREATE TABLE IF NOT EXISTS calibration_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                observer TEXT NOT NULL,
                manual_level_mm REAL NOT NULL,
                sensor_level_mm REAL NOT NULL,
                error_mm REAL NOT NULL,
                mounting_height_mm INTEGER NOT NULL,
                photo_ref TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS maintenance_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                performed_by TEXT NOT NULL,
                action_type TEXT NOT NULL,
                notes TEXT NOT NULL,
                next_due_at TEXT
            );

            CREATE TABLE IF NOT EXISTS volunteers (
                volunteer_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                ward TEXT NOT NULL,
                channel TEXT NOT NULL,
                contact_masked TEXT NOT NULL,
                contact_secret TEXT NOT NULL,
                consent_given INTEGER NOT NULL DEFAULT 1,
                sms_whatsapp_opt_in INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alerts (
                alert_id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                level_state TEXT NOT NULL,
                title_en TEXT NOT NULL,
                title_ta TEXT NOT NULL,
                body_en TEXT NOT NULL,
                body_ta TEXT NOT NULL,
                data_age_min REAL NOT NULL,
                requires_confirmation INTEGER NOT NULL DEFAULT 0,
                confirmed_by TEXT,
                suppressed_reason TEXT,
                acknowledged INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_alerts_site_ts ON alerts(site_id, ts DESC);

            CREATE TABLE IF NOT EXISTS alert_acknowledgements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id TEXT NOT NULL REFERENCES alerts(alert_id),
                site_id TEXT NOT NULL REFERENCES sites(site_id),
                ts TEXT NOT NULL,
                actor TEXT NOT NULL,
                ack_type TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                target_id TEXT NOT NULL,
                details_json TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
            BEFORE UPDATE ON audit_log
            BEGIN
                SELECT RAISE(ABORT, 'audit_log is immutable');
            END;

            CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
            BEFORE DELETE ON audit_log
            BEGIN
                SELECT RAISE(ABORT, 'audit_log is immutable');
            END;
            """
        )
        self._conn.commit()

    def upsert_site(self, site: dict[str, Any]) -> None:
        exact_lat = float(site["exact_lat"])
        exact_lon = float(site["exact_lon"])
        hide = bool(site.get("hide_exact_location", False)) or bool(site.get("is_private_property", False))
        dec = settings.privacy_coord_decimals
        pub_lat = round(exact_lat, dec) if hide else exact_lat
        pub_lon = round(exact_lon, dec) if hide else exact_lon

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO sites (
                    site_id, name, name_ta, ward, structure_type,
                    exact_lat, exact_lon, public_lat, public_lon,
                    is_private_property, hide_exact_location,
                    owner_authority, permission_doc_ref, installed_at, photo_url,
                    mounting_height_mm, drain_depth_mm, street_level_offset_mm,
                    watch_threshold_mm, high_threshold_mm, overflow_threshold_mm,
                    calibration_offset_mm, calibration_scale, calibration_uncertainty_mm,
                    alerts_suspended, volunteer_owners, known_limitations, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(site_id) DO UPDATE SET
                    name=excluded.name,
                    name_ta=excluded.name_ta,
                    ward=excluded.ward,
                    structure_type=excluded.structure_type,
                    exact_lat=excluded.exact_lat,
                    exact_lon=excluded.exact_lon,
                    public_lat=excluded.public_lat,
                    public_lon=excluded.public_lon,
                    is_private_property=excluded.is_private_property,
                    hide_exact_location=excluded.hide_exact_location,
                    owner_authority=excluded.owner_authority,
                    permission_doc_ref=excluded.permission_doc_ref,
                    photo_url=excluded.photo_url,
                    mounting_height_mm=excluded.mounting_height_mm,
                    drain_depth_mm=excluded.drain_depth_mm,
                    street_level_offset_mm=excluded.street_level_offset_mm,
                    watch_threshold_mm=excluded.watch_threshold_mm,
                    high_threshold_mm=excluded.high_threshold_mm,
                    overflow_threshold_mm=excluded.overflow_threshold_mm,
                    calibration_offset_mm=excluded.calibration_offset_mm,
                    calibration_scale=excluded.calibration_scale,
                    calibration_uncertainty_mm=excluded.calibration_uncertainty_mm,
                    alerts_suspended=excluded.alerts_suspended,
                    volunteer_owners=excluded.volunteer_owners,
                    known_limitations=excluded.known_limitations
                """,
                (
                    site["site_id"],
                    site["name"],
                    site.get("name_ta", site["name"]),
                    site["ward"],
                    site["structure_type"],
                    exact_lat,
                    exact_lon,
                    pub_lat,
                    pub_lon,
                    int(bool(site.get("is_private_property", False))),
                    int(bool(site.get("hide_exact_location", False))),
                    site["owner_authority"],
                    site["permission_doc_ref"],
                    site["installed_at"],
                    site.get("photo_url", ""),
                    int(site["mounting_height_mm"]),
                    int(site["drain_depth_mm"]),
                    int(site.get("street_level_offset_mm", 0)),
                    int(site["watch_threshold_mm"]),
                    int(site["high_threshold_mm"]),
                    int(site["overflow_threshold_mm"]),
                    float(site.get("calibration_offset_mm", 0.0)),
                    float(site.get("calibration_scale", 1.0)),
                    float(site.get("calibration_uncertainty_mm", 15.0)),
                    int(bool(site.get("alerts_suspended", False))),
                    json.dumps(site.get("volunteer_owners", [])),
                    site.get("known_limitations", ""),
                    int(bool(site.get("is_demo", False))),
                ),
            )

    def upsert_device(self, device: dict[str, Any]) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO devices (dev_eui, site_id, device_id, transport, hw_revision, fw_version, last_f_cnt, last_seen_at, blocked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dev_eui) DO UPDATE SET
                    site_id=excluded.site_id,
                    device_id=excluded.device_id,
                    transport=excluded.transport,
                    hw_revision=excluded.hw_revision,
                    fw_version=excluded.fw_version,
                    blocked=excluded.blocked
                """,
                (
                    device["dev_eui"].upper(),
                    device["site_id"],
                    device["device_id"],
                    device.get("transport", "lorawan_in865"),
                    device.get("hw_revision", "rev1.0"),
                    device.get("fw_version", "1.0.0"),
                    int(device.get("last_f_cnt", -1)),
                    device.get("last_seen_at"),
                    int(bool(device.get("blocked", False))),
                ),
            )

    def get_device(self, dev_eui: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM devices WHERE dev_eui = ?", (dev_eui.upper(),)).fetchone()
        return dict(row) if row else None

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM sites WHERE site_id = ?", (site_id,)).fetchone()
        return dict(row) if row else None

    def list_sites(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM sites ORDER BY ward, site_id").fetchall()
        return [dict(r) for r in rows]

    def has_recent_dedup(self, dedup_key: str, window_seconds: int = 120, ref_time: datetime | None = None) -> bool:
        now = ref_time or datetime.now(timezone.utc)
        cutoff = iso_utc(now - timedelta(seconds=window_seconds))
        row = self._conn.execute(
            "SELECT 1 FROM raw_uplinks WHERE dedup_key = ? AND received_at >= ? LIMIT 1",
            (dedup_key, cutoff),
        ).fetchone()
        return row is not None

    def record_raw_uplink(
        self,
        received_at: datetime,
        dev_eui: str,
        transport: str,
        f_cnt: int,
        gateway_id: str,
        rssi: int | None,
        snr: float | None,
        payload_hex: str,
        raw_json: dict[str, Any],
        dedup_key: str,
        is_duplicate: bool = False,
    ) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO raw_uplinks (received_at, dev_eui, transport, f_cnt, gateway_id, rssi, snr, payload_hex, raw_json, dedup_key, is_duplicate)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iso_utc(received_at),
                    dev_eui.upper(),
                    transport,
                    f_cnt,
                    gateway_id,
                    rssi,
                    snr,
                    payload_hex,
                    json.dumps(raw_json),
                    dedup_key,
                    int(is_duplicate),
                ),
            )
            return int(cur.lastrowid)

    def update_device_seen(self, dev_eui: str, f_cnt: int, seen_at: datetime, fw_version: str | None = None) -> None:
        with self._conn:
            if fw_version:
                self._conn.execute(
                    "UPDATE devices SET last_f_cnt = ?, last_seen_at = ?, fw_version = ? WHERE dev_eui = ?",
                    (f_cnt, iso_utc(seen_at), fw_version, dev_eui.upper()),
                )
            else:
                self._conn.execute(
                    "UPDATE devices SET last_f_cnt = ?, last_seen_at = ? WHERE dev_eui = ?",
                    (f_cnt, iso_utc(seen_at), dev_eui.upper()),
                )

    def insert_reading(self, reading: dict[str, Any]) -> None:
        with self._conn:
            self._insert_reading_row(reading)

    def insert_readings_batch(self, readings: list[dict[str, Any]]) -> None:
        with self._conn:
            for reading in readings:
                self._insert_reading_row(reading)

    def _insert_reading_row(self, reading: dict[str, Any]) -> None:
        self._conn.execute(
            """
            INSERT INTO readings (
                ts, site_id, dev_eui, raw_distance_mm, water_level_mm, capacity_pct,
                rate_of_rise_cm_per_10m, time_to_overflow_min, time_to_overflow_uncertainty_min,
                quality_flag, quality_bits, confidence, level_state,
                battery_mv, temp_c, rain_tips, alarm_bits, rssi, snr, delayed_replay
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(site_id, ts) DO UPDATE SET
                water_level_mm=excluded.water_level_mm,
                capacity_pct=excluded.capacity_pct,
                rate_of_rise_cm_per_10m=excluded.rate_of_rise_cm_per_10m,
                time_to_overflow_min=excluded.time_to_overflow_min,
                time_to_overflow_uncertainty_min=excluded.time_to_overflow_uncertainty_min,
                quality_flag=excluded.quality_flag,
                quality_bits=excluded.quality_bits,
                confidence=excluded.confidence,
                level_state=excluded.level_state,
                battery_mv=excluded.battery_mv,
                temp_c=excluded.temp_c,
                rain_tips=excluded.rain_tips,
                alarm_bits=excluded.alarm_bits,
                rssi=excluded.rssi,
                snr=excluded.snr,
                delayed_replay=excluded.delayed_replay
            """,
            (
                reading["ts"],
                reading["site_id"],
                reading["dev_eui"].upper(),
                reading.get("raw_distance_mm"),
                reading.get("water_level_mm"),
                reading.get("capacity_pct"),
                reading.get("rate_of_rise_cm_per_10m"),
                reading.get("time_to_overflow_min"),
                reading.get("time_to_overflow_uncertainty_min"),
                reading["quality_flag"],
                int(reading.get("quality_bits", 0)),
                float(reading["confidence"]),
                reading["level_state"],
                reading.get("battery_mv"),
                reading.get("temp_c"),
                int(reading.get("rain_tips", 0)),
                int(reading.get("alarm_bits", 0)),
                reading.get("rssi"),
                reading.get("snr"),
                int(bool(reading.get("delayed_replay", False))),
            ),
        )
        self._update_rollups(reading)

    def _update_rollups(self, reading: dict[str, Any]) -> None:
        if reading.get("water_level_mm") is None or reading["quality_flag"] not in ("good", "noisy_foam"):
            return
        dt = parse_iso(reading["ts"])
        bucket_15m = iso_utc(dt.replace(minute=(dt.minute // 15) * 15, second=0, microsecond=0))
        bucket_1h = iso_utc(dt.replace(minute=0, second=0, microsecond=0))

        self._conn.execute(
            """
            INSERT INTO readings_15m (bucket, site_id, avg_level_mm, max_level_mm, avg_capacity_pct, total_rain_tips, min_battery_mv, avg_confidence, sample_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(site_id, bucket) DO UPDATE SET
                avg_level_mm = ((avg_level_mm * sample_count) + excluded.avg_level_mm) / (sample_count + 1),
                max_level_mm = MAX(max_level_mm, excluded.max_level_mm),
                avg_capacity_pct = ((avg_capacity_pct * sample_count) + excluded.avg_capacity_pct) / (sample_count + 1),
                total_rain_tips = total_rain_tips + excluded.total_rain_tips,
                min_battery_mv = CASE
                    WHEN excluded.min_battery_mv IS NULL THEN min_battery_mv
                    WHEN min_battery_mv IS NULL THEN excluded.min_battery_mv
                    ELSE MIN(min_battery_mv, excluded.min_battery_mv)
                END,
                avg_confidence = ((avg_confidence * sample_count) + excluded.avg_confidence) / (sample_count + 1),
                sample_count = sample_count + 1
            """,
            (
                bucket_15m,
                reading["site_id"],
                reading["water_level_mm"],
                reading["water_level_mm"],
                reading.get("capacity_pct", 0.0),
                int(reading.get("rain_tips", 0)),
                reading.get("battery_mv"),
                reading["confidence"],
            ),
        )
        self._conn.execute(
            """
            INSERT INTO readings_hourly (bucket, site_id, avg_level_mm, max_level_mm, max_capacity_pct, total_rain_tips, min_battery_mv, sample_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(site_id, bucket) DO UPDATE SET
                avg_level_mm = ((avg_level_mm * sample_count) + excluded.avg_level_mm) / (sample_count + 1),
                max_level_mm = MAX(max_level_mm, excluded.max_level_mm),
                max_capacity_pct = MAX(max_capacity_pct, excluded.max_capacity_pct),
                total_rain_tips = total_rain_tips + excluded.total_rain_tips,
                min_battery_mv = CASE
                    WHEN excluded.min_battery_mv IS NULL THEN min_battery_mv
                    WHEN min_battery_mv IS NULL THEN excluded.min_battery_mv
                    ELSE MIN(min_battery_mv, excluded.min_battery_mv)
                END,
                sample_count = sample_count + 1
            """,
            (
                bucket_1h,
                reading["site_id"],
                reading["water_level_mm"],
                reading["water_level_mm"],
                reading.get("capacity_pct", 0.0),
                int(reading.get("rain_tips", 0)),
                reading.get("battery_mv"),
            ),
        )

    def get_recent_readings(self, site_id: str, limit: int = 50, since_iso: str | None = None) -> list[dict[str, Any]]:
        if since_iso:
            rows = self._conn.execute(
                "SELECT * FROM readings WHERE site_id = ? AND ts >= ? ORDER BY ts ASC LIMIT ?",
                (site_id, since_iso, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        rows = self._conn.execute(
            "SELECT * FROM readings WHERE site_id = ? ORDER BY ts DESC LIMIT ?",
            (site_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_latest_reading(self, site_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM readings WHERE site_id = ? ORDER BY ts DESC LIMIT 1",
            (site_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_hourly_readings(self, site_id: str, limit: int = 168) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM readings_hourly WHERE site_id = ? ORDER BY bucket DESC LIMIT ?",
            (site_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def record_event(
        self,
        ts: datetime,
        site_id: str,
        event_type: str,
        previous_state: str,
        new_state: str,
        water_level_mm: float | None,
        capacity_pct: float | None,
        rate_of_rise: float | None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO events (ts, site_id, event_type, previous_state, new_state, water_level_mm, capacity_pct, rate_of_rise_cm_per_10m, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iso_utc(ts),
                    site_id,
                    event_type,
                    previous_state,
                    new_state,
                    water_level_mm,
                    capacity_pct,
                    rate_of_rise,
                    json.dumps(details or {}),
                ),
            )

    def list_events(self, site_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if site_id:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE site_id = ? ORDER BY ts DESC LIMIT ?",
                (site_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM events ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def append_audit(self, actor: str, role: str, action: str, target_id: str, details: dict[str, Any]) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO audit_log (ts, actor, role, action, target_id, details_json) VALUES (?, ?, ?, ?, ?, ?)",
                (iso_utc(datetime.now(timezone.utc)), actor, role, action, target_id, json.dumps(details)),
            )

    def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def add_calibration_record(self, rec: dict[str, Any]) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO calibration_records (ts, site_id, observer, manual_level_mm, sensor_level_mm, error_mm, mounting_height_mm, photo_ref, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["ts"],
                    rec["site_id"],
                    rec["observer"],
                    float(rec["manual_level_mm"]),
                    float(rec["sensor_level_mm"]),
                    float(rec["error_mm"]),
                    int(rec["mounting_height_mm"]),
                    rec.get("photo_ref", ""),
                    rec.get("notes", ""),
                ),
            )
            return int(cur.lastrowid)

    def list_calibrations(self, site_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM calibration_records WHERE site_id = ? ORDER BY ts DESC",
            (site_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def add_maintenance_log(self, log: dict[str, Any]) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO maintenance_logs (ts, site_id, performed_by, action_type, notes, next_due_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    log["ts"],
                    log["site_id"],
                    log["performed_by"],
                    log["action_type"],
                    log["notes"],
                    log.get("next_due_at"),
                ),
            )
            return int(cur.lastrowid)

    def list_maintenance_logs(self, site_id: str | None = None) -> list[dict[str, Any]]:
        if site_id:
            rows = self._conn.execute(
                "SELECT * FROM maintenance_logs WHERE site_id = ? ORDER BY ts DESC",
                (site_id,),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM maintenance_logs ORDER BY ts DESC").fetchall()
        return [dict(r) for r in rows]

    def save_alert(self, alert: dict[str, Any]) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO alerts (alert_id, ts, site_id, level_state, title_en, title_ta, body_en, body_ta, data_age_min, requires_confirmation, confirmed_by, suppressed_reason, acknowledged)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["alert_id"],
                    alert["ts"],
                    alert["site_id"],
                    alert["level_state"],
                    alert["title_en"],
                    alert["title_ta"],
                    alert["body_en"],
                    alert["body_ta"],
                    float(alert["data_age_min"]),
                    int(bool(alert.get("requires_confirmation", False))),
                    alert.get("confirmed_by"),
                    alert.get("suppressed_reason"),
                    int(bool(alert.get("acknowledged", False))),
                ),
            )

    def list_alerts(self, site_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if site_id:
            rows = self._conn.execute(
                "SELECT * FROM alerts WHERE site_id = ? ORDER BY ts DESC LIMIT ?",
                (site_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM alerts ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def acknowledge_alert(self, alert_id: str, site_id: str, actor: str, ack_type: str, note: str = "") -> None:
        with self._conn:
            self._conn.execute("UPDATE alerts SET acknowledged = 1 WHERE alert_id = ?", (alert_id,))
            self._conn.execute(
                "INSERT INTO alert_acknowledgements (alert_id, site_id, ts, actor, ack_type, note) VALUES (?, ?, ?, ?, ?, ?)",
                (alert_id, site_id, iso_utc(datetime.now(timezone.utc)), actor, ack_type, note),
            )

    def set_site_alerts_suspended(self, site_id: str, suspended: bool, actor: str, role: str, reason: str) -> None:
        with self._conn:
            self._conn.execute("UPDATE sites SET alerts_suspended = ? WHERE site_id = ?", (int(suspended), site_id))
        self.append_audit(actor, role, "suspend_alerts" if suspended else "resume_alerts", site_id, {"reason": reason})

    def prune_raw_uplinks(self, retention_days: int | None = None, now: datetime | None = None) -> int:
        days = retention_days if retention_days is not None else settings.raw_retention_days
        cutoff = iso_utc((now or datetime.now(timezone.utc)) - timedelta(days=days))
        with self._conn:
            cur = self._conn.execute("DELETE FROM raw_uplinks WHERE received_at < ?", (cutoff,))
            return cur.rowcount

    def count_sites(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS c FROM sites").fetchone()
        return int(row["c"])
