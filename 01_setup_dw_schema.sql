-- ==========================================
-- 1. CREATE SCHEMAS
-- ==========================================
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS dw;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS etl;

-- ==========================================
-- 2. ETL TRACKING & MAPPING TABLES
-- ==========================================
CREATE TABLE etl.etl_log (
    log_id SERIAL PRIMARY KEY,
    job_name VARCHAR(100) NOT NULL,
    start_time TIMESTAMP NOT NULL,
    end_time TIMESTAMP,
    status VARCHAR(20) NOT NULL, 
    rows_extracted INT DEFAULT 0,
    rows_loaded INT DEFAULT 0,
    rows_rejected INT DEFAULT 0,
    error_message TEXT
);

CREATE TABLE etl.etl_watermark (
    source_name VARCHAR(100) PRIMARY KEY,
    last_watermark TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE etl.etl_reject (
    reject_id SERIAL PRIMARY KEY,
    job_name VARCHAR(100),
    source_table VARCHAR(100),
    business_key VARCHAR(255),
    reject_reason TEXT,
    raw_data JSONB,
    rejected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE etl.etl_file (
    file_name VARCHAR(255) PRIMARY KEY,
    file_hash VARCHAR(64),
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE etl.map_room_type (
    property_id UUID,
    source_room_type_id UUID,
    standard_room_type_code VARCHAR(20),
    PRIMARY KEY (property_id, source_room_type_id)
);

-- ==========================================
-- 3. DATA WAREHOUSE DIMENSIONS
-- ==========================================
CREATE TABLE dw.dim_date (
    date_key INT PRIMARY KEY,
    full_date DATE NOT NULL UNIQUE,
    day_name VARCHAR(10),
    week_of_year SMALLINT,
    month SMALLINT,
    month_name VARCHAR(12),
    quarter SMALLINT,
    year SMALLINT,
    is_weekend BOOLEAN,
    is_holiday BOOLEAN,
    holiday_name VARCHAR(80),
    is_cuti_bersama BOOLEAN,
    season VARCHAR(10)
);

CREATE TABLE dw.dim_property (
    property_key SERIAL PRIMARY KEY,
    property_id UUID NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    city VARCHAR(60),
    star_rating SMALLINT,
    total_rooms INT
);

CREATE TABLE dw.dim_room_type (
    room_type_key SERIAL PRIMARY KEY,
    room_type_code VARCHAR(20) NOT NULL UNIQUE, 
    name VARCHAR(50) NOT NULL,
    capacity SMALLINT
);

CREATE TABLE dw.dim_channel (
    channel_key SERIAL PRIMARY KEY,
    channel_code VARCHAR(20) NOT NULL UNIQUE,
    channel_name VARCHAR(60),
    channel_group VARCHAR(10) 
);

CREATE TABLE dw.dim_guest (
    guest_key SERIAL PRIMARY KEY,
    guest_id UUID NOT NULL UNIQUE,
    guest_hash CHAR(64) NOT NULL,
    country VARCHAR(60)
);

CREATE TABLE dw.dim_weather (
    weather_key SERIAL PRIMARY KEY,
    date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    city VARCHAR(60) NOT NULL,
    temperature_max_c NUMERIC(4,1),
    precipitation_mm NUMERIC(6,1),
    weather_category VARCHAR(20),
    UNIQUE (date_key, city)
);

-- ==========================================
-- 4. DATA WAREHOUSE FACTS (PARTITIONED)
-- ==========================================
-- Sequences for Fact Surrogate Keys
CREATE SEQUENCE dw.seq_reservation_key;
CREATE SEQUENCE dw.seq_revenue_key;

-- Fact Reservation (Partitioned by Year on check_in_date_key)
CREATE TABLE dw.fact_reservation (
    reservation_key BIGINT NOT NULL DEFAULT nextval('dw.seq_reservation_key'),
    reservation_id UUID NOT NULL,
    booking_date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    check_in_date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    check_out_date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    channel_key INT NOT NULL REFERENCES dw.dim_channel(channel_key),
    guest_key INT NOT NULL REFERENCES dw.dim_guest(guest_key),
    status VARCHAR(20) NOT NULL,
    room_nights SMALLINT,
    guest_count SMALLINT,
    lead_time_days SMALLINT,
    total_amount_idr NUMERIC(14,2),
    commission_amount_idr NUMERIC(14,2),
    is_cancelled BOOLEAN,
    is_no_show BOOLEAN,
    updated_at TIMESTAMP,
    PRIMARY KEY (reservation_key, check_in_date_key),
    UNIQUE (reservation_id, check_in_date_key)
) PARTITION BY RANGE (check_in_date_key);

-- Create partitions for fact_reservation
CREATE TABLE dw.fact_reservation_2024 PARTITION OF dw.fact_reservation FOR VALUES FROM (20240101) TO (20250101);
CREATE TABLE dw.fact_reservation_2025 PARTITION OF dw.fact_reservation FOR VALUES FROM (20250101) TO (20260101);
CREATE TABLE dw.fact_reservation_2026 PARTITION OF dw.fact_reservation FOR VALUES FROM (20260101) TO (20270101);

-- Fact Daily Room Occupancy (Partitioned by Month on date_key)
CREATE TABLE dw.fact_daily_room_occupancy (
    date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    weather_key INT REFERENCES dw.dim_weather(weather_key),
    rooms_available SMALLINT NOT NULL,
    rooms_sold SMALLINT NOT NULL,
    rooms_out_of_order SMALLINT,
    room_revenue_idr NUMERIC(14,2),
    PRIMARY KEY (date_key, property_key, room_type_key)
) PARTITION BY RANGE (date_key);

-- Create partitions for fact_daily_room_occupancy
CREATE TABLE dw.fact_daily_room_occupancy_2026_01 PARTITION OF dw.fact_daily_room_occupancy FOR VALUES FROM (20260101) TO (20260201);
CREATE TABLE dw.fact_daily_room_occupancy_2026_02 PARTITION OF dw.fact_daily_room_occupancy FOR VALUES FROM (20260201) TO (20260301);
CREATE TABLE dw.fact_daily_room_occupancy_2026_03 PARTITION OF dw.fact_daily_room_occupancy FOR VALUES FROM (20260301) TO (20260401);

-- Fact Revenue (Partitioned by Month on date_key)
CREATE TABLE dw.fact_revenue (
    revenue_key BIGINT NOT NULL DEFAULT nextval('dw.seq_revenue_key'),
    date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    property_key INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key INT REFERENCES dw.dim_room_type(room_type_key),
    channel_key INT NOT NULL REFERENCES dw.dim_channel(channel_key),
    reservation_id UUID, 
    revenue_category VARCHAR(20) NOT NULL,
    amount_idr NUMERIC(14,2) NOT NULL,
    PRIMARY KEY (revenue_key, date_key)
) PARTITION BY RANGE (date_key);

-- Create partitions for fact_revenue
CREATE TABLE dw.fact_revenue_2026_01 PARTITION OF dw.fact_revenue FOR VALUES FROM (20260101) TO (20260201);
CREATE TABLE dw.fact_revenue_2026_02 PARTITION OF dw.fact_revenue FOR VALUES FROM (20260201) TO (20260301);
CREATE TABLE dw.fact_revenue_2026_03 PARTITION OF dw.fact_revenue FOR VALUES FROM (20260301) TO (20260401);

-- Fact KPI Target
CREATE TABLE dw.fact_kpi_target (
    property_key INT NOT NULL REFERENCES dw.dim_property(property_key),
    month_date_key INT NOT NULL REFERENCES dw.dim_date(date_key),
    target_occupancy NUMERIC(4,3),
    target_revenue_idr NUMERIC(16,2),
    PRIMARY KEY (property_key, month_date_key)
);

-- Reference Rate Card
CREATE TABLE dw.ref_rate_card (
    property_key INT NOT NULL REFERENCES dw.dim_property(property_key),
    room_type_key INT NOT NULL REFERENCES dw.dim_room_type(room_type_key),
    season VARCHAR(10) NOT NULL, 
    rate_idr NUMERIC(12,2) NOT NULL,
    PRIMARY KEY (property_key, room_type_key, season)
);