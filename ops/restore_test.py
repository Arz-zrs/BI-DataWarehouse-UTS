#!/usr/bin/env python3
"""Monthly: restore newest dump into a temp DB, compare counts, drop it."""
import os
import subprocess
from datetime import datetime
from pathlib import Path

DB = os.getenv("PGDATABASE", "dw_db")
BD = Path(os.getenv("BACKUP_DIR", "/backups"))


def psql(sql, db=None):
    return subprocess.run(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
                           "-d", db or DB, "-c", sql],
                          check=True, capture_output=True, text=True).stdout


def log(status, message):
    psql("INSERT INTO etl.etl_log (run_id, job_name, source_name, status, ended_at, message)"
         " VALUES (gen_random_uuid(),'restore_test','" + DB + "','" + status + "', now(), '"
         + message.replace("'", "''") + "')")


def main():
    dumps = sorted((BD / "daily").glob("*.dump"), key=lambda p: p.stat().st_mtime)
    if not dumps:
        raise RuntimeError("no dump available")
    newest = dumps[-1]
    expected = dict(l.split("|") for l in
                    newest.with_suffix(".counts").read_text().splitlines())

    tmp = f"restore_test_{datetime.now():%Y%m%d_%H%M%S}"
    psql(f"CREATE DATABASE {tmp}", db="postgres")
    try:
        subprocess.run(["pg_restore", "-d", tmp, "--exit-on-error", str(newest)],
                       check=True)
        union = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM {t}" for t in expected)
        actual = dict(l.split("|") for l in psql(union, db=tmp).splitlines())
        bad = {t: (expected[t], actual.get(t)) for t in expected
               if str(actual.get(t)) != str(expected[t])}
        if bad:
            raise RuntimeError(f"row-count mismatch: {bad}")
        print(f"restore test OK: {newest.name}, {len(expected)} tables match")
        log("success", f"{newest.name}: {len(expected)} tables match")
    finally:
        psql(f"DROP DATABASE {tmp} WITH (FORCE)", db="postgres")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        try:
            log("failed", str(exc)[:2000])
        except Exception:
            pass
        print(f"restore test FAILED: {exc}")
        raise SystemExit(1)