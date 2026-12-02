#!/bin/bash
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    -- 1. Roles
    CREATE ROLE ${PMS_DB_USER} WITH LOGIN PASSWORD '${PMS_DB_PASS}';
    CREATE ROLE ${DW_DB_USER}  WITH LOGIN PASSWORD '${DW_DB_PASS}';
    CREATE ROLE ${BI_DB_USER}  WITH LOGIN PASSWORD '${BI_DB_PASS}';
    CREATE ROLE ${MB_DB_USER}  WITH LOGIN PASSWORD '${MB_DB_PASS}';

    -- 2. Databases (owner => owns 'public' schema via pg_database_owner)
    CREATE DATABASE pms_db      OWNER ${PMS_DB_USER};
    CREATE DATABASE dw_db       OWNER ${DW_DB_USER};
    CREATE DATABASE metabase_db OWNER ${MB_DB_USER};

    -- 3. Cross-database access
    GRANT CONNECT ON DATABASE pms_db TO ${DW_DB_USER};
    GRANT CONNECT ON DATABASE dw_db  TO ${BI_DB_USER};
EOSQL

echo "Databases and roles initialized."