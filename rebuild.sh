#!/usr/bin/env bash
set -euo pipefail

PSQL="docker exec -i nusantara_postgres psql -U dba_admin -v ON_ERROR_STOP=1"

for f in sql/01_dw_core.sql sql/02_dw_seed.sql sql/03_staging.sql \
         sql/04_pms_oltp.sql sql/05_grants.sql sql/06_transform_helpers.sql \
         sql/07_transform_tables.sql sql/08_fact_stage.sql \
         sql/09_mart_views.sql sql/10_mart_matviews.sql; do
  [[ -f "$f" ]] || { echo "MISSING: $f"; exit 1; }
done

echo "== 1/6 schema =="
$PSQL -d dw_db    < sql/01_dw_core.sql
$PSQL -d dw_db    < sql/02_dw_seed.sql
$PSQL -d dw_db    < sql/03_staging.sql
$PSQL -d pms_db   < sql/04_pms_oltp.sql
$PSQL -d postgres < sql/05_grants.sql
$PSQL -d dw_db    < sql/06_transform_helpers.sql
$PSQL -d dw_db    < sql/07_transform_tables.sql
$PSQL -d dw_db    < sql/08_fact_stage.sql

echo "== 2/6 source data =="
rm -f data/ota_archive/*.csv
python generate_synthetic_data.py

echo "== 3/6 external backfill =="
python run_backfill_external.py

echo "== 4/6 full load =="
python run_etl.py

echo "== 5/6 mart =="
$PSQL -d dw_db < sql/09_mart_views.sql
$PSQL -d dw_db < sql/10_mart_matviews.sql
python refresh_mart.py

echo "== 6/6 verify =="
python verify_dw.py
python verify_mart.py

echo "Rebuild complete."