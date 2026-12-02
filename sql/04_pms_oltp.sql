\set ON_ERROR_STOP on

CREATE SCHEMA IF NOT EXISTS pms_p1;
CREATE SCHEMA IF NOT EXISTS pms_p2;
CREATE SCHEMA IF NOT EXISTS pms_p3;
CREATE SCHEMA IF NOT EXISTS pms_p4;
CREATE SCHEMA IF NOT EXISTS pms_p5;

DO $$
DECLARE
    s TEXT;
    schemas TEXT[] := ARRAY['pms_p1','pms_p2','pms_p3','pms_p4','pms_p5'];
BEGIN
    FOREACH s IN ARRAY schemas
    LOOP
        -- PostgreSQL has no CREATE TYPE IF NOT EXISTS -> check pg_type
        IF NOT EXISTS (
            SELECT 1
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = s AND t.typname = 'reservation_status'
        ) THEN
            EXECUTE format(
                'CREATE TYPE %I.reservation_status AS ENUM '
                '(''booked'',''checked_in'',''checked_out'',''cancelled'',''no_show'')', s);
        END IF;

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.property (
                property_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                name        varchar(100) NOT NULL,
                city        varchar(60)  NOT NULL,
                star_rating smallint,
                total_rooms int
            )', s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.room_type (
                room_type_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                name         varchar(50) NOT NULL,
                capacity     smallint,
                base_rate    numeric(12,2)
            )', s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.room (
                room_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                room_number  varchar(10) NOT NULL,
                room_type_id uuid NOT NULL REFERENCES %I.room_type(room_type_id),
                floor        smallint,
                status       varchar(20)
            )', s, s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.guest (
                guest_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                full_name varchar(120),
                email     varchar(120),
                phone     varchar(30),
                country   varchar(60)
            )', s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.reservation (
                reservation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                guest_id       uuid NOT NULL REFERENCES %I.guest(guest_id),
                channel_code   varchar(20) NOT NULL,
                booking_date   date NOT NULL,
                check_in_date  date NOT NULL,
                check_out_date date NOT NULL,
                guest_count    smallint,
                status         %I.reservation_status NOT NULL,
                total_amount   numeric(14,2),
                created_at     timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at     timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
            )', s, s, s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.stay (
                stay_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                room_id        uuid NOT NULL REFERENCES %I.room(room_id),
                stay_date      date NOT NULL,
                rate_applied   numeric(12,2)
            )', s, s, s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.payment (
                payment_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                amount         numeric(14,2) NOT NULL,
                method         varchar(20),
                paid_at        timestamp
            )', s, s);

        EXECUTE format('
            CREATE TABLE IF NOT EXISTS %I.fnb_transaction (
                txn_id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                reservation_id uuid NOT NULL REFERENCES %I.reservation(reservation_id),
                txn_date       date NOT NULL,
                amount         numeric(14,2) NOT NULL
            )', s, s);

        -- index used by the incremental extractor
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I.reservation (updated_at)',
                       'ix_reservation_updated_at', s);
    END LOOP;
END $$;

-- Base properties (idempotent)
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN
        SELECT * FROM (VALUES
            ('pms_p1','Nusantara Surabaya',  'Surabaya',   4, 150),
            ('pms_p2','Nusantara Yogyakarta','Yogyakarta', 3, 120),
            ('pms_p3','Nusantara Bandung',   'Bandung',    4, 130),
            ('pms_p4','Nusantara Makassar',  'Makassar',   3, 100),
            ('pms_p5','Nusantara Denpasar',  'Denpasar',   4, 100)
        ) AS t(sch, nm, city, stars, rooms)
    LOOP
        EXECUTE format(
            'INSERT INTO %I.property (name, city, star_rating, total_rooms)
             SELECT %L, %L, %s, %s
             WHERE NOT EXISTS (SELECT 1 FROM %I.property)',
            r.sch, r.nm, r.city, r.stars, r.rooms, r.sch);
    END LOOP;
END $$;