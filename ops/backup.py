#!/usr/bin/env python3
"""Daily pg_dump (custom format) + row counts from ONE exported snapshot."""
import os
import subprocess
from datetime import datetime
from pathlib import Path

DB = os.getenv("PGDATABASE", "dw_db")
BD = Path(os.getenv("BACKUP_DIR", "/backups"))
KEEP_D = int(os.getenv("BACKUP_KEEP_DAILY", "14"))
KEEP_W = int(os.getenv("BACKUP_KEEP_WEEKLY", "8"))
END = "__END__"

# partition parents (relkind 'p') count their children; skip the children themselves
LIST_SQL = ("SELECT n.nspname||'.'||c.relname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname IN ('dw','etl','mart') "
            "AND c.relkind IN ('r','p','m') AND NOT c.relispartition ORDER BY 1")


def psql(sql, db=None):
    return subprocess.run(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
                           "-d", db or DB, "-c", sql],
                          check=True, capture_output=True, text=True).stdout


def log(status, message, rows=0):
    psql("INSERT INTO etl.etl_log (run_id, job_name, source_name, status, ended_at,"
         " rows_loaded, message) VALUES (gen_random_uuid(),'backup','" + DB + "','"
         + status + "', now(), " + str(rows) + ", '" + message.replace("'", "''") + "')")


def read_until_end(p):
    out = []
    while True:
        line = p.stdout.readline()
        if not line:
            raise RuntimeError("psql closed unexpectedly")
        line = line.strip()
        if line.split("|")[0] == END:
            return out
        if line:
            out.append(line)


def main():
    daily, weekly = BD / "daily", BD / "weekly"
    daily.mkdir(parents=True, exist_ok=True)
    weekly.mkdir(parents=True, exist_ok=True)
    dump = daily / f"{DB}_{datetime.now():%Y%m%d_%H%M%S}.dump"

    # Hold a REPEATABLE READ transaction open and export its snapshot, so the
    # dump and the counts describe exactly the same instant.
    p = subprocess.Popen(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", DB],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, bufsize=1)
    try:
        p.stdin.write("BEGIN ISOLATION LEVEL REPEATABLE READ;\n"
                      "SELECT pg_export_snapshot();\n")
        p.stdin.flush()
        snap = p.stdout.readline().strip()
        if not snap:
            raise RuntimeError("pg_export_snapshot returned nothing")

        subprocess.run(["pg_dump", "-Fc", "--exclude-schema=staging",
                        f"--snapshot={snap}", "-f", str(dump), DB], check=True)

        p.stdin.write(LIST_SQL + f";\nSELECT '{END}';\n")
        p.stdin.flush()
        tables = read_until_end(p)

        union = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM {t}" for t in tables)
        p.stdin.write(union + f";\nSELECT '{END}', 0;\n")
        p.stdin.flush()
        counts = dict(line.split("|") for line in read_until_end(p))
        p.stdin.write("COMMIT;\n")
        p.stdin.flush()
    finally:
        p.stdin.close()
        p.wait()

    dump.with_suffix(".counts").write_text(
        "".join(f"{t}|{counts[t]}\n" for t in tables))

    if datetime.now().weekday() == 6:          # Sunday -> weekly copy
        for src in (dump, dump.with_suffix(".counts")):
            (weekly / src.name).write_bytes(src.read_bytes())

    for folder, keep in ((daily, KEEP_D), (weekly, KEEP_W)):
        old = sorted(folder.glob("*.dump"),
                     key=lambda x: x.stat().st_mtime, reverse=True)[keep:]
        for f in old:
            f.unlink(missing_ok=True)
            f.with_suffix(".counts").unlink(missing_ok=True)

    total = sum(int(v) for v in counts.values())
    size = dump.stat().st_size
    log("success", f"{dump.name} {size} bytes, {len(tables)} tables", total)
    print(f"backup OK: {dump.name} ({size:,} bytes), {len(tables)} tables, {total:,} rows")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        try:
            log("failed", str(exc)[:2000])
        except Exception:
            pass
        print(f"backup FAILED: {exc}")
        raise SystemExit(1)