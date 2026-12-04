\set ON_ERROR_STOP on
SET client_min_messages TO warning;

-- ============ Front Office / Housekeeping / Revenue Management ============
-- grain: one row per date per property
CREATE OR REPLACE VIEW mart.v_occupancy_daily AS
WITH occ AS (
    SELECT o.date_key, o.property_key,
           sum(o.rooms_available)     AS rooms_available,
           sum(o.rooms_sold)          AS rooms_sold,
           sum(o.rooms_out_of_order)  AS rooms_out_of_order,
           sum(o.room_revenue_idr)    AS room_revenue_idr
    FROM dw.fact_daily_room_occupancy o
    WHERE o.property_key > 0
    GROUP BY 1, 2
),
arr AS (
    SELECT check_in_date_key AS date_key, property_key, count(*) AS arrivals
    FROM dw.fact_reservation
    WHERE NOT is_cancelled AND NOT is_no_show AND property_key > 0
    GROUP BY 1, 2
),
dep AS (
    SELECT check_out_date_key AS date_key, property_key, count(*) AS departures
    FROM dw.fact_reservation
    WHERE NOT is_cancelled AND NOT is_no_show AND property_key > 0
    GROUP BY 1, 2
)
SELECT d.full_date, d.date_key, d.year, d.month, d.month_name, d.quarter,
       d.day_name, d.is_weekend, d.is_holiday, d.holiday_name,
       d.is_cuti_bersama, d.season,
       p.property_key, p.property_code, p.name AS property_name, p.city, p.star_rating,
       o.rooms_available, o.rooms_sold, o.rooms_out_of_order, o.room_revenue_idr,
       COALESCE(a.arrivals, 0)   AS arrivals,
       COALESCE(dp.departures, 0) AS departures,
       CASE w.weather_category
            WHEN 'Hujan'       THEN 'Rain'
            WHEN 'Tidak hujan' THEN 'Clear'
            ELSE w.weather_category
       END::varchar(20) AS weather_category,
       w.temperature_max_c, w.precipitation_mm,
       CASE WHEN o.rooms_available > 0
            THEN o.rooms_sold::numeric / o.rooms_available END AS occupancy,
       CASE WHEN o.rooms_sold > 0
            THEN o.room_revenue_idr / o.rooms_sold END AS adr,
       CASE WHEN o.rooms_available > 0
            THEN o.room_revenue_idr / o.rooms_available END AS revpar
FROM occ o
JOIN dw.dim_date     d ON d.date_key     = o.date_key
JOIN dw.dim_property p ON p.property_key = o.property_key
LEFT JOIN arr a  ON a.date_key  = o.date_key AND a.property_key  = o.property_key
LEFT JOIN dep dp ON dp.date_key = o.date_key AND dp.property_key = o.property_key
LEFT JOIN dw.dim_weather w ON w.date_key = o.date_key AND w.city = p.city;

-- ============ Revenue Management: ADR vs rate card ============
-- grain: date × property × room type
CREATE OR REPLACE VIEW mart.v_occupancy_room_type AS
SELECT d.full_date, d.date_key, d.year, d.month, d.season, d.is_holiday,
       p.property_code, p.name AS property_name, p.city,
       rt.room_type_code, rt.name AS room_type_name,
       o.rooms_available, o.rooms_sold, o.rooms_out_of_order, o.room_revenue_idr,
       rc.rate_idr AS rate_card_idr,
       CASE WHEN o.rooms_available > 0
            THEN o.rooms_sold::numeric / o.rooms_available END AS occupancy,
       CASE WHEN o.rooms_sold > 0
            THEN o.room_revenue_idr / o.rooms_sold END AS adr,
       CASE WHEN o.rooms_available > 0
            THEN o.room_revenue_idr / o.rooms_available END AS revpar
FROM dw.fact_daily_room_occupancy o
JOIN dw.dim_date      d  ON d.date_key      = o.date_key
JOIN dw.dim_property  p  ON p.property_key  = o.property_key
JOIN dw.dim_room_type rt ON rt.room_type_key = o.room_type_key
LEFT JOIN dw.ref_rate_card rc
       ON rc.property_key  = o.property_key
      AND rc.room_type_key = o.room_type_key
      AND rc.season        = d.season
WHERE o.property_key > 0 AND o.room_type_key > 0;

-- ============ Revenue Management / Direksi: drill-across vs target ============
-- grain: month × property. target_occupancy is a ratio -> never SUM it.
CREATE OR REPLACE VIEW mart.v_kpi_vs_target AS
WITH m AS (
    SELECT o.property_key,
           date_trunc('month', d.full_date)::date AS month_start,
           sum(o.rooms_available)  AS rooms_available,
           sum(o.rooms_sold)       AS rooms_sold,
           sum(o.room_revenue_idr) AS room_revenue_idr
    FROM dw.fact_daily_room_occupancy o
    JOIN dw.dim_date d ON d.date_key = o.date_key
    WHERE o.property_key > 0
    GROUP BY 1, 2
)
SELECT m.month_start,
       EXTRACT(YEAR FROM m.month_start)::int    AS year,
       EXTRACT(MONTH FROM m.month_start)::int   AS month,
       p.property_code, p.name AS property_name, p.city,
       m.rooms_available, m.rooms_sold, m.room_revenue_idr,
       CASE WHEN m.rooms_available > 0
            THEN m.rooms_sold::numeric / m.rooms_available END AS occupancy_actual,
       t.target_occupancy,
       CASE WHEN m.rooms_available > 0
            THEN m.rooms_sold::numeric / m.rooms_available END - t.target_occupancy
            AS occupancy_variance,
       CASE WHEN m.rooms_sold > 0
            THEN m.room_revenue_idr / m.rooms_sold END AS adr_actual,
       CASE WHEN m.rooms_available > 0
            THEN m.room_revenue_idr / m.rooms_available END AS revpar_actual,
       t.target_revenue_idr,
       m.room_revenue_idr - t.target_revenue_idr AS revenue_variance,
       CASE WHEN t.target_revenue_idr > 0
            THEN m.room_revenue_idr / t.target_revenue_idr END AS revenue_attainment
FROM m
JOIN dw.dim_property p ON p.property_key = m.property_key
LEFT JOIN dw.fact_kpi_target t
       ON t.property_key   = m.property_key
      AND t.month_date_key = to_char(m.month_start, 'YYYYMMDD')::int;

-- ============ Sales & Marketing ============
-- grain: booking month × property × channel
CREATE OR REPLACE VIEW mart.v_channel_perf AS
SELECT date_trunc('month', d.full_date)::date AS booking_month,
       p.property_code, p.name AS property_name,
       c.channel_code, c.channel_name, c.channel_group,
       count(*) AS reservations,
       count(*) FILTER (WHERE f.is_cancelled) AS cancelled,
       count(*) FILTER (WHERE f.is_no_show)   AS no_shows,
       count(*) FILTER (WHERE NOT f.is_cancelled AND NOT f.is_no_show) AS realised_reservations,
       sum(f.room_nights) AS booked_nights,
       sum(f.room_nights) FILTER (WHERE NOT f.is_cancelled AND NOT f.is_no_show) AS sold_nights,
       sum(f.total_amount_idr) AS booked_value_idr,
       sum(f.total_amount_idr) FILTER (WHERE NOT f.is_cancelled AND NOT f.is_no_show)
           AS realised_revenue_idr,
       sum(f.commission_amount_idr) AS commission_idr,
       sum(f.total_amount_idr) FILTER (WHERE NOT f.is_cancelled AND NOT f.is_no_show)
         - sum(f.commission_amount_idr) AS net_revenue_idr,
       count(*) FILTER (WHERE f.commission_amount_idr IS NOT NULL) AS with_commission_report,
       avg(f.lead_time_days) AS avg_lead_time_days,
       count(*) FILTER (WHERE f.is_cancelled)::numeric / count(*) AS cancellation_rate,
       count(*) FILTER (WHERE f.is_no_show)::numeric / count(*)   AS no_show_rate
FROM dw.fact_reservation f
JOIN dw.dim_date     d ON d.date_key     = f.booking_date_key
JOIN dw.dim_property p ON p.property_key = f.property_key
JOIN dw.dim_channel  c ON c.channel_key  = f.channel_key
WHERE f.property_key > 0 AND f.channel_key > 0 AND f.booking_date_key > 0
GROUP BY 1, 2, 3, 4, 5, 6;

-- ============ Finance / Direksi ============
-- grain: revenue month × property.
-- Commission is allocated across the months of a reservation's room revenue,
-- weighted by room revenue, so it reconciles exactly with v_channel_perf.
-- Reservations without room revenue (cancelled / no_show) fall back to booking month.
CREATE OR REPLACE VIEW mart.v_revenue_monthly AS
WITH rev AS (
    SELECT r.property_key,
           date_trunc('month', d.full_date)::date AS month_start,
           r.revenue_category, r.reservation_id,
           sum(r.amount_idr) AS amount_idr
    FROM dw.fact_revenue r
    JOIN dw.dim_date d ON d.date_key = r.date_key
    WHERE r.property_key > 0
    GROUP BY 1, 2, 3, 4
),
room AS (
    SELECT reservation_id, property_key, month_start, amount_idr,
           sum(amount_idr) OVER (PARTITION BY reservation_id) AS res_total
    FROM rev WHERE revenue_category = 'room'
),
alloc AS (
    SELECT reservation_id, property_key, month_start,
           amount_idr / NULLIF(res_total, 0) AS w
    FROM room
    UNION ALL
    SELECT f.reservation_id, f.property_key,
           date_trunc('month', d.full_date)::date, 1::numeric
    FROM dw.fact_reservation f
    JOIN dw.dim_date d ON d.date_key = f.booking_date_key
    WHERE f.commission_amount_idr IS NOT NULL
      AND f.booking_date_key > 0 AND f.property_key > 0
      AND NOT EXISTS (SELECT 1 FROM room rr WHERE rr.reservation_id = f.reservation_id)
),
comm AS (
    SELECT a.property_key, a.month_start,
           sum(f.commission_amount_idr * a.w) AS commission_idr
    FROM alloc a
    JOIN dw.fact_reservation f ON f.reservation_id = a.reservation_id
    WHERE f.commission_amount_idr IS NOT NULL
    GROUP BY 1, 2
),
cats AS (
    SELECT property_key, month_start,
           sum(amount_idr) FILTER (WHERE revenue_category = 'room')  AS room_revenue_idr,
           sum(amount_idr) FILTER (WHERE revenue_category = 'fnb')   AS fnb_revenue_idr,
           sum(amount_idr) FILTER (WHERE revenue_category = 'other') AS other_revenue_idr,
           sum(amount_idr) AS total_revenue_idr
    FROM rev GROUP BY 1, 2
)
SELECT c.month_start,
       EXTRACT(YEAR FROM c.month_start)::int  AS year,
       EXTRACT(MONTH FROM c.month_start)::int AS month,
       p.property_code, p.name AS property_name, p.city,
       COALESCE(c.room_revenue_idr, 0)  AS room_revenue_idr,
       COALESCE(c.fnb_revenue_idr, 0)   AS fnb_revenue_idr,
       COALESCE(c.other_revenue_idr, 0) AS other_revenue_idr,
       c.total_revenue_idr,
       COALESCE(k.commission_idr, 0)    AS ota_commission_idr,
       c.total_revenue_idr - COALESCE(k.commission_idr, 0) AS net_revenue_idr
FROM cats c
JOIN dw.dim_property p ON p.property_key = c.property_key
LEFT JOIN comm k ON k.property_key = c.property_key AND k.month_start = c.month_start;

GRANT SELECT ON ALL TABLES IN SCHEMA mart TO bi_reader;
ALTER VIEW mart.v_occupancy_daily     OWNER TO etl_writer;
ALTER VIEW mart.v_occupancy_room_type OWNER TO etl_writer;
ALTER VIEW mart.v_kpi_vs_target       OWNER TO etl_writer;
ALTER VIEW mart.v_channel_perf        OWNER TO etl_writer;
ALTER VIEW mart.v_revenue_monthly     OWNER TO etl_writer;