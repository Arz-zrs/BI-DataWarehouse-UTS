#!/usr/bin/env python3
"""Single sequential orchestrator: extract -> transform -> dims -> facts -> DQ -> cleanup."""
import fcntl
import traceback
from datetime import timedelta
from etl.config import DW_DB
from etl.db import connect
from etl.util import now_local
from etl.logger import EtlLogger
from etl.staging import StagingWriter
from etl.preflight import require_tables
from etl.extractors.pms import PmsExtractor
from etl.extractors.files import CsvExtractor, ExcelExtractor
from etl.extractors.api import WeatherApiExtractor, FxApiExtractor
from etl.transform import Transformer
from etl.load_dims import DimensionLoader
from etl.load_facts import FactLoader
from etl.dq import DataQuality
from etl.cleanup import clear_staging
from etl.notify import send_alert

LOCK_PATH = "/tmp/nusantara_etl.lock"


def main():
    logger = EtlLogger(DW_DB)
    writer = StagingWriter(DW_DB)
    print(f"run_id = {logger.run_id}")

    require_tables(DW_DB)

    # 1. EXTRACT
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM etl.etl_watermark "
                    "WHERE source_name LIKE 'pms:%'")
        had_watermarks = cur.fetchone()[0] > 0

    pms = PmsExtractor(writer, logger)
    for job, ex in [("extract_pms", pms),
                    ("extract_csv", CsvExtractor(writer, logger)),
                    ("extract_xlsx", ExcelExtractor(writer, logger)),
                    ("extract_weather", WeatherApiExtractor(writer, logger)),
                    ("extract_fx", FxApiExtractor(writer, logger))]:
        print(f"[{job}]")
        with logger.job(job, ex.name) as stats:
            stats["extracted"] = ex.extract()
        print(f"  -> {stats['extracted']:,} rows")

    if had_watermarks:
        with connect(DW_DB) as c, c.cursor() as cur:
            cur.execute("""SELECT min(d), max(d) FROM (
                             SELECT stay_date AS d FROM staging.pms_stay
                             UNION ALL
                             SELECT txn_date FROM staging.pms_fnb_transaction) x""")
            b_from, b_to = cur.fetchone()
        if b_from is None:
            fact_window = (None, None)
        else:
            with logger.job("reextract_window", "pms") as stats:
                stats["extracted"] = pms.reextract_window(b_from, b_to)
            print(f"[reextract_window] {b_from} .. {b_to}")
            fact_window = (b_from, b_to)
    else:
        fact_window = (None, None)

    # 2. TRANSFORM
    print("[transform]")
    tf = Transformer(DW_DB, logger)
    with logger.job("transform", "staging") as stats:
        r = tf.run_all()
        stats["loaded"], stats["rejected"] = sum(r.values()), tf.rejected

    # 3. DIMENSIONS FIRST — facts need valid surrogate keys
    print("[load_dims]")
    dl = DimensionLoader(DW_DB, logger)
    with logger.job("load_dims", "dims") as stats:
        r = dl.load_all()
        stats["loaded"], stats["rejected"] = sum(r.values()), dl.rejected

    # 4. FACTS
    print("[load_facts]")
    fl = FactLoader(DW_DB, logger)
    with logger.job("load_facts", "dw") as stats:
        r = fl.run_all(*fact_window)
        stats["loaded"], stats["rejected"] = sum(r.values()), fl.rejected

    # 5. DATA QUALITY (batch scope)
    print("[dq]")
    _, failures = DataQuality(DW_DB, logger).run(scope="batch")
    if failures:
        raise RuntimeError("DQ failed: " + "; ".join(f"{n} ({m})" for n, m in failures))

    # 6. CLEAR STAGING only now
    n = clear_staging(DW_DB)
    print(f"[cleanup] {n} staging tables truncated")

    # 7. PROMOTE WATERMARKS only after everything succeeded
    print(f"Watermarks promoted: {logger.promote_watermarks()}")
    print("ETL run OK")


if __name__ == "__main__":
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lg = EtlLogger(DW_DB)
        with connect(DW_DB, autocommit=True) as c, c.cursor() as cur:
            cur.execute("""INSERT INTO etl.etl_log
                           (run_id, job_name, source_name, status, ended_at, message)
                           VALUES (%s,'run_etl','orchestrator','skipped',now(),
                                   'another run holds the lock')""", (lg.run_id,))
        print("Another ETL run is active — skipped.")
        raise SystemExit(0)

    lg = EtlLogger(DW_DB)
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        print(tb)
        try:
            send_alert(f"[Nusantara ETL] run {lg.run_id} FAILED", tb)
        except Exception as mail_exc:
            print(f"alert delivery failed: {mail_exc}")
        raise SystemExit(1)