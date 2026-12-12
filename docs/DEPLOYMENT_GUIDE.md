# Backend Deployment & Hardening Guide

## 1. TLS & Reverse Proxy
- Never expose Uvicorn directly on public port 80/443. Terminate TLS 1.3 behind **Caddy** or **Nginx** with HSTS and strict request size limits (`client_max_body_size 256k`).
- Bind backend to `127.0.0.1:8000` (as configured in `docker-compose.yml`).

## 2. Secrets & Least-Privilege Database
- Supply all secrets via environment variables (never commit `.env`):
  - `NEERMATTAM_INGEST_SECRET`
  - `NEERMATTAM_JWT_SECRET`
  - `NEERMATTAM_DOWNLINK_SECRET`
  - `NEERMATTAM_ADMIN_PASS`, `NEERMATTAM_MAINTAINER_PASS`, `NEERMATTAM_VOLUNTEER_PASS`
- On PostgreSQL / TimescaleDB, create a separate runtime role with `SELECT, INSERT, UPDATE` on operational tables and `INSERT` only on `audit_log` (enforced further by `audit_log_no_update` trigger).

## 3. MQTT Broker & Network Server Protection
- Enable TLS (`8883`) and per-node username/password + topic ACLs (`neermattam/v1/nodes/<dev_eui>/uplink` write-only for nodes; subscribe-only for backend).
- Authenticate ChirpStack / TTS HTTP webhooks with `X-Neermattam-Signature` (HMAC-SHA256).

## 4. Backups & Tested Restore
- Run `python scripts/backup_restore_test.py --db data/neermattam.db --out backups/` daily to create an online SQLite WAL consistent backup (`sqlite3.Connection.backup`) and automatically verify integrity (`PRAGMA integrity_check`) on a restored temporary copy.
