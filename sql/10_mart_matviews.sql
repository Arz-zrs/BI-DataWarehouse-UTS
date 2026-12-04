\set ON_ERROR_STOP on

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_revenue_monthly AS
SELECT * FROM mart.v_revenue_monthly;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_rev_month
    ON mart.mv_revenue_monthly (month_start, property_code);

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_channel_perf AS
SELECT * FROM mart.v_channel_perf;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_chan_perf
    ON mart.mv_channel_perf (booking_month, property_code, channel_code);

GRANT SELECT ON ALL TABLES IN SCHEMA mart TO bi_reader;
ALTER MATERIALIZED VIEW mart.mv_revenue_monthly OWNER TO etl_writer;
ALTER MATERIALIZED VIEW mart.mv_channel_perf    OWNER TO etl_writer;