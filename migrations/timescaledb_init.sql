-- Neermattam TimescaleDB / PostgreSQL Production Schema
-- Supports hypertables, automatic 15-minute & 1-hour continuous aggregates,
-- raw data retention, and immutable audit logging.

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS sites (
    site_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_ta TEXT NOT NULL,
    ward TEXT NOT NULL,
    structure_type TEXT NOT NULL CHECK (structure_type IN ('street_drain', 'culvert', 'underpass', 'lake_inlet')),
    exact_lat DOUBLE PRECISION NOT NULL,
    exact_lon DOUBLE PRECISION NOT NULL,
    public_lat DOUBLE PRECISION NOT NULL,
    public_lon DOUBLE PRECISION NOT NULL,
    is_private_property BOOLEAN NOT NULL DEFAULT FALSE,
    hide_exact_location BOOLEAN NOT NULL DEFAULT FALSE,
    owner_authority TEXT NOT NULL,
    permission_doc_ref TEXT NOT NULL,
    installed_at TIMESTAMPTZ NOT NULL,
    mounting_height_mm INTEGER NOT NULL,
    drain_depth_mm INTEGER NOT NULL,
    street_level_offset_mm INTEGER NOT NULL DEFAULT 0,
    watch_threshold_mm INTEGER NOT NULL,
    high_threshold_mm INTEGER NOT NULL,
    overflow_threshold_mm INTEGER NOT NULL,
    calibration_offset_mm DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    calibration_scale DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    calibration_uncertainty_mm DOUBLE PRECISION NOT NULL DEFAULT 15.0,
    alerts_suspended BOOLEAN NOT NULL DEFAULT FALSE,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS devices (
    dev_eui TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(site_id),
    device_id TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'lorawan_in865',
    hw_revision TEXT NOT NULL,
    fw_version TEXT NOT NULL,
    last_f_cnt INTEGER NOT NULL DEFAULT -1,
    last_seen_at TIMESTAMPTZ,
    blocked BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS raw_uplinks (
    id BIGSERIAL,
    received_at TIMESTAMPTZ NOT NULL,
    dev_eui TEXT NOT NULL,
    transport TEXT NOT NULL,
    f_cnt INTEGER NOT NULL,
    gateway_id TEXT NOT NULL,
    rssi INTEGER,
    snr DOUBLE PRECISION,
    payload_hex TEXT NOT NULL,
    raw_json JSONB NOT NULL,
    dedup_key TEXT NOT NULL,
    PRIMARY KEY (id, received_at)
);
SELECT create_hypertable('raw_uplinks', 'received_at', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS readings (
    ts TIMESTAMPTZ NOT NULL,
    site_id TEXT NOT NULL REFERENCES sites(site_id),
    dev_eui TEXT NOT NULL,
    raw_distance_mm INTEGER,
    water_level_mm DOUBLE PRECISION,
    capacity_pct DOUBLE PRECISION,
    rate_of_rise_cm_per_10m DOUBLE PRECISION,
    time_to_overflow_min DOUBLE PRECISION,
    time_to_overflow_uncertainty_min DOUBLE PRECISION,
    quality_flag TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    level_state TEXT NOT NULL,
    battery_mv INTEGER,
    temp_c DOUBLE PRECISION,
    rain_tips INTEGER NOT NULL DEFAULT 0,
    rssi INTEGER,
    snr DOUBLE PRECISION,
    PRIMARY KEY (site_id, ts)
);
SELECT create_hypertable('readings', 'ts', if_not_exists => TRUE);

CREATE MATERIALIZED VIEW IF NOT EXISTS readings_15m
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('15 minutes', ts) AS bucket,
    site_id,
    AVG(water_level_mm) AS avg_level_mm,
    MAX(water_level_mm) AS max_level_mm,
    AVG(capacity_pct) AS avg_capacity_pct,
    SUM(rain_tips) AS total_rain_tips,
    MIN(battery_mv) AS min_battery_mv,
    AVG(confidence) AS avg_confidence
FROM readings
WHERE quality_flag IN ('good', 'noisy_foam')
GROUP BY bucket, site_id
WITH NO DATA;

CREATE MATERIALIZED VIEW IF NOT EXISTS readings_hourly
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('1 hour', ts) AS bucket,
    site_id,
    AVG(water_level_mm) AS avg_level_mm,
    MAX(water_level_mm) AS max_level_mm,
    MAX(capacity_pct) AS max_capacity_pct,
    SUM(rain_tips) AS total_rain_tips,
    MIN(battery_mv) AS min_battery_mv
FROM readings
WHERE quality_flag IN ('good', 'noisy_foam')
GROUP BY bucket, site_id
WITH NO DATA;

SELECT add_retention_policy('raw_uplinks', INTERVAL '180 days', if_not_exists => TRUE);
SELECT add_retention_policy('readings', INTERVAL '730 days', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_id TEXT NOT NULL,
    details JSONB NOT NULL
);

CREATE OR REPLACE FUNCTION prevent_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is immutable';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log;
CREATE TRIGGER audit_log_no_update
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
