"""Online database backup + automated restore integrity verification."""

from __future__ import annotations

import argparse
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_and_verify(db_path: str | Path, backup_dir: str | Path) -> Path:
    src = Path(db_path)
    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = out_dir / f"neermattam_backup_{stamp}.db"

    s_conn = sqlite3.connect(src)
    d_conn = sqlite3.connect(dest)
    try:
        s_conn.backup(d_conn)
    finally:
        d_conn.close()
        s_conn.close()

    # Test restore copy integrity
    restore_probe = out_dir / f"_verify_restore_{stamp}.db"
    shutil.copy2(dest, restore_probe)
    r_conn = sqlite3.connect(restore_probe)
    try:
        check = r_conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Restored DB failed integrity check: {check}")
    finally:
        r_conn.close()
        restore_probe.unlink(missing_ok=True)

    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description="Backup Neermattam SQLite DB and verify restore integrity")
    parser.add_argument("--db", default="data/neermattam.db")
    parser.add_argument("--out", default="backups")
    args = parser.parse_args()
    out = backup_and_verify(args.db, args.out)
    print(f"Verified backup created: {out}")


if __name__ == "__main__":
    main()
