import os
import random
import pandas as pd
import numpy as np
from faker import Faker
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import execute_values
from sqlalchemy import create_engine

# ==========================================
# CONFIGURATION
# ==========================================
PMS_DB_URL = "postgresql://pms_app:pms_pass@localhost:5432/pms_db"
DATA_DIR = "data"
OTA_DIR = os.path.join(DATA_DIR, "ota_inbox")
STATIC_DIR = os.path.join(DATA_DIR, "static")

fake = Fake()
fake.seed_instance(42)
np.random.seed(42)

# Create directories
os.makedirs(OTA_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

# ==========================================
# 1. GENERATE PMS OLTP DATA (1M Reservations)
# ==========================================
def generate_pms_data():
    print("Connecting to PMS Database...")
    engine = create_engine(PMS_DB_URL)
    conn = engine.connect()
    
    # Clear existing data (optional, for re-runs)
    for i in range(1, 6):
        schema = f"pms_p{i}"
        conn.execute(f"TRUNCATE {schema}.fnb_transaction, {schema}.payment, {schema}.stay, {schema}.reservation, {schema}.room, {schema}.room_type, {schema}.guest RESTART IDENTITY CASCADE;")
    
    print("Generating 200,000 Guests...")
    guests = []
    for _ in range(200000):
        guests.append((
            fake.uuid4(),
            fake.name(),
            fake.email(),
            fake.phone_number()[:30],
            fake.country()
        ))
    execute_values(conn, "INSERT INTO pms_p1.guest (guest_id, full_name, email, phone, country) VALUES %s", guests)
    # Copy guests to other schemas for simplicity in this mock setup
    for i in range(2, 6):
        conn.execute(f"INSERT INTO pms_p{i}.guest SELECT * FROM pms_p1.guest;")

    print("Generating Rooms and Room Types for 5 Properties...")
    room_types = [
        ("Standard", 2, 500000),
        ("Deluxe", 3, 850000),
        ("Suite", 4, 1500000)
    ]
    
    all_rooms = {f"pms_p{i}": [] for i in range(1, 6)}
    for i in range(1, 6):
        schema = f"pms_p{i}"
        rt_ids = []
        for name, cap, rate in room_types:
            rt_id = fake.uuid4()
            rt_ids.append(rt_id)
            conn.execute(f"INSERT INTO {schema}.room_type (room_type_id, name, capacity, base_rate) VALUES ('{rt_id}', '{name}', {cap}, {rate})")
        
        # Generate ~120 rooms per property
        for r in range(1, 121):
            rt_id = random.choice(rt_ids)
            room_id = fake.uuid4()
            all_rooms[schema].append((room_id, f"{r:03d}", rt_id, (r // 20) + 1, "vacant"))
        
        execute_values(conn, f"INSERT INTO {schema}.room (room_id, room_number, room_type_id, floor, status) VALUES %s", all_rooms[schema])

    print("Generating 1,000,000 Reservations, Stays, Payments, and F&B...")
    channels = ["WEB", "WALKIN", "PHONE", "OTA_TVL", "OTA_AGD"]
    statuses = ["booked", "checked_in", "checked_out", "cancelled", "no_show"]
    status_weights = [0.1, 0.1, 0.6, 0.15, 0.05] # Mostly checked_out
    
    start_date = datetime(2014, 1, 1)
    end_date = datetime(2026, 12, 2)
    date_range = (end_date - start_date).days

    batch_size = 50000
    total_reservations = 1000000
    
    for i in range(1, 6):
        schema = f"pms_p{i}"
        print(f"  Processing {schema} (200,000 reservations)...")
        
        res_batch, stay_batch, pay_batch, fnb_batch = [], [], [], []
        
        for _ in range(200000):
            res_id = fake.uuid4()
            guest_id = guests[random.randint(0, 199999)][0]
            channel = random.choice(channels)
            
            booking_date = start_date + timedelta(days=random.randint(0, date_range))
            stay_duration = random.randint(1, 5)
            check_in = booking_date + timedelta(days=random.randint(0, 30))
            check_out = check_in + timedelta(days=stay_duration)
            
            status = np.random.choice(statuses, p=status_weights)
            total_amount = random.randint(500000, 5000000)
            
            res_batch.append((
                res_id, guest_id, channel, booking_date.date(), check_in.date(), 
                check_out.date(), random.randint(1, 4), status, total_amount, 
                booking_date, booking_date
            ))
            
            # Generate Stays
            room_id = random.choice(all_rooms[schema])[0]
            for d in range(stay_duration):
                stay_date = check_in + timedelta(days=d)
                stay_batch.append((fake.uuid4(), res_id, room_id, stay_date.date(), total_amount / stay_duration))
            
            # Generate Payment (if not cancelled)
            if status != "cancelled":
                pay_batch.append((fake.uuid4(), res_id, total_amount, random.choice(["credit_card", "bank_transfer", "cash"]), booking_date))
                
            # Generate F&B (70% chance)
            if random.random() < 0.7 and status == "checked_out":
                fnb_batch.append((fake.uuid4(), res_id, check_in.date(), random.randint(50000, 500000)))

            if len(res_batch) >= batch_size:
                execute_values(conn, f"INSERT INTO {schema}.reservation (reservation_id, guest_id, channel_code, booking_date, check_in_date, check_out_date, guest_count, status, total_amount, created_at, updated_at) VALUES %s", res_batch)
                execute_values(conn, f"INSERT INTO {schema}.stay (stay_id, reservation_id, room_id, stay_date, rate_applied) VALUES %s", stay_batch)
                if pay_batch: execute_values(conn, f"INSERT INTO {schema}.payment (payment_id, reservation_id, amount, method, paid_at) VALUES %s", pay_batch)
                if fnb_batch: execute_values(conn, f"INSERT INTO {schema}.fnb_transaction (txn_id, reservation_id, txn_date, amount) VALUES %s", fnb_batch)
                res_batch, stay_batch, pay_batch, fnb_batch = [], [], [], []

        # Insert remaining
        if res_batch:
            execute_values(conn, f"INSERT INTO {schema}.reservation VALUES %s", res_batch)
            execute_values(conn, f"INSERT INTO {schema}.stay VALUES %s", stay_batch)
            if pay_batch: execute_values(conn, f"INSERT INTO {schema}.payment VALUES %s", pay_batch)
            if fnb_batch: execute_values(conn, f"INSERT INTO {schema}.fnb_transaction VALUES %s", fnb_batch)

    conn.close()
    print("PMS Data Generation Complete!")

# ==========================================
# 2. GENERATE EXTERNAL FILES
# ==========================================
def generate_external_files():
    print("Generating External Files...")
    
    # A. Traveloka CSV (Format: dd/mm/yyyy, IDR)
    tvl_data = []
    for _ in range(500):
        checkin = datetime(2026, 11, random.randint(1, 28))
        checkout = checkin + timedelta(days=random.randint(1, 3))
        tvl_data.append({
            "booking_ref": f"TVL{fake.uuid4().replace('-', '')[:12]}",
            "hotel_code": f"P{random.randint(1,5)}",
            "checkin": checkin.strftime("%d/%m/%Y"),
            "checkout": checkout.strftime("%d/%m/%Y"),
            "room_category": random.choice(["Standard", "Deluxe", "Suite"]),
            "gross_amount": random.randint(800000, 3000000),
            "commission_pct": random.choice([15.0, 17.5, 20.0]),
            "status": random.choice(["CONFIRMED", "CANCELLED"])
        })
    pd.DataFrame(tvl_data).to_csv(os.path.join(OTA_DIR, "traveloka_nov_2026.csv"), index=False)

    # B. Agoda CSV (Format: yyyy-mm-dd, Mixed Currency)
    agd_data = []
    for _ in range(500):
        arrival = datetime(2026, 11, random.randint(1, 28))
        departure = arrival + timedelta(days=random.randint(1, 3))
        is_usd = random.random() < 0.3
        currency = "USD" if is_usd else "IDR"
        rate = random.randint(50, 150) if is_usd else random.randint(800000, 3000000)
        
        agd_data.append({
            "ref_no": f"AGD{fake.uuid4().replace('-', '')[:12]}",
            "property": f"Nusantara Property {random.randint(1,5)}",
            "arrival_date": arrival.strftime("%Y-%m-%d"),
            "departure_date": departure.strftime("%Y-%m-%d"),
            "room_name": random.choice(["STD", "DLX", "SUITE"]),
            "net_rate": rate,
            "currency": currency,
            "commission": round(rate * 0.18, 2),
            "booking_status": random.choice(["Confirmed", "Cancelled", "No-Show"])
        })
    pd.DataFrame(agd_data).to_csv(os.path.join(OTA_DIR, "agoda_nov_2026.csv"), index=False)

    # C. National Holidays CSV
    holidays = [
        ("2026-01-01", "Tahun Baru Masehi", False),
        ("2026-02-17", "Isra Mikraj Nabi Muhammad SAW", False),
        ("2026-03-19", "Hari Suci Nyepi", False),
        ("2026-03-20", "Cuti Bersama Idul Fitri", True),
        ("2026-03-21", "Idul Fitri", False),
        ("2026-05-27", "Idul Adha", False),
        ("2026-08-17", "Hari Kemerdekaan RI", False),
        ("2026-12-25", "Hari Natal", False),
        ("2026-12-26", "Cuti Bersama Natal", True)
    ]
    pd.DataFrame(holidays, columns=["date", "holiday_name", "is_cuti_bersama"]).to_csv(
        os.path.join(STATIC_DIR, "libur_nasional.csv"), index=False
    )

    # D. Rate Card and Targets XLSX
    with pd.ExcelWriter(os.path.join(STATIC_DIR, "tarif_target_2026.xlsx")) as writer:
        # Tarif Sheet
        tarif_data = []
        for p in range(1, 6):
            for rt in ["STD", "DLX", "SUITE"]:
                for season in ["low", "high", "peak"]:
                    base = 500000 if rt == "STD" else (850000 if rt == "DLX" else 1500000)
                    mult = 0.8 if season == "low" else (1.2 if season == "high" else 1.5)
                    tarif_data.append({
                        "property_id": f"P{p}",
                        "room_type": rt,
                        "season": season,
                        "rate_idr": int(base * mult)
                    })
        pd.DataFrame(tarif_data).to_excel(writer, sheet_name="tarif", index=False)

        # Target Sheet
        target_data = []
        for p in range(1, 6):
            for m in range(1, 13):
                target_data.append({
                    "property_id": f"P{p}",
                    "month": f"2026-{m:02d}-01",
                    "target_occupancy": round(random.uniform(0.65, 0.85), 3),
                    "target_revenue": random.randint(500000000, 1500000000)
                })
        pd.DataFrame(target_data).to_excel(writer, sheet_name="target", index=False)

    print("External Files Generation Complete!")

if __name__ == "__main__":
    generate_pms_data()
    generate_external_files()
    print("\n✅ ALL SYNTHETIC DATA GENERATED SUCCESSFULLY!")