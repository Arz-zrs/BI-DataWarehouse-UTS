#!/usr/bin/env python3
"""Step 2 - synthetic PMS data + external source files."""
import os, io, csv, re, uuid, random
from datetime import date, datetime, timedelta
import numpy as np, pandas as pd, psycopg2, requests
from dotenv import load_dotenv
from faker import Faker

load_dotenv()
rng = np.random.default_rng(42)
fake = Faker("id_ID"); Faker.seed(42)

START, END, TODAY = date(2014, 1, 1), date(2026, 12, 31), date(2026, 12, 2)
TARGET_TOTAL = 1_000_000
N_GUESTS     = 200_000
SCHEMAS      = [f"pms_p{i}" for i in range(1, 6)]
CITIES       = ["Surabaya", "Yogyakarta", "Bandung", "Makassar", "Denpasar"]
RT_NAMES     = [["Standard", "Deluxe", "Suite"],
                ["Standard Room", "Deluxe Room", "Suite"],
                ["Standard", "Deluxe", "Executive Suite"],
                ["STD", "DLX", "SUITE"],
                ["Standard Room", "Deluxe Room", "Suite Room"]]
BASE_RATE    = [500_000, 850_000, 1_500_000]
RT_CODE      = ["STD", "DLX", "SUITE"]
CHANNELS     = ["WEB", "WALKIN", "PHONE", "OTA_TVL", "OTA_AGD"]
CH_P         = [.25, .18, .12, .25, .20]
SOLD         = {"booked", "checked_in", "checked_out"}
INJECT_DIRTY = True   # 3 bad rows per OTA file to exercise etl_reject

DATA = "data"; OTA = f"{DATA}/ota_inbox"; STATIC = f"{DATA}/static"
os.makedirs(OTA, exist_ok=True); os.makedirs(STATIC, exist_ok=True)

conn = psycopg2.connect(
    host=os.getenv("PMS_DB_HOST"), port=os.getenv("PMS_DB_PORT"),
    dbname=os.getenv("PMS_DB_NAME"), user=os.getenv("PMS_DB_USER"),
    password=os.getenv("PMS_DB_PASS"))
cur = conn.cursor()


def copy_rows(table, cols, rows):
    if not rows:
        return
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    buf.seek(0)
    cur.copy_expert(f"COPY {table} ({','.join(cols)}) FROM STDIN WITH (FORMAT csv)", buf)


# ---------- calendar spine ----------
ND = (END - START).days + 1
PAD = ND + 10
dts = [START + timedelta(days=i) for i in range(PAD)]
dow = np.array([d.isoweekday() for d in dts])
mon = np.array([d.month for d in dts])
yr = np.array([d.year for d in dts])
season = np.where(np.isin(mon, [6, 7, 8, 12]), 1.35,
                  np.where(np.isin(mon, [4, 9]), 1.15, 0.85))
wk = np.where(dow >= 5, 1.25, 1.0)
w = season[:ND] * wk[:ND] * (0.75 + 0.05 * (yr[:ND] - 2014))
PROB = w / w.sum()
TODAY_I = (TODAY - START).days

# ---------- guests ----------
print("Guests...", flush=True)
for s in SCHEMAS:
    cur.execute(f"TRUNCATE {s}.fnb_transaction,{s}.payment,{s}.stay,"
                f"{s}.reservation,{s}.room,{s}.room_type,{s}.guest CASCADE")
conn.commit()

pool = [fake.name() for _ in range(20_000)]
countries = ["Indonesia"] * 70 + ["Malaysia", "Singapore", "Australia", "China",
                                  "Japan", "India", "United Kingdom", "United States"]
grows, gids = [], []
for i in range(N_GUESTS):
    gid = str(uuid.uuid4()); nm = pool[i % len(pool)]
    slug = re.sub(r"[^a-z0-9]", ".", nm.lower()).strip(".")
    grows.append((gid, nm, f"{slug}{i}@example.com",
                  "+62" + "".join(random.choices("0123456789", k=10)),
                  random.choice(countries)))
    gids.append(gid)
copy_rows("pms_p1.guest", ["guest_id", "full_name", "email", "phone", "country"], grows)
for s in SCHEMAS[1:]:
    cur.execute(f"INSERT INTO {s}.guest SELECT * FROM pms_p1.guest")
conn.commit()
gids = np.array(gids)

# ---------- per property ----------
ota_rows = []
grand = 0
for pi, s in enumerate(SCHEMAS, start=1):
    cur.execute(f"SELECT property_id, total_rooms FROM {s}.property LIMIT 1")
    prop_id, total = cur.fetchone()
    n_std = round(total * .50); n_dlx = round(total * .33); n_sui = total - n_std - n_dlx
    counts = [n_std, n_dlx, n_sui]

    rt_ids, rooms, rtype_of = [], [], []
    for k in range(3):
        rid = str(uuid.uuid4()); rt_ids.append(rid)
        cur.execute(f"INSERT INTO {s}.room_type (room_type_id,name,capacity,base_rate) "
                    f"VALUES (%s,%s,%s,%s)",
                    (rid, RT_NAMES[pi - 1][k], [2, 3, 4][k], BASE_RATE[k]))
    n_rooms = total
    for i in range(n_rooms):
        k = 0 if i < n_std else (1 if i < n_std + n_dlx else 2)
        fl = 1 + i // 20
        ooo = rng.random() < 0.02
        rooms.append((str(uuid.uuid4()), f"{fl}{(i % 20) + 1:02d}", rt_ids[k],
                      fl, "out_of_order" if ooo else "vacant"))
        rtype_of.append(-1 if ooo else k)
    copy_rows(f"{s}.room", ["room_id", "room_number", "room_type_id", "floor", "status"], rooms)
    conn.commit()

    room_ids = [r[0] for r in rooms]
    rtype_of = np.array(rtype_of)
    type_idx = [np.flatnonzero(rtype_of == k) for k in range(3)]
    cal = np.zeros((n_rooms, PAD), dtype=bool)

    target = round(TARGET_TOTAL * total / 600)
    print(f"{s} ({CITIES[pi-1]}, {total} rooms) -> target {target:,}", flush=True)

    R, S, P, F = [], [], [], []
    accepted = attempts = 0
    while accepted < target and attempts < target * 2:
        B = 20_000
        ci = rng.choice(ND, size=B, p=PROB)
        nt = rng.choice([1, 2, 3, 4, 5], size=B, p=[.38, .32, .17, .09, .04])
        rt = rng.choice(3, size=B, p=[.50, .33, .17])
        ch = rng.choice(5, size=B, p=CH_P)
        gu = rng.integers(0, N_GUESTS, size=B)
        u = rng.random(B); lead = rng.integers(0, 90, size=B)
        attempts += B

        for j in range(B):
            if accepted >= target:
                break
            c0 = int(ci[j]); n = int(nt[j]); c1 = c0 + n; k = int(rt[j])
            idx = type_idx[k]
            if idx.size == 0:
                continue

            if c1 <= TODAY_I:
                st = "checked_out" if u[j] < .88 else ("cancelled" if u[j] < .97 else "no_show")
            elif c0 <= TODAY_I:
                st = "checked_in"
            else:
                st = "booked" if u[j] < .85 else "cancelled"

            if st in SOLD:
                free = np.flatnonzero(~cal[idx, c0:c1].any(axis=1))
                if free.size == 0:
                    continue
                rsel = int(idx[free[0]])
                cal[rsel, c0:c1] = True
            else:
                rsel = int(idx[rng.integers(idx.size)])

            rates = np.round(BASE_RATE[k] * season[c0:c1] * wk[c0:c1]
                             * rng.uniform(.92, 1.08, n), 2)
            tot = float(rates.sum())
            ci_d, co_d = dts[c0], dts[c1]
            bk_d = max(date(2013, 1, 1), ci_d - timedelta(days=int(lead[j])))
            created = datetime.combine(bk_d, datetime.min.time()) + timedelta(hours=int(rng.integers(6, 23)))
            if st == "checked_out":
                upd = datetime.combine(co_d, datetime.min.time()) + timedelta(hours=11)
            elif st == "checked_in":
                upd = datetime.combine(ci_d, datetime.min.time()) + timedelta(hours=14)
            elif st == "no_show":
                upd = datetime.combine(ci_d, datetime.min.time()) + timedelta(days=1)
            elif st == "cancelled":
                upd = created + timedelta(days=int(rng.integers(0, max(1, (ci_d - bk_d).days))))
            else:
                upd = created
            upd = min(upd, datetime(2026, 12, 2, 23, 59))

            rid = str(uuid.uuid4()); chn = CHANNELS[int(ch[j])]
            R.append((rid, str(gids[gu[j]]), chn, bk_d, ci_d, co_d,
                      int(rng.integers(1, 5)), st, tot, created, upd))
            rm = room_ids[rsel]
            for t in range(n):
                S.append((str(uuid.uuid4()), rid, rm, dts[c0 + t], float(rates[t])))
            if st != "cancelled":
                P.append((str(uuid.uuid4()), rid, tot,
                          random.choice(["credit_card", "bank_transfer", "cash", "qris"]), created))
            if st == "checked_out" and rng.random() < .65:
                for _ in range(int(rng.integers(1, 3))):
                    F.append((str(uuid.uuid4()), rid,
                              dts[c0 + int(rng.integers(n))],
                              round(float(rng.uniform(50_000, 400_000)), 2)))
            if chn in ("OTA_TVL", "OTA_AGD") and date(2026, 11, 1) <= ci_d <= END:
                ota_rows.append(dict(schema=s, pi=pi, ch=chn, rid=rid, ci=ci_d, co=co_d,
                                     rt=RT_NAMES[pi - 1][k], total=tot, st=st))
            accepted += 1

            if len(R) >= 25_000:
                copy_rows(f"{s}.reservation", ["reservation_id","guest_id","channel_code","booking_date",
                    "check_in_date","check_out_date","guest_count","status","total_amount",
                    "created_at","updated_at"], R)
                copy_rows(f"{s}.stay", ["stay_id","reservation_id","room_id","stay_date","rate_applied"], S)
                copy_rows(f"{s}.payment", ["payment_id","reservation_id","amount","method","paid_at"], P)
                copy_rows(f"{s}.fnb_transaction", ["txn_id","reservation_id","txn_date","amount"], F)
                conn.commit(); R, S, P, F = [], [], [], []
                print(f"  {accepted:,}/{target:,}", flush=True)

    copy_rows(f"{s}.reservation", ["reservation_id","guest_id","channel_code","booking_date",
        "check_in_date","check_out_date","guest_count","status","total_amount",
        "created_at","updated_at"], R)
    copy_rows(f"{s}.stay", ["stay_id","reservation_id","room_id","stay_date","rate_applied"], S)
    copy_rows(f"{s}.payment", ["payment_id","reservation_id","amount","method","paid_at"], P)
    copy_rows(f"{s}.fnb_transaction", ["txn_id","reservation_id","txn_date","amount"], F)
    conn.commit()
    grand += accepted
    print(f"  done: {accepted:,}", flush=True)

print(f"TOTAL RESERVATIONS: {grand:,}")

# ---------- FX used for Agoda USD ----------
fx, last = {}, 16250.0
try:
    r = requests.get("https://api.frankfurter.app/2026-11-01..2026-12-31",
                     params={"from": "USD", "to": "IDR"}, timeout=20)
    fx = {k: v["IDR"] for k, v in r.json()["rates"].items()}
    print(f"FX: {len(fx)} rates from Frankfurter")
except Exception as e:
    print(f"FX fetch failed ({e}); fallback {last}")

def rate_for(d):
    global last
    if d.isoformat() in fx:
        last = fx[d.isoformat()]
    return last

pd.DataFrame([(k, v) for k, v in sorted(fx.items())],
             columns=["date", "usd_idr"]).to_csv(f"{STATIC}/fx_used.csv", index=False)

# ---------- OTA CSVs ----------
for month in ("2026-11", "2026-12"):
    tvl, agd = [], []
    for o in ota_rows:
        if o["ci"].strftime("%Y-%m") != month:
            continue
        ref = o["rid"].replace("-", "")
        if o["ch"] == "OTA_TVL":
            if o["st"] == "no_show":
                continue
            pct = random.choice([15.0, 17.5, 20.0])
            tvl.append({"booking_ref": "TVL" + ref, "hotel_code": f"P{o['pi']}",
                        "checkin": o["ci"].strftime("%d/%m/%Y"),
                        "checkout": o["co"].strftime("%d/%m/%Y"),
                        "room_category": o["rt"], "gross_amount": f"{o['total']:.2f}",
                        "commission_pct": pct,
                        "status": "CANCELLED" if o["st"] == "cancelled" else "CONFIRMED"})
        else:
            usd = rng.random() < .30
            rt = rate_for(o["ci"])
            net = round(o["total"] / rt, 2) if usd else round(o["total"], 2)
            agd.append({"ref_no": "AGD" + ref, "property": f"Nusantara {CITIES[o['pi']-1]}",
                        "arrival_date": o["ci"].isoformat(),
                        "departure_date": o["co"].isoformat(), "room_name": o["rt"],
                        "net_rate": net, "currency": "USD" if usd else "IDR",
                        "commission": round(net * .18, 2),
                        "booking_status": {"cancelled": "Cancelled", "no_show": "No-Show"}
                                          .get(o["st"], "Confirmed")})
    if INJECT_DIRTY and len(tvl) >= 2:
        tvl += [{"booking_ref": "TVL" + "0" * 32, "hotel_code": "P1",
                 "checkin": "15/11/2026", "checkout": "18/11/2026",
                 "room_category": "Deluxe", "gross_amount": "1000000",
                 "commission_pct": 15.0, "status": "CONFIRMED"},
                {"booking_ref": tvl[0]["booking_ref"], "hotel_code": "P1",
                 "checkin": "31/31/2026", "checkout": "18/11/2026",
                 "room_category": "Deluxe", "gross_amount": "1000000",
                 "commission_pct": 15.0, "status": "CONFIRMED"},
                {"booking_ref": tvl[1]["booking_ref"], "hotel_code": "P1",
                 "checkin": "18/11/2026", "checkout": "15/11/2026",
                 "room_category": "Deluxe", "gross_amount": "-500",
                 "commission_pct": 15.0, "status": "CONFIRMED"}]
    pd.DataFrame(tvl).to_csv(f"{OTA}/traveloka_{month}.csv", index=False)
    pd.DataFrame(agd).to_csv(f"{OTA}/agoda_{month}.csv", index=False)
    print(f"OTA {month}: TVL {len(tvl)}, AGD {len(agd)}")

# ---------- static files ----------
hol = []
for y in range(2024, 2028):
    hol += [(f"{y}-01-01", "Tahun Baru Masehi", False),
            (f"{y}-03-19", "Hari Suci Nyepi (perkiraan)", False),
            (f"{y}-03-21", "Idul Fitri (perkiraan)", False),
            (f"{y}-03-20", "Cuti Bersama Idul Fitri", True),
            (f"{y}-05-27", "Idul Adha (perkiraan)", False),
            (f"{y}-08-17", "Hari Kemerdekaan RI", False),
            (f"{y}-12-25", "Hari Natal", False),
            (f"{y}-12-26", "Cuti Bersama Natal", True)]
pd.DataFrame(hol, columns=["date", "holiday_name", "is_cuti_bersama"]) \
  .to_csv(f"{STATIC}/libur_nasional.csv", index=False)

tarif = [{"property_id": f"P{p}", "room_type": RT_CODE[k], "season": sn,
          "rate_idr": round(BASE_RATE[k] * f)}
         for p in range(1, 6) for k in range(3)
         for sn, f in [("low", .85), ("high", 1.15), ("peak", 1.35)]]
tgt = []
for p, tot in zip(range(1, 6), [150, 120, 130, 100, 100]):
    for m in range(1, 13):
        occ = round(float(rng.uniform(.60, .75)), 3)
        dim = (date(2026 + m // 12, m % 12 + 1, 1) - date(2026, m, 1)).days
        tgt.append({"property_id": f"P{p}", "month": f"2026-{m:02d}-01",
                    "target_occupancy": occ,
                    "target_revenue": round(tot * dim * occ * 800_000, 2)})
with pd.ExcelWriter(f"{STATIC}/tarif_target_2026.xlsx") as xw:
    pd.DataFrame(tarif).to_excel(xw, sheet_name="tarif", index=False)
    pd.DataFrame(tgt).to_excel(xw, sheet_name="target", index=False)

norm = sorted({n.lower().strip() for grp in RT_NAMES for n in grp})
lut = {"standard": "STD", "standard room": "STD", "std": "STD",
       "deluxe": "DLX", "deluxe room": "DLX", "dlx": "DLX",
       "suite": "SUITE", "suite room": "SUITE", "executive suite": "SUITE"}
pd.DataFrame([(n, lut[n]) for n in norm],
             columns=["source_name_norm", "room_type_code"]) \
  .to_csv(f"{STATIC}/room_type_mapping.csv", index=False)

cur.close(); conn.close()
print("DONE")