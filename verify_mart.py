#!/usr/bin/env python3
"""Independent verification of the mart layer (14 checks). Exit 1 on any failure."""
import os
import psycopg2
from etl.config import DW_DB
from etl.db import connect


def scalar(sql):
    with connect(DW_DB) as c, c.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


CHECKS = [
    ("occupancy_view_grain",
     """SELECT (SELECT count(*) FROM mart.v_occupancy_daily)
             = (SELECT count(DISTINCT (date_key, property_key))
                  FROM dw.fact_daily_room_occupancy WHERE property_key > 0)"""),
    ("occupancy_view_unique",
     """SELECT count(*) = 0 FROM (
            SELECT full_date, property_key FROM mart.v_occupancy_daily
            GROUP BY 1,2 HAVING count(*) > 1) x"""),
    ("revpar_identity",
     """SELECT count(*) = 0 FROM mart.v_occupancy_daily
         WHERE revpar IS NOT NULL AND occupancy IS NOT NULL AND adr IS NOT NULL
           AND abs(revpar - occupancy * adr) > 0.000001"""),
    ("occupancy_bounds",
     "SELECT count(*) = 0 FROM mart.v_occupancy_daily WHERE occupancy NOT BETWEEN 0 AND 1"),
    ("adr_nonnegative",
     "SELECT count(*) = 0 FROM mart.v_occupancy_daily WHERE adr < 0"),
    ("kpi_view_grain",
     """SELECT count(*) = 0 FROM (
            SELECT month_start, property_code FROM mart.v_kpi_vs_target
            GROUP BY 1,2 HAVING count(*) > 1) x"""),
    ("target_bounds",
     """SELECT count(*) = 0 FROM mart.v_kpi_vs_target
         WHERE target_occupancy IS NOT NULL AND target_occupancy NOT BETWEEN 0 AND 1"""),
    ("revenue_view_matches_fact",
     """SELECT (SELECT round(sum(total_revenue_idr),2) FROM mart.v_revenue_monthly)
             = (SELECT round(sum(amount_idr),2) FROM dw.fact_revenue)"""),
    ("mv_revenue_matches_view",
     """SELECT (SELECT round(sum(total_revenue_idr),2) FROM mart.mv_revenue_monthly)
             = (SELECT round(sum(total_revenue_idr),2) FROM mart.v_revenue_monthly)"""),
    ("channel_commission_matches_fact",
     """SELECT (SELECT round(sum(commission_idr),2) FROM mart.v_channel_perf)
             = (SELECT round(sum(commission_amount_idr),2) FROM dw.fact_reservation)"""),
    ("mv_channel_matches_view",
     """SELECT (SELECT round(sum(commission_idr),2) FROM mart.mv_channel_perf)
             = (SELECT round(sum(commission_idr),2) FROM mart.v_channel_perf)"""),
    ("cancellation_rate_bounds",
     """SELECT count(*) = 0 FROM mart.v_channel_perf
         WHERE cancellation_rate NOT BETWEEN 0 AND 1 OR no_show_rate NOT BETWEEN 0 AND 1"""),
]


def bi_reader_probe():
    cfg = dict(DW_DB)
    cfg.update(user=os.getenv("BI_DB_USER"), password=os.getenv("BI_DB_PASS"))
    results = []
    conn = psycopg2.connect(**cfg)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM mart.v_occupancy_daily")
            results.append(("bi_reader_can_read_mart", cur.fetchone()[0] > 0))
        conn.rollback()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM dw.fact_reservation")
            results.append(("bi_reader_denied_dw", False))
        except psycopg2.errors.InsufficientPrivilege:
            conn.rollback()
            results.append(("bi_reader_denied_dw", True))
    finally:
        conn.close()
    return results


def main():
    failed = []
    for name, sql in CHECKS:
        ok = bool(scalar(sql))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failed.append(name)
    for name, ok in bi_reader_probe():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failed.append(name)

    total = len(CHECKS) + 2
    print(f"\nverify_mart: {total - len(failed)}/{total} passed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()