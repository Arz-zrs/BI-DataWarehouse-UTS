#!/usr/bin/env python3
"""Nightly: 3-day watermark-free sweep, full DQ, OLTP<->DW reconciliation, backup health."""
import traceback
from datetime import timedelta
from decimal import Decimal
from etl.config import DW_DB, PMS_DB, PMS_SCHEMAS
from etl.db import connect
from etl.logger import EtlLogger
from etl.staging import StagingWriter
from etl.preflight import require_tables
from etl.extractors.pms import PmsExtractor
from etl.transform import Transformer
from etl.load_dims import DimensionLoader
from etl.load_facts import FactLoader
from etl.dq import DataQuality
from etl.cleanup import clear_staging
from etl.notify import send_alert
from etl.util import now_local


def staging_bounds():
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute("""SELECT min(d), max(d) FROM (
                         SELECT stay_date AS d FROM staging.pms_stay
                         UNION ALL
                         SELECT txn_date FROM staging.pms_fnb_transaction) x""")
        return cur.fetchone()


def oltp_totals():
    """Aggregate the OLTP inside ONE snapshot, bounded by that snapshot's now()."""
    t = {"reservations": 0, "sold_nights": 0,
         "room_revenue": Decimal(0), "fnb_revenue": Decimal(0)}
    with connect(PMS_DB, snapshot=True) as src, src.cursor() as cur:
        cur.execute("SELECT now()::timestamp")
        until = cur.fetchone()[0]
        for s in PMS_SCHEMAS:
            cur.execute(f"SELECT count(*) FROM {s}.reservation WHERE updated_at <= %s",
                        (until,))
            t["reservations"] += cur.fetchone()[0]
            cur.execute(f"""SELECT count(*), coalesce(sum(st.rate_applied), 0)
                              FROM {s}.stay st
                              JOIN {s}.reservation r USING (reservation_id)
                             WHERE r.status NOT IN ('cancelled','no_show')
                               AND r.updated_at <= %s""", (until,))
            n, amt = cur.fetchone()
            t["sold_nights"] += n
            t["room_revenue"] += amt
            cur.execute(f"""SELECT coalesce(sum(f.amount), 0)
                              FROM {s}.fnb_transaction f
                              JOIN {s}.reservation r USING (reservation_id)
                             WHERE r.status NOT IN ('cancelled','no_show')
                               AND r.updated_at <= %s""", (until,))
            t["fnb_revenue"] += cur.fetchone()[0]
    return t


def dw_totals():
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute("""SELECT
            (SELECT count(*) FROM dw.fact_reservation),
            (SELECT coalesce(sum(rooms_sold),0) FROM dw.fact_daily_room_occupancy),
            (SELECT coalesce(sum(amount_idr),0) FROM dw.fact_revenue WHERE revenue_category='room'),
            (SELECT coalesce(sum(amount_idr),0) FROM dw.fact_revenue WHERE revenue_category='fnb')""")
        n, nights, room, fnb = cur.fetchone()
    return {"reservations": n, "sold_nights": int(nights),
            "room_revenue": Decimal(room).quantize(Decimal("0.01")),
            "fnb_revenue": Decimal(fnb).quantize(Decimal("0.01"))}


def main():
    logger = EtlLogger(DW_DB)
    writer = StagingWriter(DW_DB)
    print(f"run_id = {logger.run_id}")
    require_tables(DW_DB)

    today = now_local().date()
    sweep = (today - timedelta(days=3), today)
    pms = PmsExtractor(writer, logger)
    with logger.job("reconcile_reference", "pms") as stats:
        stats["extracted"] = pms.extract_reference()

    # 1. late corrections: ignore the watermark, re-pull the last 3 days in full
    with logger.job("reconcile_sweep", "pms") as stats:
        stats["extracted"] = pms.reextract_window(*sweep)
    print(f"[sweep] {sweep[0]} .. {sweep[1]}")

    # widen to every date the swept reservations touch, then re-pull that range
    b_from, b_to = staging_bounds()
    window = sweep
    if b_from is not None and (b_from, b_to) != sweep:
        with logger.job("reconcile_widen", "pms") as stats:
            stats["extracted"] = pms.reextract_window(b_from, b_to)
        window = (b_from, b_to)
    print(f"[window] {window[0]} .. {window[1]}")

    tf = Transformer(DW_DB, logger)
    with logger.job("transform", "staging") as stats:
        r = tf.run_all()
        stats["loaded"], stats["rejected"] = sum(r.values()), tf.rejected

    dl = DimensionLoader(DW_DB, logger)
    with logger.job("load_dims", "dims") as stats:
        r = dl.load_all()
        stats["loaded"], stats["rejected"] = sum(r.values()), dl.rejected

    fl = FactLoader(DW_DB, logger)
    with logger.job("load_facts", "dw") as stats:
        r = fl.run_all(*window)
        stats["loaded"], stats["rejected"] = sum(r.values()), fl.rejected

    # 2. full-scope data quality
    print("[dq full]")
    _, failures = DataQuality(DW_DB, logger).run(scope="full")
    if failures:
        raise RuntimeError("DQ failed: " + "; ".join(f"{n} ({m})" for n, m in failures))

    # 3. OLTP <-> DW reconciliation
    with logger.job("reconcile_oltp_dw", "pms|dw") as stats:
        o, d = oltp_totals(), dw_totals()
        diffs = {}
        for k in o:
            a, b = o[k], d[k]
            if isinstance(a, Decimal):
                a = a.quantize(Decimal("0.01"))
            if a != b:
                diffs[k] = (str(a), str(b))
            print(f"  {k:14s} OLTP={a}  DW={b}")
        stats["rejected"] = len(diffs)
        if diffs:
            raise RuntimeError(f"reconciliation mismatch: {diffs}")

    # 4. backup health: a successful dump within 36 hours
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute("""SELECT count(*) FROM etl.etl_log
                        WHERE job_name='backup' AND status='success'
                          AND ended_at > now() - interval '36 hours'""")
        recent = cur.fetchone()[0]
    if recent == 0:
        raise RuntimeError("no successful backup in the last 36 hours")
    print(f"[backup health] {recent} successful backup(s) in 36h")

    n = clear_staging(DW_DB)
    print(f"[cleanup] {n} staging tables truncated")
    print("reconcile OK")


if __name__ == "__main__":
    lg = EtlLogger(DW_DB)
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        print(tb)
        try:
            send_alert(f"[Nusantara ETL] reconcile {lg.run_id} FAILED", tb)
        except Exception as exc:
            print(f"alert delivery failed: {exc}")
        raise SystemExit(1)