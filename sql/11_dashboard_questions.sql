-- ============================================================
-- Nusantara Stay - Ringkasan Kinerja : 13 native questions
-- All read mart.* only (bi_reader). KPI window = last complete month.
-- Ratios are recomputed from summed components, never AVG() of a ratio.
-- ============================================================

-- Q1 : Occupancy indicator (scalar, %)
SELECT ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE date_trunc('month', full_date)::date
    = date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date;

-- Q2 : ADR indicator (scalar, IDR)
SELECT ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0)) AS adr_idr
FROM mart.v_occupancy_daily
WHERE date_trunc('month', full_date)::date
    = date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date;

-- Q3 : RevPAR indicator (scalar, IDR)
SELECT ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE date_trunc('month', full_date)::date
    = date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date;

-- Q4 : Total revenue indicator (scalar, IDR)
SELECT ROUND(SUM(total_revenue_idr)) AS total_revenue_idr
FROM mart.mv_revenue_monthly
WHERE month_start = date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date;

-- Q5 : Occupancy trend, daily last 90 days (line)
SELECT full_date,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= CURRENT_DATE - 90 AND full_date < CURRENT_DATE
GROUP BY full_date
ORDER BY full_date;

-- Q6 : ADR and RevPAR trend, monthly 24 months (line, 2 series)
SELECT month_start,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_kpi_vs_target
WHERE month_start >= date_trunc('month', CURRENT_DATE - INTERVAL '24 months')::date
  AND month_start <  date_trunc('month', CURRENT_DATE)::date
GROUP BY month_start
ORDER BY month_start;

-- Q7 : Reservations and realised revenue per channel, 12 months (bar)
SELECT channel_name, channel_group,
       SUM(reservations)               AS reservations,
       SUM(sold_nights)                AS sold_nights,
       ROUND(SUM(realised_revenue_idr)) AS realised_revenue_idr
FROM mart.v_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY reservations DESC;

-- Q8 : OTA commission per channel, 12 months (table)
-- with_report shows report coverage: OTA reports arrive later, so most
-- historical OTA reservations have no commission yet (informational, not a defect).
SELECT channel_name,
       SUM(reservations)            AS reservations,
       SUM(with_commission_report)  AS with_report,
       ROUND(SUM(commission_idr))   AS commission_idr,
       ROUND(SUM(net_revenue_idr))  AS net_revenue_idr,
       ROUND(SUM(commission_idr) / NULLIF(SUM(with_commission_report), 0))
           AS avg_commission_per_reported
FROM mart.v_channel_perf
WHERE channel_group = 'OTA'
  AND booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name
ORDER BY commission_idr DESC;

-- Q9 : Cancellation and no-show rate per channel, 12 months (bar)
SELECT channel_name, channel_group,
       SUM(reservations) AS reservations,
       SUM(cancelled)    AS cancelled,
       SUM(no_shows)     AS no_shows,
       ROUND(SUM(cancelled)::numeric / NULLIF(SUM(reservations), 0) * 100, 2) AS cancellation_pct,
       ROUND(SUM(no_shows)::numeric  / NULLIF(SUM(reservations), 0) * 100, 2) AS no_show_pct
FROM mart.v_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY cancellation_pct DESC;

-- Q10 : Actual vs target per property per month (bar + table)
SELECT month_start, property_name,
       ROUND(occupancy_actual * 100, 2)   AS occupancy_actual_pct,
       ROUND(target_occupancy * 100, 2)   AS occupancy_target_pct,
       ROUND(occupancy_variance * 100, 2) AS occupancy_variance_pct,
       ROUND(room_revenue_idr)            AS revenue_actual_idr,
       ROUND(target_revenue_idr)          AS revenue_target_idr,
       ROUND(revenue_attainment * 100, 2) AS revenue_attainment_pct
FROM mart.v_kpi_vs_target
WHERE target_occupancy IS NOT NULL
ORDER BY month_start, property_name;

-- Q11 : Room vs F&B revenue and OTA commission, 24 months (stacked bar)
SELECT month_start,
       ROUND(SUM(room_revenue_idr))   AS room_revenue_idr,
       ROUND(SUM(fnb_revenue_idr))    AS fnb_revenue_idr,
       ROUND(SUM(ota_commission_idr)) AS ota_commission_idr,
       ROUND(SUM(net_revenue_idr))    AS net_revenue_idr
FROM mart.mv_revenue_monthly
WHERE month_start >= date_trunc('month', CURRENT_DATE - INTERVAL '24 months')::date
GROUP BY month_start
ORDER BY month_start;

-- Q12 : Holiday effect on occupancy, ADR, RevPAR (bar)
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q13 : Weather effect on occupancy and RevPAR (bar)
SELECT COALESCE(weather_category, 'Unknown') AS weather,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
GROUP BY 1
ORDER BY 1;