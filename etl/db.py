from contextlib import contextmanager
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_REPEATABLE_READ
from .config import TIMEZONE


@contextmanager
def connect(cfg, snapshot=False, autocommit=False):
    """snapshot=True -> REPEATABLE READ + READ ONLY: one consistent view of the OLTP."""
    conn = psycopg2.connect(**cfg)
    try:
        if snapshot:
            conn.set_session(isolation_level=ISOLATION_LEVEL_REPEATABLE_READ, readonly=True)
        conn.autocommit = autocommit
        with conn.cursor() as cur:
            cur.execute("SET TIME ZONE %s", (TIMEZONE,))
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()