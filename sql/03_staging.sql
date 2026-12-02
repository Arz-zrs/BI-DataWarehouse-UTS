\set ON_ERROR_STOP on
-- Raw landing zone. Append-only during extract; TRUNCATE after a successful load.
-- PII is hashed BEFORE it reaches staging (doc: "email di-hash ... pada tahap staging").

CREATE TABLE IF NOT EXISTS staging.pms_property (
    source_schema text, property_id uuid, name text, city text,
    star_rating int, total_rooms int,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.pms_room_type (
    source_schema text, room_type_id uuid, name text, capacity int, base_rate numeric,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.pms_room (
    source_schema text, room_id uuid, room_number text, room_type_id uuid,
    floor int, status text,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.pms_guest (
    source_schema text, guest_id uuid, guest_hash char(64), country text,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.pms_reservation (
    source_schema text, reservation_id uuid, guest_id uuid, channel_code text,
    booking_date date, check_in_date date, check_out_date date,
    guest_count int, status text, total_amount numeric,
    created_at timestamp, updated_at timestamp,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());
CREATE INDEX IF NOT EXISTS ix_stg_res_id  ON staging.pms_reservation (reservation_id);
CREATE INDEX IF NOT EXISTS ix_stg_res_upd ON staging.pms_reservation (updated_at);

CREATE TABLE IF NOT EXISTS staging.pms_stay (
    source_schema text, stay_id uuid, reservation_id uuid, room_id uuid,
    stay_date date, rate_applied numeric,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());
CREATE INDEX IF NOT EXISTS ix_stg_stay_res ON staging.pms_stay (reservation_id);

CREATE TABLE IF NOT EXISTS staging.pms_payment (
    source_schema text, payment_id uuid, reservation_id uuid,
    amount numeric, method text, paid_at timestamp,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.pms_fnb_transaction (
    source_schema text, txn_id uuid, reservation_id uuid, txn_date date, amount numeric,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

-- OTA: everything lands as TEXT so a malformed date never aborts the extract
CREATE TABLE IF NOT EXISTS staging.ota_traveloka (
    booking_ref text, hotel_code text, checkin text, checkout text,
    room_category text, gross_amount text, commission_pct text, status text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.ota_agoda (
    ref_no text, property text, arrival_date text, departure_date text,
    room_name text, net_rate text, currency text, commission text, booking_status text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.rate_card (
    property_code text, room_type_code text, season text, rate_idr text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.kpi_target (
    property_code text, month text, target_occupancy text, target_revenue_idr text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.holiday (
    date text, holiday_name text, is_cuti_bersama text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.weather (
    city text, date text, temperature_max_c text, precipitation_mm text,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.fx_rate (
    rate_date text, base_currency text, quote_currency text, rate text,
    _batch_id uuid, _extracted_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS staging.room_type_mapping (
    source_name_norm text, room_type_code text,
    _source_file text, _batch_id uuid, _extracted_at timestamptz DEFAULT now());