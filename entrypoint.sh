#!/bin/bash
set -e
ETL_SCHEDULE="${ETL_SCHEDULE:-0 * * * *}"
SIMULATE_SCHEDULE="${SIMULATE_SCHEDULE:-*/10 * * * *}"
REFRESH_SCHEDULE="${REFRESH_MART_SCHEDULE:-0 5 1 * *}"
RECONCILE_SCHEDULE="${RECONCILE_SCHEDULE:-30 2 * * *}"

{
  echo "$ETL_SCHEDULE root flock -n /tmp/etl.lock python /app/run_etl.py >> /var/log/etl_cron.log 2>&1"
  echo "$SIMULATE_SCHEDULE root flock -n /tmp/sim.lock python /app/simulate_pms.py >> /var/log/sim_cron.log 2>&1"
  echo "$REFRESH_SCHEDULE root flock -n /tmp/mart.lock python /app/refresh_mart.py >> /var/log/mart_cron.log 2>&1"
  echo "$RECONCILE_SCHEDULE root flock -n /tmp/rec.lock python /app/reconcile_daily.py >> /var/log/reconcile_cron.log 2>&1"
} > /etc/cron.d/nusantara-etl
chmod 0644 /etc/cron.d/nusantara-etl
echo "crontab installed:"; cat /etc/cron.d/nusantara-etl
exec cron -f