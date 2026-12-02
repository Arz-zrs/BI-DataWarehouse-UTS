\set ON_ERROR_STOP on

-- Date spine 2013-2029
INSERT INTO dw.dim_date (date_key, full_date, day_name, week_of_year, month,
                         month_name, quarter, year, is_weekend, is_holiday,
                         holiday_name, is_cuti_bersama, season)
SELECT
    to_char(d,'YYYYMMDD')::int,
    d,
    to_char(d,'Dy'),
    EXTRACT(WEEK    FROM d)::smallint,
    EXTRACT(MONTH   FROM d)::smallint,
    to_char(d,'Mon'),
    EXTRACT(QUARTER FROM d)::smallint,
    EXTRACT(YEAR    FROM d)::smallint,
    EXTRACT(ISODOW  FROM d) IN (6,7),
    false, NULL, false,
    CASE WHEN EXTRACT(MONTH FROM d) IN (6,7,8,12) THEN 'peak'
         WHEN EXTRACT(MONTH FROM d) IN (4,9)      THEN 'high'
         ELSE 'low' END
FROM generate_series('2013-01-01'::date,'2029-12-31'::date,'1 day') AS d
ON CONFLICT (date_key) DO NOTHING;

-- Unknown members (key -1)
INSERT INTO dw.dim_date (date_key, full_date, day_name, is_weekend, is_holiday, is_cuti_bersama, season)
VALUES (-1,'0001-01-01','Unknown',false,false,false,'low')
ON CONFLICT (date_key) DO NOTHING;

INSERT INTO dw.dim_property (property_key, property_id, property_code, name, city)
VALUES (-1,'00000000-0000-0000-0000-000000000000','UNKNOWN','Unknown','Unknown')
ON CONFLICT (property_key) DO NOTHING;

INSERT INTO dw.dim_room_type (room_type_key, room_type_code, name, capacity) VALUES
    (-1,'UNKNOWN','Unknown',NULL),
    ( 1,'STD','Standard',2),
    ( 2,'DLX','Deluxe',3),
    ( 3,'SUITE','Suite',4)
ON CONFLICT (room_type_key) DO NOTHING;
SELECT setval('dw.dim_room_type_room_type_key_seq',
              (SELECT MAX(room_type_key) FROM dw.dim_room_type WHERE room_type_key > 0));

INSERT INTO dw.dim_channel (channel_key, channel_code, channel_name, channel_group) VALUES
    (-1,'UNKNOWN','Unknown','Unknown'),
    ( 1,'WEB','Website Resmi','Direct'),
    ( 2,'WALKIN','Walk-in','Direct'),
    ( 3,'PHONE','Telepon','Direct'),
    ( 4,'OTA_TVL','Traveloka','OTA'),
    ( 5,'OTA_AGD','Agoda','OTA')
ON CONFLICT (channel_key) DO NOTHING;
SELECT setval('dw.dim_channel_channel_key_seq',
              (SELECT MAX(channel_key) FROM dw.dim_channel WHERE channel_key > 0));

INSERT INTO dw.dim_guest (guest_key, guest_id, guest_hash, country)
VALUES (-1,'00000000-0000-0000-0000-000000000000', repeat('0',64),'Unknown')
ON CONFLICT (guest_key) DO NOTHING;

-- Room-type name normalisation (trimmed + lowercased by the transformer)
INSERT INTO etl.map_room_type_name (source_name_norm, room_type_code) VALUES
    ('standard','STD'), ('std','STD'), ('standard room','STD'),
    ('deluxe','DLX'),   ('dlx','DLX'), ('deluxe room','DLX'),
    ('suite','SUITE'),  ('executive suite','SUITE')
ON CONFLICT (source_name_norm) DO NOTHING;