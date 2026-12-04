from .db import connect


def clear_staging(dw_cfg):
    """Runs only after load + DQ succeed. etl.* (logs, watermarks, fx, maps) is kept."""
    with connect(dw_cfg, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'staging' ORDER BY 1")
        tables = [r[0] for r in cur.fetchall()]
        if tables:
            cur.execute("TRUNCATE " + ", ".join(f"staging.{t}" for t in tables))
    return len(tables)