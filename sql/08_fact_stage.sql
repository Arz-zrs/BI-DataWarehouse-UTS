\set ON_ERROR_STOP on
SET client_min_messages TO warning;

CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_res_key (
    reservation_id        uuid PRIMARY KEY,
    property_key          int  NOT NULL,
    room_type_key         int  NOT NULL,
    channel_key           int  NOT NULL,
    guest_key             int  NOT NULL,
    booking_date_key      int  NOT NULL,
    check_in_date_key     int  NOT NULL,
    check_out_date_key    int  NOT NULL,
    status                text NOT NULL,
    room_nights           smallint,
    guest_count           smallint,
    lead_time_days        smallint,
    total_amount_idr      numeric(14,2),
    commission_amount_idr numeric(14,2),
    is_cancelled          boolean,
    is_no_show            boolean,
    updated_at            timestamp,
    missing_dims            text[]
);
CREATE INDEX IF NOT EXISTS ix_c_res_key_ci ON staging.c_res_key (check_in_date_key);
CREATE INDEX IF NOT EXISTS ix_c_res_key_pr ON staging.c_res_key (property_key);

GRANT ALL ON ALL TABLES IN SCHEMA staging TO etl_writer;