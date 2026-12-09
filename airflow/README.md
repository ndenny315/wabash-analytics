# Airflow: SQL Server to BigQuery

One DAG, `wabash_source_to_bigquery`, copies the 10 `wabash_source` tables into BigQuery dataset `raw`, one day at a time. It runs in Docker next to SQL Server (Airflow 3.4, LocalExecutor, Postgres for Airflow's own bookkeeping).

```
SQL Server ──(read-only login)──> Parquet ──> GCS bucket ──(load job)──> BigQuery raw.<table>
                                                                          ops.extract_watermark
```

## What one run does

Each run covers one UTC day D (its data interval, `D 00:00` to `D+1 00:00`) and starts just after D ends.

| Task | What it does |
|---|---|
| `simulate_source_day` | Plays day D's source activity into SQL Server: runs `generator/generate.py tick --date D`, then `sql/load/apply_tick.sql`. Stands in for the ERP, not part of the pipeline. Off when `WABASH_SIMULATE_SOURCE=false`. |
| `prepare_control_table` | Creates `ops.extract_watermark` if it doesn't exist. |
| `extract_table` (x10) | Reads the rows whose `modified_date` is in the run's window, writes Parquet, uploads it to `gs://<bucket>/wabash_source/<table>/run_date=D/<table>.parquet`. |
| `load_table` (x10) | BigQuery load job into `raw.<table>`, replacing only the partition `_run_date = D`. Checks the loaded row count equals the extracted one. |
| `record_watermarks` | One MERGE into `ops.extract_watermark` with each table's window, row count and highest `modified_date`. |

## How the window works

```
lower = (latest window_end recorded for this table by an EARLIER day) - 1 hour
upper = end of day D

modified_date >= lower AND modified_date < upper
```

- **First run for a table:** no earlier window, so no lower bound: a full extract. The first run (2026-10-01) loads all history.
- **Upper bound is the end of the day, not "now".** A re-run gets the same window, and a row stamped in the future can't push the watermark ahead and make later runs skip rows.
- **One hour of overlap.** `modified_date` is stamped when a statement runs, not when its transaction commits. A long transaction can commit a row whose time is already behind the last window end. The overlap catches it. The cost is a few duplicate rows, which dbt removes.
- **A missed day heals itself.** If day D never loaded, the next run's lower bound comes from the day before D, so the gap is covered.

## What lands in BigQuery

`raw.<table>`: the source columns exactly as they are, plus:

| Column | Meaning |
|---|---|
| `_extracted_at` | When the extract ran (UTC) |
| `_run_date` | Day the run covers. Partition column. |

The grain is **one row per source row version per daily extract**. Raw is append-only: each day adds a partition and never edits older ones. The same `receipt_id` shows up again whenever the row changes (a PO closes, a soft delete) and, rarely, twice from the overlap. dbt staging keeps the newest version per key (`modified_date`, then `_extracted_at`).

Dirty data is left alone: `purchase_order.order_date` stays text, `inspection.result` keeps `PASSED`, `P` and `OK`, part numbers keep their spaces and case. Cleaning is dbt's job.

Column types come from the Parquet files, which come from SQL Server's own column types (`INFORMATION_SCHEMA.COLUMNS`): `int` to INT64, `decimal(p,s)` to NUMERIC, `bit` to BOOL, `date` to DATE, `datetime2` to a timestamp without a time zone. The audit columns (`created_date`, `modified_date`) are UTC. `inspection_date` is site-local time. dbt converts it with `site.timezone`. A new source column is added to the raw table automatically.

`ops.extract_watermark`: one row per table per day: `window_start`, `window_end`, `row_count`, `max_modified_date`, `gcs_uri`, `load_job_id`, `extracted_at`.

## Re-runs and backfills

Every task can be re-run safely:

- `extract_table` overwrites the same GCS file.
- `load_table` replaces the same partition in one atomic load job (`table$YYYYMMDD`, `WRITE_TRUNCATE`). A day with no changes deletes its partition instead.
- `record_watermarks` MERGEs on (table, day).
- `simulate_source_day` re-applies the same tick, which changes nothing (`apply_tick.sql` only updates a row if the tick's copy is at least as new).

To re-run days, clear them in the UI (Grid view, select runs, Clear), or from PowerShell:

```powershell
docker compose exec airflow-scheduler airflow backfill create --dag-id wabash_source_to_bigquery `
  --from-date 2026-10-05 --to-date 2026-10-07 --reprocess-behavior completed
```

Runs go one at a time, in date order (`max_active_runs=1`), and `simulate_source_day` waits for the previous day's to succeed (`depends_on_past`), so source changes always happen in order.

One limit: re-running an old day re-reads SQL Server as it is **now**. If a row changed again after that day, its old version is no longer in the source, so the re-run's partition won't have it. The original load did. To rebuild history exactly, rebuild the source to the backfill cutoff and replay every day (below).

## Run it (Windows, PowerShell)

One-time setup:

1. Copy the new settings from `.env.example` into your `.env` and fill them in: `WABASH_EXTRACT_PASSWORD`, `WABASH_GCS_BUCKET`, `GCP_KEY_FILE` (path to the service-account key, outside the repo, forward slashes), `AIRFLOW_JWT_SECRET`.
2. Start everything. The first time builds the Airflow image (a few minutes):
   ```powershell
   docker compose up -d --build
   ```
3. Put the source back to the backfill cutoff (2026-09-30), so Airflow can replay October and November day by day. This also creates the read-only login:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\run_ddl.ps1
   powershell -ExecutionPolicy Bypass -File .\scripts\load_data.ps1
   ```
4. Open http://localhost:8080 (no login; it only listens on your own computer) and switch on `wabash_source_to_bigquery`. It runs every day from 2026-10-01 up to yesterday, one after another, then once a day after that.

Check the result in BigQuery:

```sql
SELECT table_name, COUNT(*) AS days, SUM(row_count) AS rows, MAX(window_end) AS loaded_through
FROM `wabash-analytics.ops.extract_watermark`
GROUP BY table_name ORDER BY table_name;
```

Stop with `docker compose down`. Data stays in Docker volumes. `docker compose down -v` deletes it all, including SQL Server's data.

## Tests

```powershell
python -m pip install -r airflow/requirements-dev.txt
python -m pytest airflow/tests
```

They cover the window rules, the SQL Server to Parquet type mapping, that values reach Parquet unchanged, the load settings, the watermark JSON, and splitting `apply_tick.sql` on `GO`. They don't need Airflow, SQL Server or Google Cloud.

## Design decisions

- **Hand-written extract, not Airbyte, dlt or Fivetran.** Those would do this job in production. Writing it shows the parts they hide: watermarks, overlap, idempotent loads, type mapping.
- **Parquet through GCS, then load jobs.** Load jobs are free, atomic and keep column types. Streaming inserts cost money and can't replace a partition. The Parquet files are also a replayable copy of each day.
- **Watermarks in BigQuery (`ops`), not Airflow Variables.** They sit next to the data, anyone can query them, and they survive rebuilding Airflow.
- **Window end = end of the run's day, not the highest `modified_date` seen.** Deterministic re-runs, and a bad future timestamp can't poison the watermark.
- **Replace the day's partition on re-run.** Re-running a day can't double the data. Pure append with dedupe in dbt would also work, but then raw grows on every retry.
- **One MERGE for all watermarks.** Ten parallel MERGEs into the same small table can collide in BigQuery.
- **Read-only SQL login for the extract.** `wabash_extract` has `SELECT` on `dbo` and nothing else (`sql/ddl/05_security.sql`). The smoke test checks it can't write.
- **The simulator uses `sa`.** `apply_tick.sql` uses `BULK INSERT` from a file, which only `sysadmin` may do on SQL Server for Linux. The simulator plays the ERP, so it isn't part of the pipeline's security story. The extract never uses `sa`.
- **Connections as environment variables.** Passwords come from `.env` into `AIRFLOW_CONN_*` variables, so nothing secret is stored in Airflow's database. The key file is mounted read-only from outside the repo.
- **What it doesn't catch: hard deletes.** A row deleted with `DELETE` just stops showing up. The source only soft-deletes (`is_deleted`), so this is fine here. In a real system, a weekly task comparing key sets between source and raw would catch them.

## Files

| Path | What it is |
|---|---|
| `dags/wabash_source_to_bigquery.py` | The DAG |
| `dags/wabash_ingest/settings.py` | Table list, overlap, names; settings from environment variables |
| `dags/wabash_ingest/windows.py` | Window rules |
| `dags/wabash_ingest/source.py` | SQL Server to Parquet |
| `dags/wabash_ingest/warehouse.py` | BigQuery load jobs and watermark table |
| `dags/wabash_ingest/simulate.py` | Generator tick into SQL Server |
| `Dockerfile`, `requirements.txt` | Official Airflow image plus `pymssql` |
| `tests/` | pytest checks |
