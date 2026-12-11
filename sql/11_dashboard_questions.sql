-- ============================================================
-- Nusantara Stay - Ringkasan Kinerja : dashboard queries
-- 13 question groups rendered as 20 cards. All read mart.* only (bi_reader).
--
-- Card inventory (must match README and the design document):
--   Q1-Q6  6 cards | Q7 2 | Q8 1 | Q9 2 | Q10 2 | Q11 1 | Q12 3 | Q13 3  = 20
--
-- Invariants enforced by every query below:
--   1. Ratios are recomputed from summed components, never AVG() of a ratio.
--   2. Group targets are weighted by rooms_available (Q10a).
--   3. One unit per axis: counts, percentages and IDR never share a chart.
--   4. Trend cards cover completed months only (month_start < current month).
--   5. Date predicates are sargable ranges, never function-wrapped equality.
-- ============================================================

-- Q1 : Occupancy indicator (scalar, %)
-- Range predicate instead of date_trunc(full_date) = ... so dim_date's unique
-- index on full_date is usable.
SELECT ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date
  AND full_date <  date_trunc('month', CURRENT_DATE)::date;

-- Q2 : ADR indicator (scalar, IDR)
SELECT ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0)) AS adr_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date
  AND full_date <  date_trunc('month', CURRENT_DATE)::date;

-- Q3 : RevPAR indicator (scalar, IDR)
SELECT ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date
  AND full_date <  date_trunc('month', CURRENT_DATE)::date;

-- Q4 : Total revenue indicator (scalar, IDR)
-- Reads the matview: a month predicate cannot be pushed below the view's
-- aggregation, so the plain view scans all 204 partitions (9.4 s vs < 5 ms).
SELECT ROUND(SUM(total_revenue_idr)) AS total_revenue_idr
FROM mart.mv_revenue_monthly
WHERE month_start = date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date;

-- Q5 : Occupancy trend, daily last 90 days, realized only (line)
-- full_date < CURRENT_DATE excludes today, so no forward on-the-books dates.
-- In Metabase set "Replace missing values with" = Nothing, not Zero, or the
-- excluded current day renders as a phantom collapse at the axis edge.
SELECT full_date,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= CURRENT_DATE - 90 AND full_date < CURRENT_DATE
GROUP BY full_date
ORDER BY full_date;

-- Q6 : ADR and RevPAR trend, monthly 24 months, completed months only (line, 2 series)
-- No target filter here: only revenue and room counts are needed, so months
-- without a KPI target still belong in the trend.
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
-- Separate card from Q7a: counts and IDR must not share one axis.
-- Set the Y-axis label to "Realised Revenue (IDR)", not "Reservations".
SELECT channel_name, channel_group,
       ROUND(SUM(realised_revenue_idr)) AS realised_revenue_idr
FROM mart.mv_channel_perf
WHERE booking_month >= date_trunc('month', CURRENT_DATE - INTERVAL '12 months')::date
GROUP BY channel_name, channel_group
ORDER BY realised_revenue_idr DESC;

-- Q8 : OTA commission per channel, 12 months (table)
-- with_report counts commission_amount_idr > 0 (not IS NOT NULL) because rows
-- loaded before the preserve-on-upsert rule carry legacy zeros. Using
-- IS NOT NULL inflates the denominator and dilutes the mean (Rp61.258 vs
-- the correct Rp352.898 for Traveloka).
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
-- Rates only. Adding `reservations` to the SELECT makes Metabase default the
-- Y axis to the first numeric column and plot counts instead of percentages.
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

-- Q10a : Actual vs target occupancy, GROUP level, completed months (line, 2 series)
-- Target is weighted by rooms_available, never AVG()-ed: a 150-room property
-- must not carry the same weight as a 100-room one.
-- The target_occupancy IS NOT NULL filter is load-bearing, not cosmetic: it
-- guarantees numerator and denominator span the same property set. Without it,
-- a property lacking a target would contribute to SUM(rooms_available) but not
-- to SUM(target_occupancy * rooms_available), understating the group target.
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
-- Deliberately NOT bounded to completed months, unlike Q10a: this is the detail
-- drill-down and includes the current month's on-the-books position. The chart
-- above is the completed-month trend. If you prefer symmetry, add
--   AND month_start < date_trunc('month', CURRENT_DATE)::date
-- which reduces the result from 60 to 55 rows and requires updating the design
-- document's stated row count.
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
-- DO NOT add net_revenue_idr, total_revenue_idr or ota_commission_idr here.
-- net = room + fnb - commission, so stacking it on top of its own components
-- doubles every bar (41.5B where the true total is ~20B). Commission and net
-- belong in a separate table card.
-- The upper bound also removes the January-2027 spillover bar (Rp368.318.017),
-- which is nights crossing over from late-December stays, not a collapse.
SELECT month_start,
       ROUND(SUM(room_revenue_idr)) AS room_revenue_idr,
       ROUND(SUM(fnb_revenue_idr))  AS fnb_revenue_idr
FROM mart.mv_revenue_monthly
WHERE month_start >= date_trunc('month', CURRENT_DATE - INTERVAL '24 months')::date
  AND month_start <  date_trunc('month', CURRENT_DATE)::date
GROUP BY month_start
ORDER BY month_start;

-- ------------------------------------------------------------
-- Q12 / Q13 : year-to-date, anchored to the current year rather than a
-- hardcoded 2026 so the cards roll forward without editing. Today this
-- resolves to 2026-01-01, so the documented figures are unchanged.
-- Holiday coverage depends on libur_nasional.csv being loaded for the year;
-- an unloaded year yields a single "Normal day" bucket, which is a data gap,
-- not a query defect.
-- Both families are season-confounded (limitation 11): holidays cluster in
-- Jan/Mar/May and rain falls Oct-Apr, while demand peaks Jun-Aug/Dec.
-- Card descriptions must carry the correlation-not-causation caveat.
-- ------------------------------------------------------------

-- Q12a : Holiday effect on occupancy, % only (bar)
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q12b : Holiday effect on ADR & RevPAR, IDR only (bar, 2 series)
-- Both series are IDR, so one axis is correct. Do not add occupancy_pct or
-- property_days: mixing % or counts with IDR renders the % bars invisible.
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q12c : Holiday effect - full detail (table)
-- Rename the property_days column to "Property-Days" in Metabase and format as
-- a plain integer: it counts property-days, not properties.
SELECT CASE WHEN is_holiday THEN 'Holiday' ELSE 'Normal day' END AS day_type,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_sold), 0))      AS adr_idr,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
GROUP BY 1
ORDER BY 1;

-- Q13a : Weather effect on occupancy, % only (bar)
-- weather_category IS NOT NULL drops date/city pairs with no observation. If
-- weather coverage has gaps, Q13's property_days total will be lower than Q12's;
-- that difference is coverage, not a discrepancy.
SELECT weather_category AS weather,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;

-- Q13b : Weather effect on RevPAR, IDR only (bar)
SELECT weather_category AS weather,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;

-- Q13c : Weather effect - full detail (table)
SELECT weather_category AS weather,
       COUNT(*) AS property_days,
       ROUND(SUM(rooms_sold)::numeric / NULLIF(SUM(rooms_available), 0) * 100, 2) AS occupancy_pct,
       ROUND(SUM(room_revenue_idr) / NULLIF(SUM(rooms_available), 0)) AS revpar_idr
FROM mart.v_occupancy_daily
WHERE full_date >= date_trunc('year', CURRENT_DATE)::date
  AND full_date <  CURRENT_DATE
  AND weather_category IS NOT NULL
GROUP BY 1
ORDER BY 1;