#!/bin/bash
set -e
BACKUP_SCHEDULE="${BACKUP_SCHEDULE:-0 5 * * *}"
RESTORE_TEST_SCHEDULE="${RESTORE_TEST_SCHEDULE:-0 6 2 * *}"
mkdir -p /backups/daily /backups/weekly

python3 - <<'PY' > /tmp/runtime.env
import os, shlex
for k, v in sorted(os.environ.items()):
    if k.startswith(("PG", "BACKUP", "RESTORE_")) or k == "TZ":
        print(f"export {k}={shlex.quote(v)}")
PY
chmod 0600 /tmp/runtime.env

cat > /etc/crontabs/root <<EOF
$BACKUP_SCHEDULE . /tmp/runtime.env; python3 /ops/backup.py >> /var/log/backup.log 2>&1
$RESTORE_TEST_SCHEDULE . /tmp/runtime.env; python3 /ops/restore_test.py >> /var/log/restore_test.log 2>&1
EOF
chmod 0600 /etc/crontabs/root
echo "backup crontab:"; cat /etc/crontabs/root
exec crond -f -l 8