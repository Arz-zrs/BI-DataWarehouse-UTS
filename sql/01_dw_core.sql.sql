\set ON_ERROR_STOP on

CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS dw;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS etl;

-- ==========================================
-- DIMENSIONS
-- ==========================================
CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_key        INT PRIMARY KEY,
    full_date       DATE NOT NULL UNIQUE,
    day_name        VARCHAR(10),
    week_of_year    SMALLINT,
    month           SMALLINT,
    month_name      VARCHAR(12),
    quarter         SMALLINT,
    year            SMALLINT,
    is_weekend      BOOLEAN,
    is_holiday      BOOLEAN,
    holiday_name    VARCHAR(80),
    is_cuti_bersama BOOLEAN,
    season          VARCHAR(10)
);

CREATE TABLE IF NOT EXISTS dw.dim_property (
    property_key  SERIAL PRIMARY KEY,
    property_id   UUID NOT NULL UNIQUE,
    property_code VARCHAR(10) UNIQUE,          
    name          VARCHAR(100) NOT NULL,
    city          VARCHAR(60),
    star_rating   SMALLINT,
    total_rooms   INT
);

CREATE TABLE IF NOT EXISTS dw.dim_room_type (
    room_type_key  SERIAL PRIMARY KEY,
    room_type_code VARCHAR(20) NOT NULL UNIQUE,
    name           VARCHAR(50) NOT NULL,
    capacity       SMALLINT
);

CREATE TABLE IF NOT EXISTS dw.dim_channel (
    channel_key   SERIAL PRIMARY KEY,
    channel_code  VARCHAR(20) NOT NULL UNIQUE,
    channel_name  VARCHAR(60),
    channel_group VARCHAR(10)
);

CREATE TABLE IF NOT EXISTS dw.dim_guest (
    guest_key  SERIAL PRIMARY KEY,
    guest_id   UUID NOT NULL UNIQUE,
    guest_hash CHAR(64) NOT NULL,
    country    VARCHAR(60)
);

CREATE TABLE IF NOT EXISTS dw.dim_weather (
    weather_key       SERIAL PRIMARY KEY,
    date_key          INT NOT NULL REFERENCES dw.dim_date(date_key),
    city              VARCHAR(60) NOT NULL,
    temperature_max_c NUMERIC(4,1),
    precipitation_mm  NUMERIC(6,1),
    weather_category  VARCHAR(20),
    UNIQUE (date_key, city)
);

-- ==========================================
-- ETL CONTROL TABLES
-- ==========================================
CREATE TABLE IF NOT EXISTS etl.etl_log (
    log_id         BIGSERIAL PRIMARY KEY,
    run_id         UUID,
    job_name       VARCHAR(100) NOT NULL,
    source_name    VARCHAR(100),
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ,
    status         VARCHAR(20) NOT NULL DEFAULT 'running'
                   CHECK (status IN ('running','success','failed','skipped')),
    rows_extracted BIGINT DEFAULT 0,
    rows_loaded    BIGINT DEFAULT 0,
    rows_rejected  BIGINT DEFAULT 0,
    message        TEXT
);
CREATE INDEX IF NOT EXISTS ix_etl_log_run  ON etl.etl_log (run_id);
CREATE INDEX IF NOT EXISTS ix_etl_log_time ON etl.etl_log (started_at DESC);

CREATE TABLE IF NOT EXISTS etl.etl_watermark (
    source_name    VARCHAR(100) PRIMARY KEY,
    last_watermark TIMESTAMPTZ NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS etl.etl_reject (
    reject_id    BIGSERIAL PRIMARY KEY,
    run_id       UUID,
    job_name     VARCHAR(100),
    source_name  VARCHAR(100),
    business_key VARCHAR(255),
    reason       TEXT NOT NULL,
    raw_data     JSONB,
    rejected_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_etl_reject_run ON etl.etl_reject (run_id);

CREATE TABLE IF NOT EXISTS etl.etl_file (
    file_name    VARCHAR(255) PRIMARY KEY,
    file_hash    CHAR(64) NOT NULL,
    vendor       VARCHAR(40),
    rows_loaded  BIGINT,
    archive_path TEXT,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Standard room-type codes (conformed dimension)
CREATE TABLE IF NOT EXISTS etl.map_room_type_name (
    source_name_norm VARCHAR(80) PRIMARY KEY,
    room_type_code   VARCHAR(20) NOT NULL REFERENCES dw.dim_room_type(room_type_code)
);

-- Per-property UUID -> standard code
CREATE TABLE IF NOT EXISTS etl.map_room_type (
    property_id         UUID NOT NULL,
    source_room_type_id UUID NOT NULL,
    room_type_code      VARCHAR(20) NOT NULL REFERENCES dw.dim_room_type(room_type_code),
    PRIMARY KEY (property_id, source_room_type_id)
);

-- ADDED: daily USD->IDR for Agoda conversion
CREATE TABLE IF NOT EXISTS etl.fx_rate (
    rate_date      DATE NOT NULL,
    base_currency  CHAR(3) NOT NULL DEFAULT 'USD',
    quote_currency CHAR(3) NOT NULL DEFAULT 'IDR',
    rate           NUMERIC(18,6) NOT NULL CHECK (rate > 0),
    fetched_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (rate_date, base_currency, quote_currency)
);

-- ==========================================
-- FACTS (partitioned)
-- ==========================================
CREATE SEQUENCE IF NOT EXISTS dw.seq_reservation_key;
CREATE SEQUENCE IF NOT EXISTS dw.seq_revenue_key;

CREATE TABLE IF NOT EXISTS dw.fact_reservation (
    reservation_key       BIGINT NOT NULL DEFAULT nextval('dw.seq_reservation_key'),
    reservation_id        UUID NOT NULL,
    booking_date_key      INT NOT NULL REFERENCES dw.dim_date(date_key),
    check_in_date_key     INT NOT NULL REFERENCES dw.dim_date(date_key),
    check_out_date_key    INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key          INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key         INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    channel_key           INT NOT NULL REFERENCES dw.dim_channel(channel_key),
    guest_key             INT NOT NULL REFERENCES dw.dim_guest(guest_key),
    status                VARCHAR(20) NOT NULL,
    room_nights           SMALLINT,
    guest_count           SMALLINT,
    lead_time_days        SMALLINT,
    total_amount_idr      NUMERIC(14,2),
    commission_amount_idr NUMERIC(14,2),
    is_cancelled          BOOLEAN,
    is_no_show            BOOLEAN,
    updated_at            TIMESTAMP,
    PRIMARY KEY (reservation_key, check_in_date_key),
    UNIQUE (reservation_id, check_in_date_key)
) PARTITION BY RANGE (check_in_date_key);

CREATE TABLE IF NOT EXISTS dw.fact_daily_room_occupancy (
    date_key           INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key       INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key      INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    weather_key        INT REFERENCES dw.dim_weather(weather_key),
    rooms_available    SMALLINT NOT NULL,
    rooms_sold         SMALLINT NOT NULL,
    rooms_out_of_order SMALLINT,
    room_revenue_idr   NUMERIC(14,2),
    PRIMARY KEY (date_key, property_key, room_type_key)
) PARTITION BY RANGE (date_key);

CREATE TABLE IF NOT EXISTS dw.fact_revenue (
    revenue_key      BIGINT NOT NULL DEFAULT nextval('dw.seq_revenue_key'),
    date_key         INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key     INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key    INT REFERENCES dw.dim_room_type(room_type_key),
    channel_key      INT NOT NULL REFERENCES dw.dim_channel(channel_key),
    reservation_id   UUID,
    revenue_category VARCHAR(20) NOT NULL CHECK (revenue_category IN ('room','fnb','other')),
    amount_idr       NUMERIC(14,2) NOT NULL,
    PRIMARY KEY (revenue_key, date_key)
) PARTITION BY RANGE (date_key);

CREATE TABLE IF NOT EXISTS dw.fact_kpi_target (
    property_key       INT NOT NULL REFERENCES dw.dim_property(property_key),
    month_date_key     INT NOT NULL REFERENCES dw.dim_date(date_key),
    target_occupancy   NUMERIC(4,3) CHECK (target_occupancy BETWEEN 0 AND 1),
    target_revenue_idr NUMERIC(16,2) CHECK (target_revenue_idr >= 0),
    PRIMARY KEY (property_key, month_date_key)
);

CREATE TABLE IF NOT EXISTS dw.ref_rate_card (
    property_key  INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    season        VARCHAR(10) NOT NULL CHECK (season IN ('low','high','peak')),
    rate_idr      NUMERIC(12,2) NOT NULL,
    PRIMARY KEY (property_key, room_type_key, season)
);

-- ==========================================
-- PARTITIONS: 2013-2029 (covers dim_date range)
-- BRIN is built per-partition (correlates with physical order)
-- ==========================================
DO $$
DECLARE
    y int; m date;
    sk int; ek int;
    part text;
BEGIN
    -- fact_reservation: yearly
    FOR y IN 2013..2029 LOOP
        part := 'fact_reservation_' || y;
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS dw.%I PARTITION OF dw.fact_reservation
             FOR VALUES FROM (%s) TO (%s)',
            part, y*10000+101, (y+1)*10000+101);
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON dw.%I USING brin (check_in_date_key)',
                       'brin_'||part, part);
    END LOOP;

    -- occupancy + revenue: monthly
    FOR m IN SELECT generate_series('2013-01-01'::date,'2029-12-01'::date,'1 month')::date LOOP
        sk   := to_char(m,'YYYYMMDD')::int;
        ek   := to_char(m + interval '1 month','YYYYMMDD')::int;
        part := to_char(m,'YYYY_MM');

        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS dw.%I PARTITION OF dw.fact_daily_room_occupancy
             FOR VALUES FROM (%s) TO (%s)', 'fact_daily_room_occupancy_'||part, sk, ek);
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON dw.%I USING brin (date_key)',
                       'brin_occ_'||part, 'fact_daily_room_occupancy_'||part);

        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS dw.%I PARTITION OF dw.fact_revenue
             FOR VALUES FROM (%s) TO (%s)', 'fact_revenue_'||part, sk, ek);
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON dw.%I USING brin (date_key)',
                       'brin_rev_'||part, 'fact_revenue_'||part);
    END LOOP;
END $$;

-- DEFAULT partitions catch the Unknown date key (-1)
CREATE TABLE IF NOT EXISTS dw.fact_reservation_default
    PARTITION OF dw.fact_reservation DEFAULT;
CREATE TABLE IF NOT EXISTS dw.fact_daily_room_occupancy_default
    PARTITION OF dw.fact_daily_room_occupancy DEFAULT;
CREATE TABLE IF NOT EXISTS dw.fact_revenue_default
    PARTITION OF dw.fact_revenue DEFAULT;

-- B-tree on foreign keys (partitioned index -> cascades to all children)
CREATE INDEX IF NOT EXISTS ix_fr_property ON dw.fact_reservation (property_key);
CREATE INDEX IF NOT EXISTS ix_fr_channel  ON dw.fact_reservation (channel_key);
CREATE INDEX IF NOT EXISTS ix_fr_guest    ON dw.fact_reservation (guest_key);
CREATE INDEX IF NOT EXISTS ix_fr_rtype    ON dw.fact_reservation (room_type_key);
CREATE INDEX IF NOT EXISTS ix_fr_updated  ON dw.fact_reservation (updated_at);

CREATE INDEX IF NOT EXISTS ix_occ_property ON dw.fact_daily_room_occupancy (property_key);
CREATE INDEX IF NOT EXISTS ix_occ_rtype    ON dw.fact_daily_room_occupancy (room_type_key);

CREATE INDEX IF NOT EXISTS ix_rev_property ON dw.fact_revenue (property_key);
CREATE INDEX IF NOT EXISTS ix_rev_channel  ON dw.fact_revenue (channel_key);
CREATE INDEX IF NOT EXISTS ix_rev_resid    ON dw.fact_revenue (reservation_id);