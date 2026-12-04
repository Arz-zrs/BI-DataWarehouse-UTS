from .db import connect

SOLD_FILTER = "status NOT IN ('cancelled','no_show')"

SQL_C_ROOM = """
TRUNCATE staging.c_room;
INSERT INTO staging.c_room (property_id, room_type_code, rooms_total, rooms_ooo)
SELECT p.property_id, m.room_type_code,
       count(*)::int,
       count(*) FILTER (WHERE lower(btrim(rm.status)) = 'out_of_order')::int
FROM staging.pms_room rm
JOIN staging.pms_property p ON p.source_schema = rm.source_schema
JOIN etl.map_room_type m
  ON m.property_id = p.property_id AND m.source_room_type_id = rm.room_type_id
GROUP BY 1, 2;
"""

SQL_C_STAY = """
TRUNCATE staging.c_stay;
INSERT INTO staging.c_stay
       (stay_id, reservation_id, property_id, room_type_id, room_id, stay_date, rate_applied)
SELECT DISTINCT ON (s.stay_id)
       s.stay_id, s.reservation_id, p.property_id, rm.room_type_id, s.room_id,
       s.stay_date, s.rate_applied
FROM staging.pms_stay s
LEFT JOIN staging.pms_room rm
       ON rm.room_id = s.room_id AND rm.source_schema = s.source_schema
LEFT JOIN staging.pms_property p ON p.source_schema = s.source_schema
WHERE s.stay_date IS NOT NULL
ORDER BY s.stay_id, s._extracted_at DESC;
"""

REJ_RESERVATION = """
SELECT reservation_id::text,
       jsonb_build_object('reservation_id', reservation_id, 'source_schema', source_schema,
                          'check_in', check_in_date, 'check_out', check_out_date,
                          'status', status, 'total_amount', total_amount)
FROM (SELECT DISTINCT ON (reservation_id) *
      FROM staging.pms_reservation
      ORDER BY reservation_id, updated_at DESC, _extracted_at DESC) r
WHERE check_in_date IS NULL OR check_out_date IS NULL
   OR check_out_date <= check_in_date
   OR total_amount IS NULL OR total_amount < 0
   OR lower(btrim(status)) NOT IN
      ('booked','confirmed','checked_in','checked_out','cancelled','no_show');
"""

SQL_C_RESERVATION = """
TRUNCATE staging.c_reservation;
INSERT INTO staging.c_reservation
       (reservation_id, property_id, source_schema, guest_id, channel_code,
        booking_date, check_in_date, check_out_date, guest_count, status,
        total_amount, room_nights, primary_room_type_id, updated_at)
WITH r AS (
    SELECT DISTINCT ON (reservation_id)
           reservation_id, source_schema, guest_id,
           upper(btrim(channel_code)) AS channel_code,
           booking_date, check_in_date, check_out_date, guest_count,
           lower(btrim(status)) AS raw_status, total_amount, updated_at
    FROM staging.pms_reservation
    ORDER BY reservation_id, updated_at DESC, _extracted_at DESC
),
n AS (
    SELECT reservation_id, count(*) AS nights
    FROM staging.c_stay GROUP BY reservation_id
),
first_room AS (
    SELECT DISTINCT ON (reservation_id) reservation_id, room_type_id
    FROM staging.c_stay ORDER BY reservation_id, stay_date, stay_id
)
SELECT r.reservation_id, p.property_id, r.source_schema, r.guest_id, r.channel_code,
       r.booking_date, r.check_in_date, r.check_out_date, r.guest_count,
       CASE r.raw_status WHEN 'booked' THEN 'confirmed' ELSE r.raw_status END,
       r.total_amount,
       coalesce(n.nights, r.check_out_date - r.check_in_date)::smallint,
       fr.room_type_id, r.updated_at
FROM r
LEFT JOIN staging.pms_property p ON p.source_schema = r.source_schema
LEFT JOIN n  ON n.reservation_id  = r.reservation_id
LEFT JOIN first_room fr ON fr.reservation_id = r.reservation_id
WHERE r.check_out_date > r.check_in_date
  AND r.total_amount >= 0
  AND r.raw_status IN ('booked','confirmed','checked_in','checked_out','cancelled','no_show');
"""

REJ_FNB = """
SELECT txn_id::text,
       jsonb_build_object('txn_id', txn_id, 'reservation_id', reservation_id,
                          'txn_date', txn_date, 'amount', amount)
FROM (SELECT DISTINCT ON (txn_id) * FROM staging.pms_fnb_transaction
      ORDER BY txn_id, _extracted_at DESC) f
WHERE amount IS NULL OR amount < 0 OR txn_date IS NULL;
"""

SQL_C_FNB = """
TRUNCATE staging.c_fnb;
INSERT INTO staging.c_fnb (reservation_id, property_id, txn_date, amount_idr)
WITH f AS (
    SELECT DISTINCT ON (txn_id) txn_id, reservation_id, source_schema, txn_date, amount
    FROM staging.pms_fnb_transaction
    ORDER BY txn_id, _extracted_at DESC
)
SELECT f.reservation_id, p.property_id, f.txn_date, sum(f.amount)
FROM f
LEFT JOIN staging.pms_property p ON p.source_schema = f.source_schema
WHERE f.amount >= 0 AND f.txn_date IS NOT NULL
GROUP BY 1, 2, 3;
"""

SQL_C_OTA = """
TRUNCATE staging.c_ota;
INSERT INTO staging.c_ota
       (vendor, booking_ref, reservation_id, check_in_date, check_out_date,
        gross_amount_idr, commission_idr, status, reject_reason,
        _source_file, _extracted_at)
WITH parsed AS (
    SELECT 'traveloka' AS vendor,
           btrim(booking_ref) AS booking_ref,
           etl.ref_to_uuid(booking_ref, 'TVL') AS res_id,
           etl.try_date_dmy(checkin)  AS ci,
           etl.try_date_dmy(checkout) AS co,
           etl.try_numeric(gross_amount) AS gross,
           CASE WHEN etl.try_numeric(commission_pct) BETWEEN 0 AND 100
                     AND etl.try_numeric(gross_amount) IS NOT NULL
                THEN round(etl.try_numeric(gross_amount)
                           * etl.try_numeric(commission_pct) / 100, 2) END AS comm,
           CASE lower(btrim(status)) WHEN 'confirmed' THEN 'confirmed'
                                     WHEN 'cancelled' THEN 'cancelled' END AS st,
           _source_file, _extracted_at
    FROM staging.ota_traveloka

    UNION ALL

    SELECT 'agoda',
           btrim(ref_no),
           etl.ref_to_uuid(ref_no, 'AGD'),
           etl.try_date(arrival_date),
           etl.try_date(departure_date),
           CASE upper(btrim(currency))
                WHEN 'IDR' THEN etl.try_numeric(net_rate)
                WHEN 'USD' THEN round(etl.try_numeric(net_rate)
                                      * etl.fx_usd_idr(etl.try_date(arrival_date)), 2) END,
           CASE upper(btrim(currency))
                WHEN 'IDR' THEN etl.try_numeric(commission)
                WHEN 'USD' THEN round(etl.try_numeric(commission)
                                      * etl.fx_usd_idr(etl.try_date(arrival_date)), 2) END,
           CASE lower(btrim(booking_status))
                WHEN 'confirmed' THEN 'confirmed'
                WHEN 'cancelled' THEN 'cancelled'
                WHEN 'no-show'   THEN 'no_show' END,
           _source_file, _extracted_at
    FROM staging.ota_agoda
)
SELECT p.vendor, p.booking_ref, p.res_id, p.ci, p.co, p.gross, p.comm, p.st,
       CASE
         WHEN p.res_id IS NULL           THEN 'booking_ref does not encode a reservation_id'
         WHEN p.ci IS NULL OR p.co IS NULL THEN 'unparseable check-in/check-out date'
         WHEN p.co <= p.ci               THEN 'check-out is not after check-in'
         WHEN p.gross IS NULL OR p.gross < 0 THEN 'amount missing, negative, or unknown currency'
         WHEN p.comm IS NULL             THEN 'commission missing or FX rate unavailable'
         WHEN p.st IS NULL               THEN 'unrecognised OTA status'
         WHEN r.reservation_id IS NULL   THEN 'no matching PMS reservation'
         ELSE NULL
       END,
       p._source_file, p._extracted_at
FROM parsed p
LEFT JOIN staging.c_reservation r ON r.reservation_id = p.res_id;
"""

REJ_OTA = """
SELECT booking_ref,
       jsonb_build_object('vendor', vendor, 'booking_ref', booking_ref,
                          'check_in', check_in_date, 'check_out', check_out_date,
                          'gross_idr', gross_amount_idr, 'commission_idr', commission_idr,
                          'source_file', _source_file)
FROM staging.c_ota WHERE reject_reason IS NOT NULL;
"""


class Transformer:
    """staging (raw, appended) -> staging.c_* (deduped, parsed, conformed)."""

    def __init__(self, dw_cfg, logger):
        self.cfg = dw_cfg
        self.logger = logger
        self.job = "transform"
        self.rejected = 0
        self.reject_reasons = {}

    def _run(self, sql):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(sql)
            return cur.rowcount

    def _reject(self, sql, reason=None):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        for key, raw in rows:
            why = reason or (raw or {}).get("reason") or "validation failed"
            self.logger.reject(self.job, "staging", key, why, raw)
        self.rejected += len(rows)
        return len(rows)

    def build_room(self):
        return self._run(SQL_C_ROOM)

    def build_stay(self):
        return self._run(SQL_C_STAY)

    def build_reservation(self):
        self._reject(REJ_RESERVATION, "reservation failed date/amount/status validation")
        return self._run(SQL_C_RESERVATION)

    def build_fnb(self):
        self._reject(REJ_FNB, "F&B amount negative or date missing")
        return self._run(SQL_C_FNB)

    def build_ota(self):
        n = self._run(SQL_C_OTA)
        # per-row reasons already computed in SQL
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute("""SELECT booking_ref, reject_reason,
                                  jsonb_build_object('vendor', vendor,
                                      'booking_ref', booking_ref,
                                      'check_in', check_in_date, 'check_out', check_out_date,
                                      'gross_idr', gross_amount_idr,
                                      'commission_idr', commission_idr,
                                      'source_file', _source_file)
                             FROM staging.c_ota WHERE reject_reason IS NOT NULL""")
            rows = cur.fetchall()
        for key, why, raw in rows:
            self.logger.reject(self.job, "ota", key, why, raw)
            self.reject_reasons[why] = self.reject_reasons.get(why, 0) + 1
        self.rejected += len(rows)
        return n

    def run_all(self):
        steps = [("c_room", self.build_room),
                 ("c_stay", self.build_stay),
                 ("c_reservation", self.build_reservation),
                 ("c_fnb", self.build_fnb),
                 ("c_ota", self.build_ota)]
        out = {}
        for name, fn in steps:
            out[name] = fn()
            print(f"  {name:16s} {out[name]:>10,}", flush=True)
        return out