# Nusantara Stay Hotels — Data Warehouse & BI

An end-to-end hotel analytics platform: a Kimball-style dimensional warehouse on PostgreSQL 16, a Python ETL layer with watermark-based incremental loading, a presentation mart, and a 13-question Metabase dashboard — all reproducible from code, scheduled in containers, and guarded by independent verification suites.

Five properties, ~1 M reservations, 13 years of history (2014–2026), five source types (OLTP, OTA CSV, XLSX, static CSV, REST APIs).

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        PMS["pms_db\npms_p1 … pms_p5\n(OLTP)"]
        OTA["OTA CSV\n(inbox)"]
        XLSX["XLSX\ntarif / target"]
        CSV["Static CSV\nholiday, mapping"]
        WX["Open-Meteo API"]
        FX["Frankfurter API"]
    end

    subgraph Postgres["Postgres (dw_db)"]
        STG["staging.*\n(raw, append)"]
        CTX["staging.c_*\n(UNLOGGED,\ndeduped)"]
        DW["dw.dim_*\ndw.fact_*\n(428 partitions)"]
        ETL["etl.etl_log\netl_reject\nwatermarks\nfx / maps"]
        MRT["mart.v_*\nmart.mv_*"]
    end

    subgraph Consumers
        MB["Metabase\n(bi_reader)"]
        MAIL["Mailpit\n(alerts)"]
    end

    PMS -- "COPY\n(5 schemas)" --> STG
    OTA & XLSX & CSV -- "read / hash" --> STG
    WX & FX -- "requests" --> STG

    STG -->|"transform\ndedup, parse, conform"| CTX
    CTX -->|"dimension\nresolution"| DW
    DW -->|"views &\nmatviews"| MRT
    MRT -->|"SELECT only"| MB

    ETL -. "logs / rejects\nwatermarks" .-> MB
    MB -. "failure alerts" .-> MAIL

    classDef src fill:#2d3748,color:#fff,stroke:#4a5568
    classDef pg fill:#1a365d,color:#fff,stroke:#2b6cb0
    classDef cons fill:#285e61,color:#fff,stroke:#38a169
    class PMS,OTA,XLSX,CSV,WX,FX src
    class STG,CTX,DW,ETL,MRT pg
    class MB,MAIL cons
```

**Four schemas, four roles, one direction of privilege.**

| Schema | Purpose | Written by |
| :--- | :--- | :--- |
| `staging` | Raw landing (append) + cleaned `c_*` transform tables | `etl_writer` |
| `dw` | Conformed dimensions + partitioned facts | `etl_writer` |
| `etl` | Logs, rejects, watermarks, FX rates, room-type maps | `etl_writer` |
| `mart` | Views + materialized views for BI | `etl_writer` (owner) |

| Role | Rights |
| :--- | :--- |
| `dba_admin` | Superuser — DDL, grants, backups |
| `pms_app` | Owns `pms_p*` (OLTP simulation) |
| `etl_writer` | Reads OLTP; writes `staging`, `dw`, `etl`, `mart` |
| `bi_reader` | `SELECT` on `mart` **only** — no access to `dw`, `staging`, `etl` |

Views execute with owner rights, so `bi_reader` reaches warehouse data exclusively through the mart. This boundary is asserted by `verify_mart.py`.

---

## Services

| Container | Image | Purpose | Port |
| :--- | :--- | :--- | :--- |
| `nusantara_postgres` | `postgres:16` | `dw_db`, `pms_db`, `metabase_db` | `5432` |
| `nusantara_etl` | built (`Dockerfile`) | cron: ETL, simulator, mart refresh, reconcile | — |
| `nusantara_backup` | built (`ops/Dockerfile.backup`) | cron: `pg_dump`, restore test | — |
| `nusantara_metabase` | `metabase/metabase` | Dashboards | `3000` |
| `nusantara_mailpit` | `axllent/mailpit` | ETL failure alerts | `8025` |

The backup service uses `postgres:16-alpine` because `pg_dump` must match the server's major version — the ETL image's Debian client is 15 and would refuse.

---

## Quickstart

```bash
git clone https://github.com/Arz-zrs/BI-DataWarehouse-UTS.git
cd BI-DataWarehouse-UTS

# 1. Configuration
cp .env.example .env
#    fill every password, then generate the guest-hash salt:
python3 -c "import secrets; print(secrets.token_hex(32))"   # -> GUEST_HASH_SALT

# 2. Database server (roles + databases are created by init_db.sh on first boot)
docker compose up -d postgres
docker compose ps            # wait for "healthy"

# 3. Python environment
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 4. Schemas, seeds, grants, helpers  (or: bash rebuild.sh)
PSQL="docker exec -i nusantara_postgres psql -U dba_admin -v ON_ERROR_STOP=1"
$PSQL -d dw_db    < sql/01_dw_core.sql
$PSQL -d dw_db    < sql/02_dw_seed.sql
$PSQL -d dw_db    < sql/03_staging.sql
$PSQL -d pms_db   < sql/04_pms_oltp.sql
$PSQL -d postgres < sql/05_grants.sql
$PSQL -d dw_db    < sql/06_transform_helpers.sql
$PSQL -d dw_db    < sql/07_transform_tables.sql
$PSQL -d dw_db    < sql/08_fact_stage.sql

# 5. Synthetic source data (~1M reservations + OTA/XLSX/CSV files)
python generate_synthetic_data.py

# 6. Historical external backfill, then the first full load
python run_backfill_external.py
python run_etl.py

# 7. Presentation layer
$PSQL -d dw_db < sql/09_mart_views.sql
$PSQL -d dw_db < sql/10_mart_matviews.sql
python refresh_mart.py

# 8. Independent verification — must be 16/16 and 14/14
python verify_dw.py
python verify_mart.py

# 9. Everything else: scheduler, backup, Metabase, mail
docker compose up -d --build
python provision_metabase.py     # or configure Metabase by hand
```

Dashboards: **<http://localhost:3000>** · Alert inbox: **<http://localhost:8025>**

> **⚠️ `docker compose down -v` destroys the warehouse**
>
> `-v` deletes the `pgdata` volume. Postgres then re-initialises and `init_db.sh` recreates **empty** databases with correct roles — every table gone, including Metabase's dashboards. Use plain `docker compose down` to pause; the volume, watermarks and staged rows all survive. Also avoid `docker volume prune` and `docker system prune --volumes`.

---

## Repository Layout

```text
sql/
  01_dw_core.sql              dimensions, facts, 428 partitions, BRIN + B-tree
  02_dw_seed.sql              date spine 2013–2029, Unknown members, channels
  03_staging.sql              16 raw landing tables
  04_pms_oltp.sql             5 property schemas × 8 OLTP tables
  05_grants.sql               roles, schema grants, default privileges
  06_transform_helpers.sql    etl.try_numeric / try_date
  07_transform_tables.sql     try_date_dmy, fx_usd_idr, ref_to_uuid, c_* tables
  08_fact_stage.sql           c_res_key (dimension resolution, once per run)
  09_mart_views.sql           5 presentation views + ownership
  10_mart_matviews.sql        2 materialized views + unique indexes
  11_dashboard_questions.sql  13 native Metabase queries (mart-only)

etl/
  config.py db.py util.py             env, connections (WIB), safe helpers
  logger.py staging.py                etl_log/reject/file, COPY streaming
  extractors/base.py                  BaseExtractor, ApiExtractor (abstract)
  extractors/pms.py                   incremental + reference + window re-pull
  extractors/files.py                 CsvExtractor, ExcelExtractor
  extractors/api.py                   WeatherApiExtractor, FxApiExtractor
  transform.py                        dedup, parse, validate, conform
  load_dims.py load_facts.py          dimension / fact loaders
  dq.py notify.py cleanup.py preflight.py

ops/
  backup.py restore_test.py           snapshot-consistent dump + restore drill
  Dockerfile.backup backup-entrypoint.sh

run_etl.py                    the orchestrator (extract→…→DQ→cleanup→promote)
reconcile_daily.py            3-day sweep, full DQ, OLTP↔DW, backup health
verify_dw.py verify_mart.py   16 + 14 independent checks
simulate_pms.py               live OLTP mutations for demos
refresh_mart.py               REFRESH MATERIALIZED VIEW CONCURRENTLY
provision_metabase.py         idempotent dashboard provisioning via API
generate_synthetic_data.py    deterministic source generator
rebuild.sh                    schema → data → extract → load, fail-fast
Dockerfile entrypoint.sh      ETL image + crontab installation
```

---

## Data Model

### Facts

| Fact | Grain | Partitioning | Load strategy |
| :--- | :--- | :--- | :--- |
| `fact_reservation` | one row per reservation | RANGE by year on `check_in_date_key` (17 + default) | upsert on `(reservation_id, check_in_date_key)`; delete-then-insert when check-in moves |
| `fact_daily_room_occupancy` | date × property × room type | RANGE by month (204 + default) | delete + reinsert the run's date window |
| `fact_revenue` | reservation × date × category (`room` / `fnb`) | RANGE by month (204 + default) | delete + reinsert the run's date window |
| `fact_kpi_target` | property × month | none | full replace, **skipped when source absent** |

**428 table partitions.** `pg_class` reports 1,989 rows with `relispartition` because partitioned indexes contribute 1,561 child indexes — filter `relkind = 'r'` when counting tables.

Each fact carries a `DEFAULT` partition to hold rows whose date key resolves to the Unknown member (`-1`), so an unresolvable row loads and is logged rather than aborting the run.

### Dimensions

- `dim_date` (6,210 rows: 2013-01-01 → 2029-12-31 plus Unknown)
- `dim_property`
- `dim_room_type` (conformed STD/DLX/SUITE)
- `dim_channel` (controlled list)
- `dim_guest` (SHA-256 salted hash + country only)
- `dim_weather`

Every dimension has an Unknown member at key `-1`. Facts referencing a missing business key land on `-1` **and** write to `etl.etl_reject` — never silently dropped.

### Privacy

Guest e-mail is hashed with a per-deployment salt **during extract**. Name and phone never leave `pms_db`. `verify_dw.py` asserts no `email`, `full_name` or `phone` column exists anywhere in `dw` or `staging`.

---

## ETL Pipeline

`run_etl.py` runs one sequential job under `flock -n`:

1. **Extract** — five extractors, all streaming through `COPY`, never materialising a full dataset in Python.
   - **PMS:** `REPEATABLE READ` + `READ ONLY` snapshot across all five schemas; `updated_at > watermark − 5 min` overlap; rows dated in the future deferred.
   - **OTA CSV:** new files only, archived after success, recorded in `etl_file`.
   - **XLSX / static CSV:** reloaded only when the SHA-256 changes.
   - **APIs:** 3 retries with exponential backoff; `min_interval` throttle (weather 60 min, FX 24 h).
2. **Window re-pull** — `reextract_window()` re-reads *complete* reservations, stays, F&B and guests for every date the batch touches, ignoring the watermark. This is what makes the aggregate rebuild safe.
3. **Transform** — dedup by business key (latest wins), safe type casting, status conformance (`booked` → `confirmed`), room-type UUID → standard code, OTA `booking_ref` → UUID matching, USD→IDR at the check-in-date rate with business-day carry-forward. Rejects go to `etl_reject` with a reason.
4. **Load dimensions**, then **facts** — one transaction per table.
5. **Data quality** — 7 checks, batch-scoped hourly / full-scoped nightly.
6. **Cleanup** — staging truncated *only* after everything succeeded.
7. **Promote watermarks** — only on a fully successful run.

Any failure raises, sends a throttled alert to Mailpit, and leaves staging and watermarks untouched so the next run re-reads the same window.

### Data Quality Checks

| Check | Blocking |
| :--- | :--- |
| `dq_unknown_keys` | Yes |
| `dq_date_order` | Yes |
| `dq_overbooking` | Yes |
| `dq_negative_amount` | Yes |
| `dq_revenue_orphans` | Yes |
| `dq_room_nights_vs_revenue` | Yes |
| `dq_ota_without_commission` | No — informational |

The last one is intentionally non-blocking: OTA reports arrive weeks after the stay, so most historical OTA reservations legitimately have no commission yet.

---

## Operating Schedule

Installed into `/etc/cron.d/nusantara-etl` and `/etc/crontabs/root` at container start, from `.env`. Every job is wrapped in `flock -n`, so an overrunning job is skipped and logged rather than stacked.

| Schedule | Job | Container |
| :--- | :--- | :--- |
| `0 * * * *` | `run_etl.py` | `etl` |
| `15 * * * *` | `refresh_mart.py` | `etl` |
| `*/10 * * * *` | `simulate_pms.py` | `etl` |
| `30 2 * * *` | `reconcile_daily.py` | `etl` |
| `0 5 * * *` | `ops/backup.py` | `backup` |
| `0 6 2 * *` | `ops/restore_test.py` | `backup` |

Two container-specific details that the naive version gets wrong:

- **cron strips the environment.** The entrypoints snapshot the effective container env (including `PMS_DB_HOST=postgres`, `SMTP_HOST=mailpit`) to a `runtime.env` that each job sources, and `cd /app` so relative data paths resolve against the mounted volume.
- **cron's PATH excludes `/usr/local/bin`.** The interpreter is resolved with `command -v python` and written as an absolute path.

Inside the Docker network the DB host is `postgres`, not `localhost`; the compose `environment:` block overrides the host-oriented `.env` values.

---

## Verification & Testing

```bash
python verify_dw.py       # 16 checks
python verify_mart.py     # 14 checks
python run_dq.py --full   # 7 DQ checks, full scope
```

`verify_dw.py` recomputes from the OLTP independently of the ETL: reservation counts, sold nights, room revenue and F&B value must match to the cent, plus partition routing, PII absence, hash shape, drill-across consistency and target ranges.

`verify_mart.py` checks metric identities (`RevPAR = Occupancy × ADR`), view grain uniqueness, view↔matview↔fact agreement, and probes the privilege boundary by connecting as `bi_reader` and asserting `dw` is denied.

### Negative Testing

```bash
# Corrupt one revenue row, confirm DQ catches it
docker exec -it nusantara_postgres psql -U dba_admin -d dw_db -c \
"WITH t AS (SELECT revenue_key, date_key FROM dw.fact_revenue LIMIT 1)
 UPDATE dw.fact_revenue r SET amount_idr = -1000 FROM t
  WHERE r.revenue_key = t.revenue_key AND r.date_key = t.date_key;"
python run_dq.py --full        # must FAIL on dq_negative_amount
```

A full reload repairs it. The alert path can be exercised directly:

```bash
python -c "from etl.notify import send_alert; print(send_alert('test','body'))"
```

Throttled to one message per `ALERT_THROTTLE_MIN`.

---

## Dashboard

**Nusantara Stay – Ringkasan Kinerja**, 13 native questions, all reading `mart` only. Queries live in `sql/11_dashboard_questions.sql`.

| # | Question | Source | Display |
| :--- | :--- | :--- | :--- |
| 1–3 | Occupancy / ADR / RevPAR | `v_occupancy_daily` | Number |
| 4 | Total revenue | `mv_revenue_monthly` | Number |
| 5 | Occupancy trend, 90 d | `v_occupancy_daily` | Line |
| 6 | ADR & RevPAR trend, 24 mo | `v_kpi_vs_target` | Line, 2 series |
| 7 | Reservations / realised revenue per channel | `mv_channel_perf` | 2 bar cards |
| 8 | OTA commission per channel | `mv_channel_perf` | Table |
| 9 | Cancellation & no-show rate | `mv_channel_perf` | Bar |
| 10 | Actual vs target occupancy | `v_kpi_vs_target` | Line + table |
| 11 | Room vs F&B revenue | `mv_revenue_monthly` | Stacked bar |
| 12–13 | Holiday / weather effect | `v_occupancy_daily` | % chart + IDR chart + table |

**Metabase connection:** host `postgres` (not `localhost`), db `dw_db`, user `bi_reader`, additional JDBC options `options=-c timezone=Asia/Jakarta`.

Three presentation rules the dashboard enforces:

- **Ratios are recomputed from summed components**, never `AVG()` of a ratio. Group targets are weighted by `rooms_available`.
- **One unit per axis.** Counts, percentages and IDR are never mixed; Q12/Q13 split into a % chart, an IDR chart, and a detail table.
- **Completed months only** for trend cards (`month_start < date_trunc('month', CURRENT_DATE)`), so partial and spillover months don't read as collapses.

---

## Backup & Recovery

`ops/backup.py` opens a `REPEATABLE READ` transaction, exports its snapshot with `pg_export_snapshot()`, and runs `pg_dump -Fc --snapshot=… --exclude-schema=staging` against it — so the dump and the `.counts` sidecar describe **the same instant**.

- **Daily** at 05:00, **weekly** copy on Sundays, rotation 14 daily + 8 weekly (~3.3 GB).
- `staging` excluded: it is rebuildable by design.
- **Monthly restore drill** (06:00 on the 2nd): restore into a temp database, compare every table's row count against `.counts`, drop it.
- `reconcile_daily.py` fails if no successful backup exists within 36 hours.

**Disaster recovery:** restore the dump (ownership and grants are preserved), then re-apply `sql/03_staging.sql` before resuming the ETL.

---

## Verified State

Snapshot at the time of writing; figures drift slowly because `simulate_pms.py` keeps mutating the source.

| Metric | Value |
| :--- | :--- |
| Reservations | 1,000,209 |
| Stay rows | 2,081,152 |
| Sold room-nights | 1,823,342 |
| Room revenue | Rp 1,756,955,980,577.53 |
| F&B revenue | Rp 190,887,398,555.23 |
| OTA commission | Rp 2,559,762,130 |
| Occupancy fact rows | 71,280 |
| Revenue fact rows | ~2,493,055 |
| Table partitions | 428 |
| Backup | 148 MB, 20 tables, 3,802,206 rows |
| `verify_dw` | **16 / 16** |
| `verify_mart` | **14 / 14** |
| OLTP ↔ DW reconciliation | identical on all four measures |

Dashboard indicators for the last complete month (Nov 2026): occupancy **66.49%**, ADR **Rp 736,961**, RevPAR **Rp 489,997**, total revenue **Rp 10,086,811,215**.

---

## Design Decisions Worth Knowing

These are the non-obvious choices, several of them learned the hard way.

### 1. The rebuild window is derived from the batch, not a fixed span

`fact_daily_room_occupancy` and `fact_revenue` are rebuilt by delete + reinsert. A fixed "last 3 days" window silently assumed every changed reservation lives in the recent past — forward bookings broke it, leaving reservations with `room_nights > 0` and zero revenue rows. The window is now `min/max(stay_date, txn_date)` of the batch, re-pulled in full.

### 2. Full-replace loads skip when their source is absent from staging

The XLSX/holiday extract skips unchanged files by hash. Combined with truncate-then-insert, an unchanged file wiped 60 KPI targets, 45 rate-card rows and 32 holiday flags. Guarded now.

### 3. Every destructive rebuild asserts its inputs are complete before deleting

`reconcile_daily.py` once rebuilt facts without the reference tables in staging: `c_room` was empty, every `property_key` resolved to `-1`, and the occupancy DELETE ran with a zero-row INSERT. `FactLoader` now refuses to start on `c_room = 0`, `c_reservation = 0`, or any `property_key = -1`.

> These three are one invariant at three layers. Each was surfaced by the DQ or verify suites before reaching a dashboard — the strongest argument for having an independent verification layer at all.

### 4. Monthly cards read materialized views

A month predicate cannot be pushed below the view's aggregation, so `v_revenue_monthly` scanned all 204 partitions (2.5 M rows) and spilled 253 MB to disk on every render — 9.4 s. `mv_revenue_monthly` has 785 rows and answers in milliseconds; freshness comes from the `:15` refresh. `work_mem` is raised to 256 MB for `bi_reader` and `etl_writer` to keep the refresh in memory.

### 5. Commission is NULL until a report arrives, and preserved on upsert

`COALESCE(EXCLUDED.commission, existing.commission)` keeps a loaded commission when a later batch has no OTA report. "Has report" is counted as `commission_amount_idr > 0`, not `IS NOT NULL`, because rows loaded before this rule carry legacy zeros.

### 6. OTA dedup runs *after* validation

Dirty rows deliberately reuse a real `booking_ref`; deduping first would let a corrupt row displace a clean one on an `_extracted_at` tie.

### 7. Commission is allocated across revenue months

`v_channel_perf` groups by booking month, `v_revenue_monthly` by revenue month. Rather than mix bases, commission is spread across a reservation's room-revenue months in proportion to room revenue — both views sum to the same total.

### 8. Watermarks are naive `TIMESTAMP` in WIB

PMS `updated_at` is `timestamp` without time zone; a `timestamptz` watermark shifts by the session offset and silently skips or re-reads rows. All sessions pin `Asia/Jakarta`.

### 9. Payments are not revenue

`pms_payment` is extracted but deliberately unused by the facts. Payment is settlement; recognising revenue from `stay` and `fnb_transaction` avoids counting the same money twice.

---

## Known Limitations

1. **Synthetic data.** One demand model for all five properties; no causal holiday or weather effect. Q12/Q13 differences are **season-confounded** — holidays cluster in low-season months and rain falls Oct–Apr, while demand peaks Jun–Aug/Dec. Correlation, not causation.
2. **Room inventory is a current snapshot.** `rooms_available` reflects today's room count, not a historical inventory, so distant-past occupancy uses present capacity.
3. **OTA↔PMS matching relies on a `booking_ref` convention** (`TVL`/`AGD` + UUID without hyphens). A real feed would need a mapping table.
4. **Forward dates refresh lazily.** Dates beyond the rebuild window update only when they enter it, or via reconcile / full reload. Far-future on-the-books occupancy therefore lags by design.
5. **Commission coverage is sparse.** Only the Nov–Dec 2026 OTA reports exist, so ~442 k historical OTA reservations have no commission — expected, and why that DQ check is informational.
6. **Metabase API provisioning is version-sensitive.** `provision_metabase.py` tries both dashboard-card endpoint shapes; if it fails, create the 13 native questions manually from `sql/11_dashboard_questions.sql`. The dashboard reads the same views either way.
7. **Single-node Postgres.** No replication or HA; recovery is dump-based.

---

## Troubleshooting

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `relation "etl.etl_log" does not exist` | Volume was wiped (`down -v`) | `bash rebuild.sh` |
| `function etl.try_date(text) does not exist` | Helper SQL not applied | Apply `sql/06`–`08` |
| `must be owner of materialized view` | Matview owned by `dba_admin` | Re-run `sql/10` (ends with `ALTER … OWNER TO etl_writer`) |
| `flock: failed to execute python` | cron PATH lacks `/usr/local/bin` | Rebuild the ETL image (entrypoint resolves an absolute path) |
| `Missing required environment variable` in a cron job | cron strips env | Rebuild; jobs source `runtime.env` |
| Q10 returns no rows | `fact_kpi_target` empty | Clear its `etl_file` row, re-run `run_etl.py` |
| Dashboard card takes ~10 s | Reading a plain view for a monthly aggregate | Point it at the matview; refresh hourly |
| `mv_* ≠ view` in `verify_mart` | Matview stale | `python refresh_mart.py`; set `REFRESH_MART_SCHEDULE=15 * * * *` |
| Occupancy collapses on recent dates | Rebuild ran on incomplete staging | Fixed by the input guards; repair with a full reload |
| `cannot change data type of view column` | `CASE` drops the `varchar(n)` typmod | Cast back, e.g. `END::varchar(20)` |

**Force a full reload** (repairs any fact-level damage):

```bash
docker exec -it nusantara_postgres psql -U dba_admin -d dw_db -c \
"DELETE FROM etl.etl_watermark WHERE source_name LIKE 'pms:%';"
python run_etl.py && python refresh_mart.py
python verify_dw.py && python verify_mart.py
```

**Inspect recent runs:**

```sql
SELECT job_name, source_name, status, rows_extracted, rows_loaded, rows_rejected,
       round(EXTRACT(EPOCH FROM (ended_at - started_at))) AS secs
FROM etl.etl_log ORDER BY log_id DESC LIMIT 25;

SELECT reason, count(*) FROM etl.etl_reject GROUP BY 1 ORDER BY 2 DESC;
```

---

## Configuration Reference

All configuration lives in `.env` (never committed); `.env.example` carries the same keys with placeholder secrets.

| Group | Keys |
| :--- | :--- |
| Server | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` |
| Connections | `PMS_DB_*`, `DW_DB_*`, `BI_DB_*` |
| ETL behaviour | `PMS_SCHEMA_LIST`, `INITIAL_LOAD_FROM`, `WATERMARK_OVERLAP_MIN`, `COPY_BATCH_ROWS`, `GUEST_HASH_SALT` |
| APIs | `WEATHER_API_URL`, `WEATHER_ARCHIVE_URL`, `FX_API_URL`, `API_RETRY_MAX`, `API_RETRY_BACKOFF_SEC`, `*_MIN_INTERVAL_MIN` |
| Files | `OTA_INBOX_DIR`, `OTA_ARCHIVE_DIR`, `STATIC_DIR` |
| Alerts | `SMTP_HOST`, `SMTP_PORT`, `ALERT_EMAIL_TO`, `ALERT_EMAIL_FROM`, `ALERT_THROTTLE_MIN` |
| Schedules | `ETL_SCHEDULE`, `SIMULATE_SCHEDULE`, `REFRESH_MART_SCHEDULE`, `RECONCILE_SCHEDULE`, `BACKUP_SCHEDULE`, `RESTORE_TEST_SCHEDULE` |
| Backup | `BACKUP_DIR`, `BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY` |
| Metabase | `METABASE_URL`, `METABASE_ADMIN_EMAIL`, `METABASE_ADMIN_PASSWORD`, `METABASE_SITE_NAME` |

Keep `GUEST_HASH_SALT` stable for the life of a deployment — changing it rewrites every anonymised guest identifier on the next load.