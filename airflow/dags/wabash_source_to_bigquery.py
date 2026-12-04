"""
### wabash_source_to_bigquery

Copies the `wabash_source` SQL Server tables into BigQuery `raw`, one day at a time.

For each day D (UTC), one run does:

1. **simulate_source_day**: plays day D's source activity (generator tick) into
   SQL Server. Stands in for the ERP. Turn off with `WABASH_SIMULATE_SOURCE=false`.
2. **prepare_control_table**: makes sure `ops.extract_watermark` exists.
3. **extract_table** (one per table): reads rows whose `modified_date` falls in
   the run's window, writes Parquet to GCS.
4. **load_table** (one per table): BigQuery load job into `raw.<table>`,
   replacing only partition `_run_date = D`.
5. **record_watermarks**: one MERGE into `ops.extract_watermark`.

Re-running a day gives the same window and replaces the same partition, so
retries, clears and backfills are safe. See `airflow/README.md`.
"""

from __future__ import annotations

import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pendulum
import pymssql
from airflow.sdk import BaseHook, dag, get_current_context, task
from airflow.timetables.interval import CronDataIntervalTimetable

from wabash_ingest import settings as s
from wabash_ingest.windows import extract_window


def _naive_utc(dt) -> datetime:
    """Airflow's interval bounds are aware datetimes; the source stores naive UTC."""
    return datetime.fromtimestamp(dt.timestamp(), tz=timezone.utc).replace(tzinfo=None)


def _run_bounds() -> tuple[date, datetime]:
    ctx = get_current_context()
    start, end = ctx["data_interval_start"], ctx["data_interval_end"]
    return _naive_utc(start).date(), _naive_utc(end)


def _mssql_connect(conn_id: str, autocommit: bool = False):
    c = BaseHook.get_connection(conn_id)
    return pymssql.connect(
        server=c.host, port=str(c.port or 1433), user=c.login, password=c.password,
        database=c.schema or "wabash_source", tds_version="7.4", autocommit=autocommit,
    )


def _bq_client():
    from airflow.providers.google.cloud.hooks.bigquery import BigQueryHook

    hook = BigQueryHook(gcp_conn_id=s.GCP_CONN_ID, location=s.BQ_LOCATION)
    return hook.get_client(project_id=s.GCP_PROJECT, location=s.BQ_LOCATION)


@dag(
    dag_id="wabash_source_to_bigquery",
    # Data interval = one UTC day [D 00:00, D+1 00:00). The run for D starts
    # right after D ends. Airflow 3's plain "@daily" has no interval, so the
    # interval timetable is named explicitly.
    schedule=CronDataIntervalTimetable("0 0 * * *", timezone="UTC"),
    # The SQL Server backfill runs through 2026-09-30, so the first run is
    # 2026-10-01. With no watermark yet, that run extracts everything.
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=True,
    max_active_runs=1,  # days run in order, so the simulated source changes in order
    default_args={"retries": 2, "retry_delay": timedelta(minutes=1)},
    tags=["wabash", "ingest"],
    doc_md=__doc__,
)
def wabash_source_to_bigquery():
    @task(depends_on_past=True)
    def simulate_source_day() -> str:
        if not s.SIMULATE_SOURCE:
            return "skipped: WABASH_SIMULATE_SOURCE is off"
        from wabash_ingest.simulate import simulate_day

        run_date, _ = _run_bounds()
        conn = _mssql_connect(s.SIMULATOR_CONN_ID, autocommit=True)
        try:
            summary = simulate_day(
                conn, run_date, generator_dir=s.GENERATOR_DIR, seed=s.GENERATOR_SEED,
                sql_path=s.APPLY_TICK_SQL, exchange_dir=s.TICK_EXCHANGE_DIR,
            )
        finally:
            conn.close()
        for row in summary:
            print("applied", *row)
        return f"applied tick {run_date}: {sum(r[2] for r in summary)} rows"

    @task
    def prepare_control_table() -> None:
        from wabash_ingest.warehouse import ensure_watermark_table

        ensure_watermark_table(_bq_client(), s.GCP_PROJECT, s.OPS_DATASET, s.WATERMARK_TABLE)

    @task(map_index_template="{{ source_table }}", max_active_tis_per_dagrun=4)
    def extract_table(table: str) -> dict:
        from airflow.providers.google.cloud.hooks.gcs import GCSHook
        from wabash_ingest.source import extract_to_parquet
        from wabash_ingest.warehouse import previous_window_end

        get_current_context()["source_table"] = table
        if not s.GCS_BUCKET:
            raise ValueError("WABASH_GCS_BUCKET is not set in .env")
        run_date, run_end = _run_bounds()

        prev_end = previous_window_end(
            _bq_client(), s.GCP_PROJECT, s.OPS_DATASET, s.WATERMARK_TABLE, table, run_date
        )
        window = extract_window(prev_end, run_end, s.OVERLAP)
        print(f"{table}: {window.describe()}")

        extracted_at = datetime.now(timezone.utc)
        object_name = f"{s.GCS_PREFIX}/{table}/run_date={run_date.isoformat()}/{table}.parquet"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{table}.parquet"
            conn = _mssql_connect(s.SOURCE_CONN_ID)
            try:
                result = extract_to_parquet(conn, table, window, run_date, extracted_at, path)
            finally:
                conn.close()
            if result["rows"]:
                # Same object name on a re-run, so the file is overwritten, not duplicated.
                GCSHook(gcp_conn_id=s.GCP_CONN_ID).upload(s.GCS_BUCKET, object_name, filename=str(path))
        print(f"{table}: {result['rows']} rows")

        def iso(v):
            return v.isoformat(sep=" ") if v else None

        return {
            "table_name": table,
            "run_date": run_date.isoformat(),
            "window_start": iso(window.lower),
            "window_end": iso(window.upper),
            "row_count": result["rows"],
            "max_modified_date": iso(result["max_modified_date"]),
            "gcs_uri": f"gs://{s.GCS_BUCKET}/{object_name}" if result["rows"] else None,
            "extracted_at": extracted_at.isoformat(),
        }

    @task(map_index_template="{{ source_table }}", max_active_tis_per_dagrun=4)
    def load_table(extract: dict) -> dict:
        from wabash_ingest.warehouse import clear_partition, load_parquet

        table = extract["table_name"]
        get_current_context()["source_table"] = table
        run_date = date.fromisoformat(extract["run_date"])
        client = _bq_client()
        if extract["row_count"] == 0:
            cleared = clear_partition(client, s.GCP_PROJECT, s.RAW_DATASET, table, run_date)
            print(f"{table}: no changes; partition {'cleared' if cleared else 'n/a (no table yet)'}")
            return {**extract, "load_job_id": None}
        out = load_parquet(
            client, s.GCP_PROJECT, s.RAW_DATASET, table, run_date, extract["gcs_uri"], s.BQ_LOCATION
        )
        if out["output_rows"] != extract["row_count"]:
            raise ValueError(f"{table}: extracted {extract['row_count']} rows but loaded {out['output_rows']}")
        print(f"{table}: loaded {out['output_rows']} rows into {out['destination']} (job {out['load_job_id']})")
        return {**extract, "load_job_id": out["load_job_id"]}

    @task
    def record_watermarks(loads: list[dict]) -> None:
        from wabash_ingest.warehouse import record_watermarks as merge

        loads = list(loads)
        merge(_bq_client(), s.GCP_PROJECT, s.OPS_DATASET, s.WATERMARK_TABLE, loads)
        print(f"recorded {len(loads)} watermarks")

    extracts = extract_table.expand(table=s.TABLES)
    [simulate_source_day(), prepare_control_table()] >> extracts
    record_watermarks(load_table.expand(extract=extracts))


wabash_source_to_bigquery()
