-- ============================================================
-- Nusantara Stay - Ringkasan Kinerja : dashboard queries
-- All read mart.* only (bi_reader). KPI window = last complete month.
-- Ratios are recomputed from summed components, never AVG() of a ratio.
-- Completed months only for trend cards (month_start < CURRENT month).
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

-- Q5 : Occupancy trend, daily last 90 days, realized only (line)
SELECT full_date,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= CURRENT_DATE - 90 AND full_date < CURRENT_DATE
GROUP BY full_date
ORDER BY full_date;

-- Q6 : ADR and RevPAR trend, monthly 24 months, completed months only (line, 2 series)
SELECT month_start,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_kpi_vs_target
WHERE month_start >= date_trunc('month', CURRENT_DATE - INTERVAL '24 months')::date
  AND month_start <  date_trunc('month', CURRENT_DATE)::date
GROUP BY month_start
ORDER BY month_start;

-- Q7a : Reservations per channel, 12 months (bar)
SELECT channel_name, channel_group,
       SUM(reservations) AS reservations
FROM mart.mv_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY reservations DESC;

-- Q7b : Realised revenue per channel, 12 months (bar)
SELECT channel_name, channel_group,
       ROUND(SUM(realised_revenue_idr)) AS realised_revenue_idr
FROM mart.mv_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY realised_revenue_idr DESC;

-- Q8 : OTA commission per channel, 12 months (table)
-- with_report counts commission_amount_idr > 0 (not IS NOT NULL) because
-- rows loaded before the preserve-on-upsert rule carry legacy zeros.
SELECT channel_name,
       SUM(reservations)            AS reservations,
       SUM(with_commission_report)  AS with_report,
       ROUND(SUM(commission_idr))   AS commission_idr,
       ROUND(SUM(net_revenue_idr))  AS net_revenue_idr,
       ROUND(SUM(commission_idr) / NULLIF(SUM(with_commission_report), 0))
           AS avg_commission_per_reported
FROM mart.mv_channel_perf
WHERE channel_group = 'OTA'
  AND booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name
ORDER BY commission_idr DESC;

-- Q9a : Cancellation rate per channel, 12 months (bar)
SELECT channel_name, channel_group,
       ROUND(SUM(cancelled)::numeric / NULLIF(SUM(reservations), 0) * 100, 2) AS cancellation_pct
FROM mart.mv_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY cancellation_pct DESC;

-- Q9b : No-show rate per channel, 12 months (bar)
SELECT channel_name, channel_group,
       ROUND(SUM(no_shows)::numeric / NULLIF(SUM(reservations), 0) * 100, 2) AS no_show_pct
FROM mart.mv_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY no_show_pct DESC;

-- Q10a : Actual vs target occupancy, GROUP level, monthly, completed months (line, 2 series)
-- Target is weighted by rooms_available, not AVG()-ed, so a 150-room property
-- doesn't carry the same weight as a 100-room one.
SELECT month_start,
       ROUND(SUM(rooms_sold)::numeric
             / NULLIF(SUM(rooms_available), 0) * 100, 2) AS actual_pct,
       ROUND(SUM(target_occupancy * rooms_available)
             / NULLIF(SUM(rooms_available), 0) * 100, 2) AS target_pct
FROM mart.v_kpi_vs_target
WHERE target_occupancy IS NOT NULL
  AND month_start < date_trunc('month', CURRENT_DATE)::date
GROUP BY month_start
ORDER BY month_start;

-- Q10b : Actual vs target occupancy, PER PROPERTY, monthly (table)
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

-- Q11 : Room vs F&B revenue, 24 months, completed months only (stacked bar)
SELECT month_start,
       ROUND(SUM(room_revenue_idr)) AS room_revenue_idr,
       ROUND(SUM(fnb_revenue_idr))  AS fnb_revenue_idr
FROM mart.mv_revenue_monthly
WHERE month_start >= date_trunc('month', CURRENT_DATE - INTERVAL '24 months')::date
  AND month_start <  date_trunc('month', CURRENT_DATE)::date
GROUP BY month_start
ORDER BY month_start;

-- Q12a : Holiday effect on occupancy, % only (bar)
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q12b : Holiday effect on ADR & RevPAR, IDR only (bar, 2 series)
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q12c : Holiday effect — full detail (table)
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q13a : Weather effect on occupancy, % only (bar)
SELECT weather_category AS weather,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;

-- Q13b : Weather effect on RevPAR, IDR only (bar)
SELECT weather_category AS weather,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;

-- Q13c : Weather effect — full detail (table)
SELECT weather_category AS weather,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= DATE '2026-01-01' AND full_date < CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;