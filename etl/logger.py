import uuid
from contextlib import contextmanager
from psycopg2.extras import Json
from .db import connect


class EtlLogger:
    """Writes etl_log / etl_reject / etl_file. Watermarks promote only on success."""

    def __init__(self, dw_cfg, run_id=None):
        self.cfg = dw_cfg
        self.run_id = run_id or str(uuid.uuid4())
        self._pending = {}

    @contextmanager
    def job(self, job_name, source_name=None):
        stats = {"extracted": 0, "loaded": 0, "rejected": 0}
        with connect(self.cfg, autocommit=True) as c, c.cursor() as cur:
            cur.execute("""INSERT INTO etl.etl_log (run_id, job_name, source_name, status)
                           VALUES (%s,%s,%s,'running') RETURNING log_id""",
                        (self.run_id, job_name, source_name))
            log_id = cur.fetchone()[0]
        try:
            yield stats
        except Exception as exc:
            self._finish(log_id, "failed", stats, str(exc)[:4000])
            raise
        else:
            self._finish(log_id, "success", stats)

    def _finish(self, log_id, status, stats, message=None):
        with connect(self.cfg, autocommit=True) as c, c.cursor() as cur:
            cur.execute("""UPDATE etl.etl_log
                              SET ended_at=now(), status=%s, rows_extracted=%s,
                                  rows_loaded=%s, rows_rejected=%s, message=%s
                            WHERE log_id=%s""",
                        (status, stats["extracted"], stats["loaded"],
                         stats["rejected"], message, log_id))

    def reject(self, job_name, source_name, business_key, reason, raw=None):
        with connect(self.cfg, autocommit=True) as c, c.cursor() as cur:
            cur.execute("""INSERT INTO etl.etl_reject
                           (run_id, job_name, source_name, business_key, reason, raw_data)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        (self.run_id, job_name, source_name,
                         str(business_key)[:255], reason, Json(raw) if raw else None))

    def get_watermark(self, source_name):
        with connect(self.cfg) as c, c.cursor() as cur:
            cur.execute("SELECT last_watermark FROM etl.etl_watermark WHERE source_name=%s",
                        (source_name,))
            row = cur.fetchone()
            return row[0] if row else None

    def propose_watermark(self, source_name, ts):
        if ts is not None:
            self._pending[source_name] = ts

    def promote_watermarks(self):
        if not self._pending:
            return 0
        with connect(self.cfg) as c, c.cursor() as cur:
            for name, ts in self._pending.items():
                cur.execute("""INSERT INTO etl.etl_watermark (source_name, last_watermark)
                               VALUES (%s,%s)
                               ON CONFLICT (source_name) DO UPDATE
                                 SET last_watermark = EXCLUDED.last_watermark,
                                     updated_at = now()""", (name, ts))
        n = len(self._pending)
        self._pending.clear()
        return n

    def file_state(self, file_name):
        with connect(self.cfg) as c, c.cursor() as cur:
            cur.execute("SELECT file_hash FROM etl.etl_file WHERE file_name=%s", (file_name,))
            row = cur.fetchone()
            return row[0] if row else None

    def mark_file(self, file_name, file_hash, vendor, rows, archive_path=None):
        with connect(self.cfg, autocommit=True) as c, c.cursor() as cur:
            cur.execute("""INSERT INTO etl.etl_file
                           (file_name, file_hash, vendor, rows_loaded, archive_path, processed_at)
                           VALUES (%s,%s,%s,%s,%s,now())
                           ON CONFLICT (file_name) DO UPDATE
                             SET file_hash=EXCLUDED.file_hash, vendor=EXCLUDED.vendor,
                                 rows_loaded=EXCLUDED.rows_loaded,
                                 archive_path=EXCLUDED.archive_path, processed_at=now()""",
                        (file_name, file_hash, vendor, rows, archive_path))