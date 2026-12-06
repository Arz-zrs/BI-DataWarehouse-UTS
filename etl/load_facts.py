from .db import connect

SQL_KEYS = """
TRUNCATE staging.c_res_key;
INSERT INTO staging.c_res_key
       (reservation_id, property_key, room_type_key, channel_key, guest_key,
        booking_date_key, check_in_date_key, check_out_date_key, status,
        room_nights, guest_count, lead_time_days, total_amount_idr,
        commission_amount_idr, is_cancelled, is_no_show, updated_at, missing_dims)
SELECT r.reservation_id,
       COALESCE(dp.property_key,  -1),
       COALESCE(drt.room_type_key, -1),
       COALESCE(dc.channel_key,   -1),
       COALESCE(dg.guest_key,     -1),
       COALESCE(dbk.date_key,     -1),
       COALESCE(dci.date_key,     -1),
       COALESCE(dco.date_key,     -1),
       r.status, r.room_nights, r.guest_count,
       (r.check_in_date - r.booking_date)::smallint,
       r.total_amount,
       CASE WHEN dc.channel_group = 'OTA' THEN o.commission_idr ELSE 0 END,
       r.status = 'cancelled',
       r.status = 'no_show',
       r.updated_at,
       ARRAY_REMOVE(ARRAY[
           CASE WHEN dp.property_key   IS NULL THEN 'property'       END,
           CASE WHEN drt.room_type_key IS NULL THEN 'room_type'      END,
           CASE WHEN dc.channel_key    IS NULL THEN 'channel'        END,
           CASE WHEN dg.guest_key      IS NULL THEN 'guest'          END,
           CASE WHEN dbk.date_key      IS NULL THEN 'booking_date'   END,
           CASE WHEN dci.date_key      IS NULL THEN 'check_in_date'  END,
           CASE WHEN dco.date_key      IS NULL THEN 'check_out_date' END
       ], NULL)
FROM staging.c_reservation r
LEFT JOIN dw.dim_property  dp  ON dp.property_id  = r.property_id
LEFT JOIN etl.map_room_type m  ON m.property_id   = r.property_id
                              AND m.source_room_type_id = r.primary_room_type_id
LEFT JOIN dw.dim_room_type drt ON drt.room_type_code = m.room_type_code
LEFT JOIN dw.dim_channel   dc  ON dc.channel_code = r.channel_code
LEFT JOIN dw.dim_guest     dg  ON dg.guest_id     = r.guest_id
LEFT JOIN dw.dim_date      dbk ON dbk.full_date   = r.booking_date
LEFT JOIN dw.dim_date      dci ON dci.full_date   = r.check_in_date
LEFT JOIN dw.dim_date      dco ON dco.full_date   = r.check_out_date
LEFT JOIN staging.v_ota_commission o ON o.reservation_id = r.reservation_id;
"""

SQL_RESERVATION = """
-- check-in moved: drop the old row so it does not linger in the wrong partition
DELETE FROM dw.fact_reservation f
USING staging.c_res_key k
WHERE f.reservation_id = k.reservation_id
  AND f.check_in_date_key <> k.check_in_date_key;

INSERT INTO dw.fact_reservation
       (reservation_id, booking_date_key, check_in_date_key, check_out_date_key,
        property_key, room_type_key, channel_key, guest_key, status,
        room_nights, guest_count, lead_time_days, total_amount_idr,
        commission_amount_idr, is_cancelled, is_no_show, updated_at)
SELECT reservation_id, booking_date_key, check_in_date_key, check_out_date_key,
       property_key, room_type_key, channel_key, guest_key, status,
       room_nights, guest_count, lead_time_days, total_amount_idr,
       commission_amount_idr, is_cancelled, is_no_show, updated_at
FROM staging.c_res_key
ON CONFLICT (reservation_id, check_in_date_key) DO UPDATE SET
       booking_date_key      = EXCLUDED.booking_date_key,
       check_out_date_key    = EXCLUDED.check_out_date_key,
       property_key          = EXCLUDED.property_key,
       room_type_key         = EXCLUDED.room_type_key,
       channel_key           = EXCLUDED.channel_key,
       guest_key             = EXCLUDED.guest_key,
       status                = EXCLUDED.status,
       room_nights           = EXCLUDED.room_nights,
       guest_count           = EXCLUDED.guest_count,
       lead_time_days        = EXCLUDED.lead_time_days,
       total_amount_idr      = EXCLUDED.total_amount_idr,
       commission_amount_idr = COALESCE(EXCLUDED.commission_amount_idr,
                                        fact_reservation.commission_amount_idr),
       is_cancelled          = EXCLUDED.is_cancelled,
       is_no_show            = EXCLUDED.is_no_show,
       updated_at            = EXCLUDED.updated_at;
"""

SQL_OCCUPANCY = """
DELETE FROM dw.fact_daily_room_occupancy o
USING dw.dim_date d
WHERE o.date_key = d.date_key AND d.full_date BETWEEN %s AND %s;

INSERT INTO dw.fact_daily_room_occupancy
       (date_key, property_key, room_type_key, weather_key,
        rooms_available, rooms_sold, rooms_out_of_order, room_revenue_idr)
WITH grid AS (
    SELECT d.date_key, dp.property_key, drt.room_type_key, dp.city
    FROM dw.dim_date d
    CROSS JOIN dw.dim_property  dp
    CROSS JOIN dw.dim_room_type drt
    WHERE dp.property_key  > 0 AND drt.room_type_key > 0
      AND d.full_date BETWEEN %s AND %s
),
inv AS (
    SELECT dp.property_key, drt.room_type_key, c.rooms_total, c.rooms_ooo
    FROM staging.c_room c
    JOIN dw.dim_property  dp  ON dp.property_id    = c.property_id
    JOIN dw.dim_room_type drt ON drt.room_type_code = c.room_type_code
),
sold AS (
    SELECT dd.date_key, dp.property_key, drt.room_type_key,
           count(*)::smallint AS rooms_sold, sum(s.rate_applied) AS rev
    FROM staging.c_stay s
    JOIN staging.c_res_key k    ON k.reservation_id = s.reservation_id
    JOIN dw.dim_date dd         ON dd.full_date     = s.stay_date
    JOIN dw.dim_property dp     ON dp.property_id   = s.property_id
    JOIN etl.map_room_type m    ON m.property_id    = s.property_id
                               AND m.source_room_type_id = s.room_type_id
    JOIN dw.dim_room_type drt   ON drt.room_type_code = m.room_type_code
    WHERE NOT k.is_cancelled AND NOT k.is_no_show
    GROUP BY 1, 2, 3
)
SELECT g.date_key, g.property_key, g.room_type_key, w.weather_key,
       i.rooms_total::smallint,
       COALESCE(s.rooms_sold, 0),
       i.rooms_ooo::smallint,
       COALESCE(s.rev, 0)
FROM grid g
JOIN inv i ON i.property_key = g.property_key AND i.room_type_key = g.room_type_key
LEFT JOIN sold s ON s.date_key = g.date_key
                AND s.property_key = g.property_key
                AND s.room_type_key = g.room_type_key
LEFT JOIN dw.dim_weather w ON w.date_key = g.date_key AND w.city = g.city;
"""

SQL_REVENUE = """
DELETE FROM dw.fact_revenue r
USING dw.dim_date d
WHERE r.date_key = d.date_key AND d.full_date BETWEEN %s AND %s;

INSERT INTO dw.fact_revenue
       (date_key, property_key, room_type_key, channel_key,
        reservation_id, revenue_category, amount_idr)
WITH room AS (
    SELECT dd.date_key, k.property_key,
           COALESCE(drt.room_type_key, -1) AS room_type_key,
           k.channel_key, s.reservation_id,
           'room'::text AS cat, sum(s.rate_applied) AS amt
    FROM staging.c_stay s
    JOIN staging.c_res_key k  ON k.reservation_id = s.reservation_id
    JOIN dw.dim_date dd       ON dd.full_date     = s.stay_date
    LEFT JOIN etl.map_room_type m ON m.property_id = s.property_id
                                AND m.source_room_type_id = s.room_type_id
    LEFT JOIN dw.dim_room_type drt ON drt.room_type_code = m.room_type_code
    WHERE NOT k.is_cancelled AND NOT k.is_no_show
      AND dd.full_date BETWEEN %s AND %s
    GROUP BY 1, 2, 3, 4, 5
),
fnb AS (
    SELECT dd.date_key, k.property_key, k.room_type_key, k.channel_key,
           f.reservation_id, 'fnb'::text, sum(f.amount_idr)
    FROM staging.c_fnb f
    JOIN staging.c_res_key k ON k.reservation_id = f.reservation_id
    JOIN dw.dim_date dd      ON dd.full_date     = f.txn_date
    WHERE NOT k.is_cancelled AND NOT k.is_no_show
      AND dd.full_date BETWEEN %s AND %s
    GROUP BY 1, 2, 3, 4, 5
)
SELECT * FROM room
UNION ALL
SELECT * FROM fnb;
"""


class FactLoader:
    """staging.c_* -> dw facts. One transaction per table."""

    def __init__(self, dw_cfg, logger):
        self.cfg = dw_cfg
        self.logger = logger
        self.job = "load_facts"
        self.rejected = 0

    def _run(self, sql, params=None):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(sql, params or ())
            return cur.rowcount

    def build_keys(self):
        n = self._run(SQL_KEYS)
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute("""SELECT reservation_id::text,
                                  array_to_string(missing_dims, ','),
                                  jsonb_build_object('reservation_id', reservation_id,
                                      'missing', missing_dims, 'status', status,
                                      'check_in_date_key', check_in_date_key)
                             FROM staging.c_res_key
                            WHERE array_length(missing_dims, 1) > 0""")
            rows = cur.fetchall()
        for key, dims, raw in rows:
            self.logger.reject(self.job, "staging", key,
                               f"fact references missing dimension: {dims}", raw)
        self.rejected += len(rows)
        return n

    def load_reservation(self):
        return self._run(SQL_RESERVATION)

    def _bounds(self):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute("""SELECT count(*), min(d), max(d) FROM (
                             SELECT stay_date AS d FROM staging.c_stay
                             UNION ALL SELECT txn_date FROM staging.c_fnb) x""")
            n, a, b = cur.fetchone()
        if n == 0:
            return None, None          
        return a, b

    def load_occupancy(self, date_from=None, date_to=None):
        if date_from is None or date_to is None:
            date_from, date_to = self._bounds()
            if date_from is None:
                print("  occupancy: no changed stays this run; left untouched")
                return 0
        return self._run(SQL_OCCUPANCY, (date_from, date_to, date_from, date_to))

    def load_revenue(self, date_from=None, date_to=None):
        if date_from is None or date_to is None:
            date_from, date_to = self._bounds()
            if date_from is None:
                print("  revenue: no changed stays this run; left untouched")
                return 0
        return self._run(SQL_REVENUE,
                         (date_from, date_to, date_from, date_to, date_from, date_to))
    
    def run_all(self, date_from=None, date_to=None):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute("SELECT (SELECT count(*) FROM staging.c_room), "
                        "(SELECT count(*) FROM staging.c_reservation)")
            n_room, n_res = cur.fetchone()
        if n_room == 0 or n_res == 0:
            raise RuntimeError(
                f"staging incomplete (c_room={n_room}, c_reservation={n_res}); "
                "refusing to rebuild facts")
        out = {}
        out["c_res_key"] = self.build_keys()
        print(f"  {'c_res_key':26s} {out['c_res_key']:>10,}", flush=True)
        for name, fn in [("fact_reservation", self.load_reservation),
                         ("fact_daily_room_occupancy",
                          lambda: self.load_occupancy(date_from, date_to)),
                         ("fact_revenue",
                          lambda: self.load_revenue(date_from, date_to))]:
            out[name] = fn()
            print(f"  {name:26s} {out[name]:>10,}", flush=True)
        return out