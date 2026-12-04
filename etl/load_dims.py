from .db import connect

ROOM_TYPES = [("STD", "Standard", 2), ("DLX", "Deluxe", 3), ("SUITE", "Suite", 4)]
CHANNELS = [("WEB", "Website Resmi", "Direct"),
            ("WALKIN", "Walk-in", "Direct"),
            ("PHONE", "Telepon", "Direct"),
            ("OTA_TVL", "Traveloka", "OTA"),
            ("OTA_AGD", "Agoda", "OTA")]


class DimensionLoader:
    """staging -> dw dimensions and reference tables. One transaction per table."""

    def __init__(self, dw_cfg, logger):
        self.cfg = dw_cfg
        self.logger = logger
        self.job = "load_dims"
        self.rejected = 0

    def _run(self, sql, params=None):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(sql, params or ())
            return cur.rowcount

    def _reject(self, sql, reason):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
        for key, raw in rows:
            self.logger.reject(self.job, "staging", key, reason, raw)
        self.rejected += len(rows)
        return len(rows)

    def _staging_count(self, table):
        with connect(self.cfg) as conn, conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table}")
            return cur.fetchone()[0]

    # ---------- 1. FX ----------
    def load_fx_rate(self):
        self._reject("""
            SELECT rate_date, jsonb_build_object('rate_date', rate_date,
                       'base', base_currency, 'quote', quote_currency, 'rate', rate)
            FROM staging.fx_rate
            WHERE etl.try_date(rate_date) IS NULL
               OR etl.try_numeric(rate) IS NULL
               OR etl.try_numeric(rate) <= 0
        """, "invalid FX rate")

        return self._run("""
            INSERT INTO etl.fx_rate (rate_date, base_currency, quote_currency, rate)
            SELECT DISTINCT ON (etl.try_date(rate_date),
                                upper(btrim(base_currency)), upper(btrim(quote_currency)))
                   etl.try_date(rate_date),
                   upper(btrim(base_currency)), upper(btrim(quote_currency)),
                   etl.try_numeric(rate)
            FROM staging.fx_rate
            WHERE etl.try_date(rate_date) IS NOT NULL
              AND etl.try_numeric(rate) > 0
            ORDER BY etl.try_date(rate_date),
                     upper(btrim(base_currency)), upper(btrim(quote_currency)),
                     _extracted_at DESC
            ON CONFLICT (rate_date, base_currency, quote_currency)
            DO UPDATE SET rate = EXCLUDED.rate, fetched_at = now()
        """)

    # ---------- 2a. room type NAME -> standard code (from CSV) ----------
    def load_map_room_type_name(self):
        self._reject("""
            SELECT m.source_name_norm,
                   jsonb_build_object('source_name_norm', m.source_name_norm,
                                      'room_type_code', m.room_type_code,
                                      'source_file', m._source_file)
            FROM staging.room_type_mapping m
            LEFT JOIN dw.dim_room_type rt
                   ON rt.room_type_code = upper(btrim(m.room_type_code))
            WHERE nullif(btrim(m.source_name_norm), '') IS NULL
               OR rt.room_type_key IS NULL
        """, "room type mapping has empty name or unknown standard code")

        return self._run("""
            INSERT INTO etl.map_room_type_name (source_name_norm, room_type_code)
            SELECT DISTINCT ON (lower(btrim(m.source_name_norm)))
                   lower(btrim(m.source_name_norm)), upper(btrim(m.room_type_code))
            FROM staging.room_type_mapping m
            JOIN dw.dim_room_type rt
              ON rt.room_type_code = upper(btrim(m.room_type_code))
            WHERE nullif(btrim(m.source_name_norm), '') IS NOT NULL
            ORDER BY lower(btrim(m.source_name_norm)), m._extracted_at DESC
            ON CONFLICT (source_name_norm)
            DO UPDATE SET room_type_code = EXCLUDED.room_type_code
        """)

    # ---------- 2. room type UUID -> standard code ----------
    def load_map_room_type(self):
        self._reject("""
            SELECT rt.source_schema || ':' || rt.room_type_id,
                   jsonb_build_object('source_schema', rt.source_schema,
                                      'room_type_id', rt.room_type_id, 'name', rt.name)
            FROM staging.pms_room_type rt
            LEFT JOIN etl.map_room_type_name m
                   ON m.source_name_norm = lower(btrim(rt.name))
            WHERE m.room_type_code IS NULL
        """, "room type name has no standard code mapping")

        return self._run("""
            INSERT INTO etl.map_room_type (property_id, source_room_type_id, room_type_code)
            SELECT p.property_id, rt.room_type_id, m.room_type_code
            FROM staging.pms_room_type rt
            JOIN staging.pms_property p ON p.source_schema = rt.source_schema
            JOIN etl.map_room_type_name m ON m.source_name_norm = lower(btrim(rt.name))
            ON CONFLICT (property_id, source_room_type_id)
            DO UPDATE SET room_type_code = EXCLUDED.room_type_code
        """)

    # ---------- 3. property ----------
    def load_property(self):
        # property_code is derived from the schema name: pms_p1 -> P1
        return self._run("""
            INSERT INTO dw.dim_property
                   (property_id, property_code, name, city, star_rating, total_rooms)
            SELECT property_id,
                   upper(regexp_replace(source_schema, '^pms_p', 'p')),
                   coalesce(nullif(btrim(name), ''), 'Unknown'),
                   coalesce(nullif(btrim(city), ''), 'Unknown'),
                   star_rating, total_rooms
            FROM staging.pms_property
            WHERE property_id IS NOT NULL
            ON CONFLICT (property_id) DO UPDATE
              SET property_code = EXCLUDED.property_code,
                  name          = EXCLUDED.name,
                  city          = EXCLUDED.city,
                  star_rating   = EXCLUDED.star_rating,
                  total_rooms   = EXCLUDED.total_rooms
        """)

    # ---------- 4. conformed room type ----------
    def load_room_type(self):
        return self._run("""
            INSERT INTO dw.dim_room_type (room_type_code, name, capacity)
            SELECT v.code, v.name, coalesce(s.capacity, v.capacity)
            FROM (VALUES ('STD','Standard',2), ('DLX','Deluxe',3), ('SUITE','Suite',4))
                 AS v(code, name, capacity)
            LEFT JOIN (
                SELECT m.room_type_code, max(rt.capacity)::smallint AS capacity
                FROM staging.pms_room_type rt
                JOIN etl.map_room_type_name m
                  ON m.source_name_norm = lower(btrim(rt.name))
                GROUP BY 1
            ) s ON s.room_type_code = v.code
            ON CONFLICT (room_type_code) DO UPDATE
              SET name = EXCLUDED.name, capacity = EXCLUDED.capacity
        """)

    # ---------- 5. channel (controlled list) ----------
    def load_channel(self):
        return self._run("""
            INSERT INTO dw.dim_channel (channel_code, channel_name, channel_group)
            VALUES ('WEB','Website Resmi','Direct'),
                   ('WALKIN','Walk-in','Direct'),
                   ('PHONE','Telepon','Direct'),
                   ('OTA_TVL','Traveloka','OTA'),
                   ('OTA_AGD','Agoda','OTA')
            ON CONFLICT (channel_code) DO UPDATE
              SET channel_name = EXCLUDED.channel_name,
                  channel_group = EXCLUDED.channel_group
        """)

    # ---------- 6. guest (anonymous only) ----------
    def load_guest(self):
        return self._run("""
            INSERT INTO dw.dim_guest (guest_id, guest_hash, country)
            SELECT DISTINCT ON (guest_id)
                   guest_id, guest_hash,
                   coalesce(nullif(btrim(country), ''), 'Unknown')
            FROM staging.pms_guest
            WHERE guest_id IS NOT NULL AND guest_hash IS NOT NULL
            ORDER BY guest_id, _extracted_at DESC
            ON CONFLICT (guest_id) DO UPDATE
              SET guest_hash = EXCLUDED.guest_hash, country = EXCLUDED.country
        """)

    # ---------- 7. weather ----------
    def load_weather(self):
        self._reject("""
            SELECT w.city || ':' || w.date,
                   jsonb_build_object('city', w.city, 'date', w.date,
                                      'temp', w.temperature_max_c, 'precip', w.precipitation_mm)
            FROM staging.weather w
            LEFT JOIN dw.dim_date d ON d.full_date = etl.try_date(w.date)
            WHERE d.date_key IS NULL
        """, "weather date outside dim_date range or unparseable")

        return self._run("""
            INSERT INTO dw.dim_weather
                   (date_key, city, temperature_max_c, precipitation_mm, weather_category)
            SELECT DISTINCT ON (d.date_key, btrim(w.city))
                   d.date_key, btrim(w.city),
                   etl.try_numeric(w.temperature_max_c),
                   etl.try_numeric(w.precipitation_mm),
                   CASE WHEN etl.try_numeric(w.precipitation_mm) IS NULL THEN NULL
                        WHEN etl.try_numeric(w.precipitation_mm) >= 1 THEN 'Hujan'
                        ELSE 'Tidak hujan' END
            FROM staging.weather w
            JOIN dw.dim_date d ON d.full_date = etl.try_date(w.date)
            WHERE btrim(w.city) <> ''
            ORDER BY d.date_key, btrim(w.city), w._extracted_at DESC
            ON CONFLICT (date_key, city) DO UPDATE
              SET temperature_max_c = EXCLUDED.temperature_max_c,
                  precipitation_mm  = EXCLUDED.precipitation_mm,
                  weather_category  = EXCLUDED.weather_category
        """)

    # ---------- 8. holidays (full replace) ----------
    def apply_holidays(self):
        if self._staging_count("staging.holiday") == 0:
            print("  holidays: source absent this run; dim_date unchanged")
            return 0
        return self._run("""
            UPDATE dw.dim_date
               SET is_holiday = false, holiday_name = NULL, is_cuti_bersama = false
             WHERE date_key <> -1
               AND (is_holiday IS TRUE OR is_cuti_bersama IS TRUE OR holiday_name IS NOT NULL);

            UPDATE dw.dim_date d
               SET is_holiday      = true,
                   holiday_name    = nullif(btrim(h.holiday_name), ''),
                   is_cuti_bersama = h.cuti
              FROM (
                SELECT DISTINCT ON (etl.try_date(date))
                       etl.try_date(date) AS d,
                       holiday_name,
                       lower(btrim(is_cuti_bersama)) IN ('true','t','1','yes') AS cuti
                FROM staging.holiday
                WHERE etl.try_date(date) IS NOT NULL
                ORDER BY etl.try_date(date), _extracted_at DESC
              ) h
             WHERE d.full_date = h.d
        """)

    # ---------- 9. reference rate card (full replace) ----------
    def load_rate_card(self):
        if self._staging_count("staging.rate_card") == 0:
            print("  rate_card: source absent this run; ref_rate_card unchanged")
            return 0
        self._reject("""
            SELECT r.property_code || '|' || r.room_type_code || '|' || r.season,
                   jsonb_build_object('property_code', r.property_code,
                       'room_type_code', r.room_type_code, 'season', r.season,
                       'rate_idr', r.rate_idr)
            FROM staging.rate_card r
            LEFT JOIN dw.dim_property p
                   ON p.property_code = upper(btrim(r.property_code))
            LEFT JOIN dw.dim_room_type rt
                   ON rt.room_type_code = upper(btrim(r.room_type_code))
            WHERE p.property_key IS NULL OR rt.room_type_key IS NULL
               OR lower(btrim(r.season)) NOT IN ('low','high','peak')
               OR etl.try_numeric(r.rate_idr) IS NULL
               OR etl.try_numeric(r.rate_idr) < 0
        """, "rate card row failed validation or dimension lookup")

        return self._run("""
            TRUNCATE dw.ref_rate_card;

            INSERT INTO dw.ref_rate_card (property_key, room_type_key, season, rate_idr)
            SELECT p.property_key, rt.room_type_key,
                   lower(btrim(r.season)), etl.try_numeric(r.rate_idr)
            FROM staging.rate_card r
            JOIN dw.dim_property p ON p.property_code = upper(btrim(r.property_code))
            JOIN dw.dim_room_type rt ON rt.room_type_code = upper(btrim(r.room_type_code))
            WHERE lower(btrim(r.season)) IN ('low','high','peak')
              AND etl.try_numeric(r.rate_idr) >= 0
        """)

    # ---------- 10. KPI target (full replace) ----------
    def load_kpi_target(self):
        if self._staging_count("staging.kpi_target") == 0:
            print("  kpi_target: source absent this run; fact_kpi_target unchanged")
            return 0
        self._reject("""
            SELECT k.property_code || '|' || k.month,
                   jsonb_build_object('property_code', k.property_code, 'month', k.month,
                       'target_occupancy', k.target_occupancy,
                       'target_revenue', k.target_revenue_idr)
            FROM staging.kpi_target k
            LEFT JOIN dw.dim_property p
                   ON p.property_code = upper(btrim(k.property_code))
            LEFT JOIN dw.dim_date d
                   ON d.full_date = date_trunc('month', etl.try_date(k.month))::date
            WHERE p.property_key IS NULL OR d.date_key IS NULL
               OR etl.try_numeric(k.target_occupancy) IS NULL
               OR etl.try_numeric(k.target_occupancy) NOT BETWEEN 0 AND 1
               OR etl.try_numeric(k.target_revenue_idr) IS NULL
               OR etl.try_numeric(k.target_revenue_idr) < 0
        """, "target row outside allowed range or dimension lookup failed")

        return self._run("""
            TRUNCATE dw.fact_kpi_target;

            INSERT INTO dw.fact_kpi_target
                   (property_key, month_date_key, target_occupancy, target_revenue_idr)
            SELECT p.property_key, d.date_key,
                   etl.try_numeric(k.target_occupancy),
                   etl.try_numeric(k.target_revenue_idr)
            FROM staging.kpi_target k
            JOIN dw.dim_property p ON p.property_code = upper(btrim(k.property_code))
            JOIN dw.dim_date d
              ON d.full_date = date_trunc('month', etl.try_date(k.month))::date
            WHERE etl.try_numeric(k.target_occupancy) BETWEEN 0 AND 1
              AND etl.try_numeric(k.target_revenue_idr) >= 0
        """)

    def load_all(self):
        steps = [
            ("fx_rate",            self.load_fx_rate),
            ("map_room_type_name", self.load_map_room_type_name),
            ("map_room_type",      self.load_map_room_type),
            ("dim_property",       self.load_property),
            ("dim_room_type",      self.load_room_type),
            ("dim_channel",        self.load_channel),
            ("dim_guest",          self.load_guest),
            ("dim_weather",        self.load_weather),
            ("dim_date_holiday",   self.apply_holidays),
            ("ref_rate_card",      self.load_rate_card),
            ("fact_kpi_target",    self.load_kpi_target),
        ]
        result = {}
        for name, fn in steps:
            result[name] = fn()
            print(f"  {name:20s} {result[name]:>9,}", flush=True)
        return result