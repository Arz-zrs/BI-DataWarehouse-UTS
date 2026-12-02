-- Create Databases
CREATE DATABASE pms_db;
CREATE DATABASE dw_db;
CREATE DATABASE metabase_db;

-- 1. pms_app: Owner of OLTP PMS
CREATE ROLE pms_app WITH LOGIN PASSWORD 'pms_pass';
-- 2. etl_writer: Reads OLTP, writes to staging/dw/etl/mart
CREATE ROLE etl_writer WITH LOGIN PASSWORD 'etl_pass';
-- 3. bi_reader: Only SELECT on mart schema (for Metabase)
CREATE ROLE bi_reader WITH LOGIN PASSWORD 'bi_pass';

-- Grant basic connection privileges
GRANT CONNECT ON DATABASE pms_db TO pms_app, etl_writer;
GRANT CONNECT ON DATABASE dw_db TO etl_writer, bi_reader;