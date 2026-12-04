from .db import connect

# (name, blocking) — informational checks never fail the run
CHECKS = [
    ("dq_unknown_keys",            True),
    ("dq_date_order",              True),
    ("dq_overbooking",             True),
    ("dq_negative_amount",         True),
    ("dq_revenue_orphans",         True),
    ("dq_room_nights_vs_revenue",  True),
    ("dq_ota_without_commission",  False),
]


class DataQuality:
    """scope='batch' limits checks to this run's rows; 'full' scans everything."""

    def __init__(self, dw_cfg, logger):
        self.cfg = dw_cfg
        self.logger = logger
        self.kfrom = self.kto = None

    def _bounds(self):
        with connect(self.cfg) as c, c.cursor() as cur:
            cur.execute("""SELECT min(d), max(d) FROM (
                             SELECT stay_date AS d FROM staging.c_stay
                             UNION ALL SELECT txn_date FROM staging.c_fnb) x""")
            a, b = cur.fetchone()
        if a is None:
            return None, None
        return int(a.strftime("%Y%m%d")), int(b.strftime("%Y%m%d"))

    def _res_join(self, scope):
        return ("JOIN staging.c_res_key k ON k.reservation_id = f.reservation_id"
                if scope == "batch" else "")

    def _win(self, scope, alias):
        if scope == "batch" and self.kfrom is not None:
            return f"AND {alias}.date_key BETWEEN {self.kfrom} AND {self.kto}"
        return ""

    def _sql(self, name, scope):
        rj = self._res_join(scope)

        if name == "dq_unknown_keys":
            return f"""SELECT count(*) FROM dw.fact_reservation f {rj}
                WHERE f.property_key = -1 OR f.room_type_key = -1
                   OR f.channel_key = -1 OR f.guest_key = -1
                   OR f.booking_date_key = -1 OR f.check_in_date_key = -1
                   OR f.check_out_date_key = -1"""

        if name == "dq_date_order":
            return f"""SELECT count(*) FROM dw.fact_reservation f {rj}
                WHERE f.check_in_date_key > 0 AND f.check_out_date_key > 0
                  AND f.check_out_date_key <= f.check_in_date_key"""

        if name == "dq_overbooking":
            return f"""SELECT count(*) FROM dw.fact_daily_room_occupancy o
                WHERE o.rooms_sold > o.rooms_available {self._win(scope, 'o')}"""

        if name == "dq_negative_amount":
            return f"""SELECT
                  (SELECT count(*) FROM dw.fact_revenue r
                    WHERE r.amount_idr < 0 {self._win(scope, 'r')})
                + (SELECT count(*) FROM dw.fact_daily_room_occupancy o
                    WHERE o.room_revenue_idr < 0 {self._win(scope, 'o')})
                + (SELECT count(*) FROM dw.fact_reservation f {rj}
                    WHERE f.total_amount_idr < 0 OR f.commission_amount_idr < 0)"""

        if name == "dq_revenue_orphans":
            return f"""SELECT count(*) FROM dw.fact_revenue r
                LEFT JOIN dw.fact_reservation f ON f.reservation_id = r.reservation_id
                WHERE (r.reservation_id IS NULL OR f.reservation_id IS NULL)
                  {self._win(scope, 'r')}"""

        if name == "dq_room_nights_vs_revenue":
            return f"""WITH rev AS (
                    SELECT reservation_id, count(*) AS n
                    FROM dw.fact_revenue WHERE revenue_category = 'room'
                    GROUP BY 1)
                SELECT count(*) FROM dw.fact_reservation f {rj}
                LEFT JOIN rev ON rev.reservation_id = f.reservation_id
                WHERE NOT f.is_cancelled AND NOT f.is_no_show
                  AND f.room_nights <> COALESCE(rev.n, 0)"""

        if name == "dq_ota_without_commission":
            return f"""SELECT count(*) FROM dw.fact_reservation f {rj}
                JOIN dw.dim_channel c ON c.channel_key = f.channel_key
                WHERE c.channel_group = 'OTA'
                  AND COALESCE(f.commission_amount_idr, 0) = 0"""

        raise ValueError(name)

    def run(self, scope="batch"):
        if scope == "batch":
            self.kfrom, self.kto = self._bounds()
        results, failures = {}, []
        for name, blocking in CHECKS:
            if name == "dq_ota_without_commission" and scope != "full":
                continue
            sql = self._sql(name, scope)
            try:
                with self.logger.job(f"dq:{name}", scope) as stats:
                    with connect(self.cfg) as c, c.cursor() as cur:
                        cur.execute(sql)
                        n = cur.fetchone()[0]
                    stats["rejected"] = n
                    results[name] = n
                    tag = "" if blocking else "   (info)"
                    print(f"  {name:30s} {n:>9,}{tag}", flush=True)
                    if n and blocking:
                        raise RuntimeError(f"{n:,} violation(s)")
            except Exception as exc:
                failures.append((name, str(exc)))
        return results, failures