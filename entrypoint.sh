#!/bin/bash
set -e

ETL_SCHEDULE="${ETL_SCHEDULE:-0 * * * *}"
SIMULATE_SCHEDULE="${SIMULATE_SCHEDULE:-*/10 * * * *}"
REFRESH_SCHEDULE="${REFRESH_MART_SCHEDULE:-0 5 1 * *}"
RECONCILE_SCHEDULE="${RECONCILE_SCHEDULE:-30 2 * * *}"

PY="$(command -v python)"

"$PY" - <<'PYEOF' > /app/runtime.env
import os, shlex
PREFIXES = ("PMS_", "DW_", "BI_", "MB_", "SMTP_", "ALERT_", "ETL_", "SIMULATE_",
            "REFRESH_", "RECONCILE_", "API_", "WEATHER_", "FX_", "OTA_", "STATIC_",
            "INITIAL_", "WATERMARK_", "COPY_", "GUEST_", "POSTGRES_", "METABASE_")
for k, v in sorted(os.environ.items()):
    if k.startswith(PREFIXES) or k in {"TZ", "PYTHONPATH"}:
        print(f"export {k}={shlex.quote(v)}")
PYEOF
chmod 0600 /app/runtime.env

{
  echo "SHELL=/bin/bash"
  echo "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  echo "PYTHONUNBUFFERED=1"
  echo ""
  echo "$ETL_SCHEDULE root . /app/runtime.env; cd /app && flock -n /tmp/etl.lock $PY /app/run_etl.py >> /var/log/etl_cron.log 2>&1"
  echo "$SIMULATE_SCHEDULE root . /app/runtime.env; cd /app && flock -n /tmp/sim.lock $PY /app/simulate_pms.py >> /var/log/sim_cron.log 2>&1"
  echo "$REFRESH_SCHEDULE root . /app/runtime.env; cd /app && flock -n /tmp/mart.lock $PY /app/refresh_mart.py >> /var/log/mart_cron.log 2>&1"
  echo "$RECONCILE_SCHEDULE root . /app/runtime.env; cd /app && flock -n /tmp/rec.lock $PY /app/reconcile_daily.py >> /var/log/reconcile_cron.log 2>&1"
} > /etc/cron.d/nusantara-etl
chmod 0644 /etc/cron.d/nusantara-etl

echo "crontab installed:"; cat /etc/cron.d/nusantara-etl
exec cron -f