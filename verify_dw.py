#!/usr/bin/env python3
"""Independent verification of the warehouse (16 checks). Exit 1 on any failure."""
from decimal import Decimal
from etl.config import DW_DB
from etl.db import connect
from reconcile_daily import oltp_totals, dw_totals


def scalar(sql, cfg=DW_DB):
    with connect(cfg) as c, c.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


CHECKS = [
    ("date_spine_2013_2029",
     "SELECT (SELECT count(*) FROM dw.dim_date WHERE date_key > 0) = 6209"),
    ("unknown_members_present",
     """SELECT (SELECT count(*) FROM dw.dim_date      WHERE date_key      = -1) = 1
           AND (SELECT count(*) FROM dw.dim_property  WHERE property_key  = -1) = 1
           AND (SELECT count(*) FROM dw.dim_room_type WHERE room_type_key = -1) = 1
           AND (SELECT count(*) FROM dw.dim_channel   WHERE channel_key   = -1) = 1
           AND (SELECT count(*) FROM dw.dim_guest     WHERE guest_key     = -1) = 1"""),
    ("no_unknown_fact_keys",
     """SELECT count(*) = 0 FROM dw.fact_reservation
         WHERE property_key=-1 OR room_type_key=-1 OR channel_key=-1 OR guest_key=-1
            OR booking_date_key=-1 OR check_in_date_key=-1 OR check_out_date_key=-1"""),
    ("date_order_valid",
     """SELECT count(*) = 0 FROM dw.fact_reservation
         WHERE check_in_date_key > 0 AND check_out_date_key > 0
           AND check_out_date_key <= check_in_date_key"""),
    ("no_overbooking",
     "SELECT count(*) = 0 FROM dw.fact_daily_room_occupancy WHERE rooms_sold > rooms_available"),
    ("no_negative_amounts",
     """SELECT (SELECT count(*) FROM dw.fact_revenue WHERE amount_idr < 0) = 0
           AND (SELECT count(*) FROM dw.fact_daily_room_occupancy WHERE room_revenue_idr < 0) = 0
           AND (SELECT count(*) FROM dw.fact_reservation
                 WHERE total_amount_idr < 0 OR commission_amount_idr < 0) = 0"""),
    ("no_revenue_orphans",
     """SELECT count(*) = 0 FROM dw.fact_revenue r
         LEFT JOIN dw.fact_reservation f ON f.reservation_id = r.reservation_id
        WHERE r.reservation_id IS NULL OR f.reservation_id IS NULL"""),
    ("room_nights_match_revenue_rows",
     """WITH rev AS (SELECT reservation_id, count(*) n FROM dw.fact_revenue
                      WHERE revenue_category='room' GROUP BY 1)
        SELECT count(*) = 0 FROM dw.fact_reservation f
        LEFT JOIN rev ON rev.reservation_id = f.reservation_id
        WHERE NOT f.is_cancelled AND NOT f.is_no_show
          AND f.room_nights <> coalesce(rev.n, 0)"""),
    ("occupancy_revenue_drill_across",
     """SELECT (SELECT round(sum(room_revenue_idr),2) FROM dw.fact_daily_room_occupancy)
             = (SELECT round(sum(amount_idr),2) FROM dw.fact_revenue
                 WHERE revenue_category='room')"""),
    ("partition_routing_clean",
     """SELECT (SELECT count(*) FROM dw.fact_reservation_default WHERE check_in_date_key > 0) = 0
           AND (SELECT count(*) FROM dw.fact_daily_room_occupancy_default WHERE date_key > 0) = 0
           AND (SELECT count(*) FROM dw.fact_revenue_default WHERE date_key > 0) = 0"""),
    ("no_pii_columns",
     """SELECT count(*) = 0 FROM information_schema.columns
         WHERE table_schema IN ('dw','staging')
           AND column_name IN ('email','full_name','phone')"""),
    ("guest_hash_shape",
     "SELECT count(*) = 0 FROM dw.dim_guest WHERE length(btrim(guest_hash)) <> 64"),
    ("kpi_target_ranges",
     """SELECT count(*) = 0 FROM dw.fact_kpi_target
         WHERE target_occupancy NOT BETWEEN 0 AND 1 OR target_revenue_idr < 0"""),
    ("rate_card_seasons_valid",
     """SELECT count(*) = 0 FROM dw.ref_rate_card
         WHERE season NOT IN ('low','high','peak') OR rate_idr < 0"""),
]


def main():
    failed = []
    for name, sql in CHECKS:
        ok = bool(scalar(sql))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failed.append(name)

    o, d = oltp_totals(), dw_totals()
    ok = o["reservations"] == d["reservations"]
    print(f"  {'PASS' if ok else 'FAIL'}  oltp_reservation_count "
          f"(OLTP={o['reservations']}, DW={d['reservations']})")
    if not ok:
        failed.append("oltp_reservation_count")

    ok = all(o[k] == d[k] for k in ("sold_nights", "room_revenue", "fnb_revenue"))
    print(f"  {'PASS' if ok else 'FAIL'}  oltp_sold_nights_and_revenue_values")
    if not ok:
        failed.append("oltp_sold_nights_and_revenue_values")
        for k in ("sold_nights", "room_revenue", "fnb_revenue"):
            print(f"        {k}: OLTP={o[k]} DW={d[k]}")

    total = len(CHECKS) + 2
    print(f"\nverify_dw: {total - len(failed)}/{total} passed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()