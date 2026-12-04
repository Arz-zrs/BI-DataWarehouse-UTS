\set ON_ERROR_STOP on
SET client_min_messages TO warning;

-- ---------- safe parsers ----------
CREATE OR REPLACE FUNCTION etl.try_date_dmy(p_text text)
RETURNS date LANGUAGE plpgsql STABLE PARALLEL SAFE AS
$$
DECLARE d date;
BEGIN
    IF btrim(p_text) ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4}$' THEN
        d := to_date(btrim(p_text), 'DD/MM/YYYY');
        -- round-trip guard: catches silent roll-over of invalid dates
        IF to_char(d, 'DD/MM/YYYY') = btrim(p_text) THEN
            RETURN d;
        END IF;
    END IF;
    RETURN NULL;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

-- USD -> IDR at the last published rate on or before p_date (Frankfurter is business-day only)
CREATE OR REPLACE FUNCTION etl.fx_usd_idr(p_date date)
RETURNS numeric LANGUAGE sql STABLE PARALLEL SAFE AS
$$
    SELECT rate FROM etl.fx_rate
     WHERE base_currency = 'USD' AND quote_currency = 'IDR'
       AND rate_date <= p_date
     ORDER BY rate_date DESC LIMIT 1
$$;

-- booking_ref = TVL/AGD + reservation_id without hyphens
CREATE OR REPLACE FUNCTION etl.ref_to_uuid(p_ref text, p_prefix text)
RETURNS uuid LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$
    SELECT CASE
             WHEN btrim(p_ref) ~ ('^' || p_prefix || '[0-9a-fA-F]{32}$')
             THEN (substr(btrim(p_ref), 4, 8)  || '-' ||
                   substr(btrim(p_ref), 12, 4) || '-' ||
                   substr(btrim(p_ref), 16, 4) || '-' ||
                   substr(btrim(p_ref), 20, 4) || '-' ||
                   substr(btrim(p_ref), 24, 12))::uuid
             ELSE NULL
           END
$$;

-- ---------- cleaned transform tables ----------
CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_room (
    property_id    uuid NOT NULL,
    room_type_code text NOT NULL,
    rooms_total    int  NOT NULL,
    rooms_ooo      int  NOT NULL,
    PRIMARY KEY (property_id, room_type_code)
);

CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_stay (
    stay_id        uuid PRIMARY KEY,
    reservation_id uuid NOT NULL,
    property_id    uuid,
    room_type_id   uuid,
    room_id        uuid,
    stay_date      date NOT NULL,
    rate_applied   numeric(12,2)
);
CREATE INDEX IF NOT EXISTS ix_c_stay_res  ON staging.c_stay (reservation_id);
CREATE INDEX IF NOT EXISTS ix_c_stay_date ON staging.c_stay (stay_date);

CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_reservation (
    reservation_id       uuid PRIMARY KEY,
    property_id          uuid,
    source_schema        text,
    guest_id             uuid,
    channel_code         text,
    booking_date         date,
    check_in_date        date,
    check_out_date       date,
    guest_count          smallint,
    status               text,
    total_amount         numeric(14,2),
    room_nights          smallint,
    primary_room_type_id uuid,
    updated_at           timestamp
);
CREATE INDEX IF NOT EXISTS ix_c_res_ci   ON staging.c_reservation (check_in_date);
CREATE INDEX IF NOT EXISTS ix_c_res_prop ON staging.c_reservation (property_id);

CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_fnb (
    reservation_id uuid NOT NULL,
    property_id    uuid,
    txn_date       date NOT NULL,
    amount_idr     numeric(14,2) NOT NULL,
    PRIMARY KEY (reservation_id, txn_date)
);

-- ALL parsed OTA rows, valid or not; reject_reason drives etl_reject
CREATE UNLOGGED TABLE IF NOT EXISTS staging.c_ota (
    vendor            text,
    booking_ref       text,
    reservation_id    uuid,
    check_in_date     date,
    check_out_date    date,
    gross_amount_idr  numeric(14,2),
    commission_idr    numeric(14,2),
    status            text,
    reject_reason     text,
    _source_file      text,
    _extracted_at     timestamptz
);
CREATE INDEX IF NOT EXISTS ix_c_ota_res ON staging.c_ota (reservation_id);

-- Dedup happens AFTER validation, so a corrupt duplicate cannot displace a clean row
CREATE OR REPLACE VIEW staging.v_ota_commission AS
SELECT DISTINCT ON (reservation_id)
       reservation_id, vendor, gross_amount_idr, commission_idr, _source_file
FROM staging.c_ota
WHERE reject_reason IS NULL
ORDER BY reservation_id, _extracted_at DESC;

GRANT ALL ON ALL TABLES IN SCHEMA staging TO etl_writer;