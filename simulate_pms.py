#!/usr/bin/env python3
"""Simulate live PMS activity so the incremental ETL has real work to do."""
import os
import random
import uuid
from datetime import date, timedelta
from etl.config import PMS_DB, PMS_SCHEMAS
from etl.db import connect

N_NEW = int(os.getenv("SIMULATE_NEW", "20"))
N_CHECKIN = int(os.getenv("SIMULATE_CHECKIN", "15"))
N_CHECKOUT = int(os.getenv("SIMULATE_CHECKOUT", "10"))
N_CANCEL = int(os.getenv("SIMULATE_CANCEL", "5"))

FIRST = ["Andi", "Siti", "Budi", "Dewi", "Agus", "Rina", "Joko", "Maya", "Putu", "Hasan"]
LAST = ["Wijaya", "Santoso", "Pratama", "Lestari", "Hidayat", "Sari", "Nugroho", "Putri"]
CHANNELS = ["WEB", "WALKIN", "PHONE", "OTA_TVL", "OTA_AGD"]


def _free_room(cur, schema, room_type_id, ci, co):
    cur.execute(f"""SELECT r.room_id FROM {schema}.room r
                     WHERE r.room_type_id = %s AND r.status <> 'out_of_order'
                       AND NOT EXISTS (SELECT 1 FROM {schema}.stay st
                                        WHERE st.room_id = r.room_id
                                          AND st.stay_date BETWEEN %s AND %s)
                     LIMIT 1""", (room_type_id, ci, co - timedelta(days=1)))
    row = cur.fetchone()
    return row[0] if row else None


def new_reservation(cur, schema, today):
    cur.execute(f"SELECT room_type_id, base_rate FROM {schema}.room_type ORDER BY random() LIMIT 1")
    rt_id, base = cur.fetchone()
    nights = random.randint(1, 3)
    ci = today + timedelta(days=random.choice([0, 0, 0, 1, 2, 3, random.randint(4, 21)]))
    co = ci + timedelta(days=nights)
    room_id = _free_room(cur, schema, rt_id, ci, co)
    if room_id is None:
        return 0
    gid, rid = str(uuid.uuid4()), str(uuid.uuid4())
    name = f"{random.choice(FIRST)} {random.choice(LAST)}"
    cur.execute(f"INSERT INTO {schema}.guest (guest_id, full_name, email, phone, country) "
                f"VALUES (%s,%s,%s,%s,%s)",
                (gid, name, f"sim.{gid[:8]}@example.com", "+62812345678", "Indonesia"))
    total = round(float(base) * nights * random.uniform(0.9, 1.2), 2)
    cur.execute(f"""INSERT INTO {schema}.reservation
                    (reservation_id, guest_id, channel_code, booking_date, check_in_date,
                     check_out_date, guest_count, status, total_amount, created_at, updated_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'booked',%s, now(), now())""",
                (rid, gid, random.choice(CHANNELS), today, ci, co,
                 random.randint(1, 4), total))
    for d in range(nights):
        cur.execute(f"INSERT INTO {schema}.stay (stay_id, reservation_id, room_id, stay_date, rate_applied) "
                    f"VALUES (%s,%s,%s,%s,%s)",
                    (str(uuid.uuid4()), rid, room_id, ci + timedelta(days=d), round(total / nights, 2)))
    cur.execute(f"INSERT INTO {schema}.payment (payment_id, reservation_id, amount, method, paid_at) "
                f"VALUES (%s,%s,%s,'credit_card', now())", (str(uuid.uuid4()), rid, total))
    return 1


def transition(cur, schema, today, from_status, to_status, date_col):
    cur.execute(f"""UPDATE {schema}.reservation
                       SET status = %s, updated_at = now()
                     WHERE reservation_id = (
                           SELECT reservation_id FROM {schema}.reservation
                            WHERE status = %s AND {date_col} <= %s
                            ORDER BY random() LIMIT 1)""",
                (to_status, from_status, today))
    return cur.rowcount


def main():
    today = date.today()
    totals = {"new": 0, "checkin": 0, "checkout": 0, "cancel": 0}
    with connect(PMS_DB) as conn, conn.cursor() as cur:
        for _ in range(N_NEW):
            totals["new"] += new_reservation(cur, random.choice(PMS_SCHEMAS), today)
        for _ in range(N_CHECKIN):
            totals["checkin"] += transition(cur, random.choice(PMS_SCHEMAS), today,
                                            "booked", "checked_in", "check_in_date")
        for _ in range(N_CHECKOUT):
            totals["checkout"] += transition(cur, random.choice(PMS_SCHEMAS), today,
                                             "checked_in", "checked_out", "check_out_date")
        for _ in range(N_CANCEL):
            totals["cancel"] += transition(cur, random.choice(PMS_SCHEMAS), today,
                                           "booked", "cancelled", "check_in_date")
    print(f"simulate_pms @ {today}: {totals}", flush=True)


if __name__ == "__main__":
    main()