import csv
import io
from .config import COPY_BATCH_ROWS
from .db import connect


class StagingWriter:
    """Streams rows into staging with COPY - never materialises the full dataset."""

    def __init__(self, dw_cfg, batch_rows=COPY_BATCH_ROWS):
        self.cfg = dw_cfg
        self.batch = batch_rows

    @staticmethod
    def _buffer():
        buf = io.StringIO()
        return buf, csv.writer(buf, lineterminator="\n")

    @staticmethod
    def _flush(cur, table, columns, buf):
        buf.seek(0)
        cur.copy_expert(
            f"COPY {table} ({','.join(columns)}) FROM STDIN WITH (FORMAT csv)", buf)

    def copy(self, table, columns, rows):
        total = 0
        with connect(self.cfg, autocommit=True) as conn, conn.cursor() as cur:
            buf, writer = self._buffer()
            n = 0
            for row in rows:
                writer.writerow(row)
                n += 1
                if n >= self.batch:
                    self._flush(cur, table, columns, buf)
                    total += n
                    buf, writer = self._buffer()
                    n = 0
            if n:
                self._flush(cur, table, columns, buf)
                total += n
        return total

    def truncate(self, tables):
        with connect(self.cfg, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE " + ", ".join(tables))