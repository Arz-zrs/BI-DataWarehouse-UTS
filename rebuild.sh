#!/usr/bin/env bash
set -euo pipefail

PSQL="docker exec -i nusantara_postgres psql -U dba_admin -v ON_ERROR_STOP=1"

echo "== 1/5 schemas, seeds, grants, helpers =="
$PSQL -d dw_db    < sql/01_dw_core.sql
$PSQL -d dw_db    < sql/02_dw_seed.sql
$PSQL -d dw_db    < sql/03_staging.sql
$PSQL -d pms_db   < sql/04_pms_oltp.sql
$PSQL -d postgres < sql/05_grants.sql
$PSQL -d dw_db    < sql/07_transform_helpers.sql

echo "== 2/5 clear stale OTA archive (generator recreates inbox) =="
rm -f data/ota_archive/*.csv

echo "== 3/5 synthetic source data + external files =="
python generate_synthetic_data.py

echo "== 4/5 extract =="
python run_backfill_external.py
python run_extract_all.py

echo "== 5/5 dimensions =="
python run_load_dims.py

echo "Rebuild complete."