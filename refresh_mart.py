from etl.config import DW_DB
from etl.db import connect
from etl.logger import EtlLogger

logger = EtlLogger(DW_DB)
print(f"run_id = {logger.run_id}")
with logger.job("refresh_mart", "mart") as stats:
    with connect(DW_DB, autocommit=True) as c, c.cursor() as cur:
        for mv in ("mart.mv_revenue_monthly", "mart.mv_channel_perf"):
            cur.execute(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {mv}")
            cur.execute(f"SELECT count(*) FROM {mv}")
            n = cur.fetchone()[0]
            stats["loaded"] += n
            print(f"  {mv}: {n:,} rows")
print("mart refreshed")