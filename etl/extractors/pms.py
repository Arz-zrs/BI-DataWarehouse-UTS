from datetime import timedelta
from hashlib import sha256
from ..config import (PMS_DB, PMS_SCHEMAS, INITIAL_LOAD_FROM,
                      WATERMARK_OVERLAP_MIN, GUEST_HASH_SALT)
from ..db import connect
from .base import BaseExtractor

# Reference tables: replaced in full every run
REFERENCE = {
    "property":  ("staging.pms_property",
                 ["property_id", "name", "city", "star_rating", "total_rooms"]),
    "room_type": ("staging.pms_room_type",
                 ["room_type_id", "name", "capacity", "base_rate"]),
    "room":      ("staging.pms_room",
                 ["room_id", "room_number", "room_type_id", "floor", "status"]),
}

RES_COLS = ["reservation_id", "guest_id", "channel_code", "booking_date",
            "check_in_date", "check_out_date", "guest_count", "status",
            "total_amount", "created_at", "updated_at"]

CHILDREN = {
    "stay": ("staging.pms_stay",
             ["stay_id", "reservation_id", "room_id", "stay_date", "rate_applied"]),
    "payment": ("staging.pms_payment",
                ["payment_id", "reservation_id", "amount", "method", "paid_at"]),
    "fnb_transaction": ("staging.pms_fnb_transaction",
                        ["txn_id", "reservation_id", "txn_date", "amount"]),
}


def hash_email(email, guest_id):
    basis = (email or "").strip().lower() or str(guest_id)
    return sha256((GUEST_HASH_SALT + basis).encode("utf-8")).hexdigest()


class PmsExtractor(BaseExtractor):
    name = "pms"

    def __init__(self, writer, logger, schemas=None):
        super().__init__(writer, logger)
        self.schemas = schemas or PMS_SCHEMAS
        self._cur_no = 0

    def _stream(self, conn, sql, params=()):
        self._cur_no += 1
        with conn.cursor(name=f"pms_stream_{self._cur_no}") as cur:
            cur.itersize = self.writer.batch
            cur.execute(sql, params)
            for row in cur:
                yield row

    def extract(self) -> int:
        total = self.extract_reference()
        with connect(PMS_DB, snapshot=True) as src:

            with src.cursor() as cur:
                cur.execute("SELECT now()::timestamp")
                until = cur.fetchone()[0]

            for schema in self.schemas:
                wm = self.logger.get_watermark(f"pms:{schema}")
                lower = (wm - timedelta(minutes=WATERMARK_OVERLAP_MIN)
                         if wm else INITIAL_LOAD_FROM)
                window = (lower, until)
                sub = (f"(SELECT reservation_id FROM {schema}.reservation "
                       f"WHERE updated_at > %s AND updated_at <= %s)")

                # 2. guests touched by the window; PII hashed here, name/phone dropped
                gsql = (f"SELECT g.guest_id, g.email, g.country FROM {schema}.guest g "
                        f"WHERE g.guest_id IN (SELECT r.guest_id FROM {schema}.reservation r "
                        f"WHERE r.updated_at > %s AND r.updated_at <= %s)")
                grows = ((schema, r[0], hash_email(r[1], r[0]), r[2], self.run_id)
                         for r in self._stream(src, gsql, window))
                total += self.writer.copy(
                    "staging.pms_guest",
                    ["source_schema", "guest_id", "guest_hash", "country", "_batch_id"], grows)

                # 3. reservations (incremental) + track max updated_at
                max_upd = [None]

                def res_rows():
                    for r in self._stream(
                            src,
                            f"SELECT {','.join(RES_COLS)} FROM {schema}.reservation "
                            f"WHERE updated_at > %s AND updated_at <= %s", window):
                        if max_upd[0] is None or r[10] > max_upd[0]:
                            max_upd[0] = r[10]
                        yield (schema, *r, self.run_id)

                total += self.writer.copy(
                    "staging.pms_reservation",
                    ["source_schema", *RES_COLS, "_batch_id"], res_rows())

                # 4. child tables have no updated_at -> semi-join on the window
                for tbl, (target, cols) in CHILDREN.items():
                    rows = ((schema, *r, self.run_id) for r in self._stream(
                        src,
                        f"SELECT {','.join(cols)} FROM {schema}.{tbl} "
                        f"WHERE reservation_id IN {sub}", window))
                    total += self.writer.copy(
                        target, ["source_schema", *cols, "_batch_id"], rows)

                self.logger.propose_watermark(f"pms:{schema}", max_upd[0])
                print(f"  {schema}: window {lower} -> {until}, "
                      f"max_updated_at={max_upd[0]}", flush=True)

        return total

    def reextract_window(self, date_from, date_to):
        """Re-pull COMPLETE reservation/stay/fnb rows for a date window,
        ignoring the watermark, so aggregate rebuilds see full days."""
        total = 0
        with connect(PMS_DB, snapshot=True) as src:
            for schema in self.schemas:
                res = ((schema, *r, self.run_id) for r in self._stream(src,
                    f"""SELECT {','.join(RES_COLS)} FROM {schema}.reservation r
                         WHERE EXISTS (SELECT 1 FROM {schema}.stay s
                                        WHERE s.reservation_id = r.reservation_id
                                          AND s.stay_date BETWEEN %s AND %s)""",
                    (date_from, date_to)))
                total += self.writer.copy(
                    "staging.pms_reservation",
                    ["source_schema", *RES_COLS, "_batch_id"], res)

                guests = ((schema, r[0], hash_email(r[1], r[0]), r[2], self.run_id)
                          for r in self._stream(src,
                    f"""SELECT g.guest_id, g.email, g.country
                          FROM {schema}.guest g
                         WHERE g.guest_id IN (
                               SELECT r.guest_id FROM {schema}.reservation r
                                WHERE EXISTS (SELECT 1 FROM {schema}.stay s
                                               WHERE s.reservation_id = r.reservation_id
                                                 AND s.stay_date BETWEEN %s AND %s))""",
                    (date_from, date_to)))
                total += self.writer.copy(
                    "staging.pms_guest",
                    ["source_schema", "guest_id", "guest_hash", "country", "_batch_id"],
                    guests)

                stay = ((schema, *r, self.run_id) for r in self._stream(src,
                    f"""SELECT stay_id, reservation_id, room_id, stay_date, rate_applied
                          FROM {schema}.stay
                         WHERE reservation_id IN (
                               SELECT s2.reservation_id
                                 FROM {schema}.stay s2
                                WHERE s2.stay_date BETWEEN %s AND %s)""",
                    (date_from, date_to)))
                total += self.writer.copy(
                    "staging.pms_stay",
                    ["source_schema", "stay_id", "reservation_id", "room_id",
                     "stay_date", "rate_applied", "_batch_id"], stay)

                fnb = ((schema, *r, self.run_id) for r in self._stream(src,
                    f"""SELECT txn_id, reservation_id, txn_date, amount
                          FROM {schema}.fnb_transaction
                         WHERE txn_date BETWEEN %s AND %s""",
                    (date_from, date_to)))
                total += self.writer.copy(
                    "staging.pms_fnb_transaction",
                    ["source_schema", "txn_id", "reservation_id", "txn_date",
                     "amount", "_batch_id"], fnb)
        return total

    def extract_reference(self) -> int:
        """Full-replace the small reference tables. ANY job that rebuilds facts
        needs these: c_room and property_id resolution depend on them."""
        total = 0
        self.writer.truncate([t for t, _ in REFERENCE.values()])
        with connect(PMS_DB, snapshot=True) as src:
            for schema in self.schemas:
                for tbl, (target, cols) in REFERENCE.items():
                    rows = ((schema, *r, self.run_id) for r in self._stream(
                        src, f"SELECT {','.join(cols)} FROM {schema}.{tbl}"))
                    total += self.writer.copy(
                        target, ["source_schema", *cols, "_batch_id"], rows)
        return total