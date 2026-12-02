-- ==========================================
-- PMS OLTP DATABASE SETUP (pms_db)
-- ==========================================

-- 1. Create Schemas
CREATE SCHEMA IF NOT EXISTS pms_p1;
CREATE SCHEMA IF NOT EXISTS pms_p2;
CREATE SCHEMA IF NOT EXISTS pms_p3;
CREATE SCHEMA IF NOT EXISTS pms_p4;
CREATE SCHEMA IF NOT EXISTS pms_p5;

-- 2. Create Tables in each schema using a DO block
DO $$
DECLARE
    s TEXT;
    schemas TEXT[] := ARRAY['pms_p1', 'pms_p2', 'pms_p3', 'pms_p4', 'pms_p5'];
BEGIN
    FOREACH s IN ARRAY schemas
    LOOP
        -- Create Enum Type for Reservation Status
        EXECUTE format('CREATE TYPE IF NOT EXISTS %I.reservation_status AS ENUM (''booked'', ''checked_in'', ''checked_out'', ''cancelled'', ''no_show'')', s);
        
        -- Property Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.property (
                property_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                name varchar(100) NOT NULL,
                city varchar(60) NOT NULL,
                star_rating smallint,
                total_rooms int
            )', s);

        -- Room Type Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.room_type (
                room_type_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                name varchar(50) NOT NULL,
                capacity smallint,
                base_rate numeric(12,2)
            )', s);

        -- Room Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.room (
                room_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                room_number varchar(10) NOT NULL,
                room_type_id uuid NOT NULL REFERENCES %I.room_type(room_type_id),
                floor smallint,
                status varchar(20)
            )', s);

        -- Guest Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.guest (
                guest_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                full_name varchar(120),
                email varchar(120),
                phone varchar(30),
                country varchar(60)
            )', s);

        -- Reservation Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.reservation (
                reservation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                guest_id uuid NOT NULL REFERENCES %I.guest(guest_id),
                channel_code varchar(20) NOT NULL,
                booking_date date NOT NULL,
                check_in_date date NOT NULL,
                check_out_date date NOT NULL,
                guest_count smallint,
                status %I.reservation_status NOT NULL,
                total_amount numeric(14,2),
                created_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
            )', s, s);

        -- Stay Table (One row per night)
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.stay (
                stay_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                room_id uuid NOT NULL REFERENCES %I.room(room_id),
                stay_date date NOT NULL,
                rate_applied numeric(12,2)
            )', s);

        -- Payment Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.payment (
                payment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                amount numeric(14,2) NOT NULL,
                method varchar(20),
                paid_at timestamp
            )', s);

        -- F&B Transaction Table
        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.fnb_transaction (
                txn_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                txn_date date NOT NULL,
                amount numeric(14,2) NOT NULL
            )', s);
    END LOOP;
END $$;

-- 3. Insert Base Property Data (The 5 Hotels totaling ~600 rooms)
INSERT INTO pms_p1.property (name, city, star_rating, total_rooms) VALUES ('Nusantara Surabaya', 'Surabaya', 4, 150);
INSERT INTO pms_p2.property (name, city, star_rating, total_rooms) VALUES ('Nusantara Yogyakarta', 'Yogyakarta', 3, 120);
INSERT INTO pms_p3.property (name, city, star_rating, total_rooms) VALUES ('Nusantara Bandung', 'Bandung', 4, 130);
INSERT INTO pms_p4.property (name, city, star_rating, total_rooms) VALUES ('Nusantara Makassar', 'Makassar', 3, 100);
INSERT INTO pms_p5.property (name, city, star_rating, total_rooms) VALUES ('Nusantara Denpasar', 'Denpasar', 4, 100);