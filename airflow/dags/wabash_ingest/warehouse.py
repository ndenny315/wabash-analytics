"""BigQuery side: load jobs into raw, and the watermark control table in ops.

raw.<table>
    One row per source row version per daily extract. Append-only across days,
    partitioned by _run_date (the day the run covers). A run replaces only its
    own day's partition, so re-running a day never duplicates or loses data.

ops.extract_watermark
    One row per table per run day: the window extracted, row count, highest
    modified_date seen, the Parquet file and the load job. The next run reads
    the latest earlier window_end from here to start its own window.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from google.api_core.exceptions import NotFound
from google.cloud import bigquery

DT_FMT = "%Y-%m-%d %H:%M:%S.%f"


def watermark_ddl(project: str, dataset: str, table: str) -> str:
    return f"""
    CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{table}` (
        table_name         STRING   NOT NULL OPTIONS (description = 'Source table, e.g. receipt'),
        run_date           DATE     NOT NULL OPTIONS (description = 'Day the run covers (UTC); also raw._run_date'),
        window_start       DATETIME          OPTIONS (description = 'Inclusive lower modified_date bound; NULL = full load'),
        window_end         DATETIME NOT NULL OPTIONS (description = 'Exclusive upper modified_date bound (end of run_date)'),
        row_count          INT64             OPTIONS (description = 'Rows extracted and loaded'),
        max_modified_date  DATETIME          OPTIONS (description = 'Highest modified_date in the extract; NULL if no rows'),
        gcs_uri            STRING            OPTIONS (description = 'Parquet file that was loaded'),
        load_job_id        STRING            OPTIONS (description = 'BigQuery load job id'),
        extracted_at       TIMESTAMP         OPTIONS (description = 'When the extract ran'),
        recorded_at        TIMESTAMP         OPTIONS (description = 'When this row was written')
    )
    OPTIONS (description = 'Extract watermarks: one row per source table per run day. Written by the Airflow DAG wabash_source_to_bigquery.')
    """


def ensure_watermark_table(client: bigquery.Client, project: str, dataset: str, table: str) -> None:
    client.query(watermark_ddl(project, dataset, table)).result()


def previous_window_end(
    client: bigquery.Client, project: str, dataset: str, table: str, source_table: str, run_date: date
) -> datetime | None:
    """Latest window_end loaded for `source_table` by a run for an earlier day."""
    job = client.query(
        f"""
        SELECT MAX(window_end) AS window_end
        FROM `{project}.{dataset}.{table}`
        WHERE table_name = @table_name AND run_date < @run_date
        """,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("table_name", "STRING", source_table),
                bigquery.ScalarQueryParameter("run_date", "DATE", run_date),
            ]
        ),
    )
    rows = list(job.result())
    return rows[0]["window_end"] if rows else None


def table_exists(client: bigquery.Client, table_id: str) -> bool:
    try:
        client.get_table(table_id)
        return True
    except NotFound:
        return False


def load_job_config(table_already_exists: bool) -> tuple[bigquery.LoadJobConfig, bool]:
    """Returns the load config and whether to target the day's partition.

    Table exists: load into table$YYYYMMDD with WRITE_TRUNCATE, which swaps out
    just that day's partition in one atomic job. New columns in the source are
    added to the table (ALLOW_FIELD_ADDITION).

    First load of a table: let the load job create it from the Parquet schema,
    partitioned by _run_date. Letting the file define the table means the column
    types are exactly what BigQuery makes of the Parquet types, with no second
    copy of the schema to keep in sync.
    """
    cfg = bigquery.LoadJobConfig(source_format=bigquery.SourceFormat.PARQUET)
    if table_already_exists:
        cfg.write_disposition = bigquery.WriteDisposition.WRITE_TRUNCATE
        cfg.create_disposition = bigquery.CreateDisposition.CREATE_NEVER
        cfg.schema_update_options = [bigquery.SchemaUpdateOption.ALLOW_FIELD_ADDITION]
        return cfg, True
    cfg.write_disposition = bigquery.WriteDisposition.WRITE_APPEND
    cfg.create_disposition = bigquery.CreateDisposition.CREATE_IF_NEEDED
    cfg.time_partitioning = bigquery.TimePartitioning(type_=bigquery.TimePartitioningType.DAY, field="_run_date")
    return cfg, False


def load_parquet(
    client: bigquery.Client, project: str, dataset: str, table: str, run_date: date, uri: str, location: str
) -> dict:
    table_id = f"{project}.{dataset}.{table}"
    cfg, use_partition = load_job_config(table_exists(client, table_id))
    destination = f"{table_id}${run_date:%Y%m%d}" if use_partition else table_id
    job = client.load_table_from_uri(uri, destination, job_config=cfg, location=location)
    job.result()  # waits; raises if the load failed
    return {"load_job_id": job.job_id, "output_rows": job.output_rows or 0, "destination": destination}


def clear_partition(client: bigquery.Client, project: str, dataset: str, table: str, run_date: date) -> bool:
    """Empty a day's partition when the day had no changes, so a re-run that
    finds nothing leaves nothing behind. Deleting one partition is free and
    atomic. Returns False if the table doesn't exist yet."""
    table_id = f"{project}.{dataset}.{table}"
    if not table_exists(client, table_id):
        return False
    client.delete_table(f"{table_id}${run_date:%Y%m%d}", not_found_ok=True)
    return True


def merge_watermarks_sql(project: str, dataset: str, table: str) -> str:
    return f"""
    MERGE `{project}.{dataset}.{table}` AS t
    USING (
        SELECT
            JSON_VALUE(r, '$.table_name')                            AS table_name,
            CAST(JSON_VALUE(r, '$.run_date') AS DATE)                AS run_date,
            CAST(JSON_VALUE(r, '$.window_start') AS DATETIME)        AS window_start,
            CAST(JSON_VALUE(r, '$.window_end') AS DATETIME)          AS window_end,
            CAST(JSON_VALUE(r, '$.row_count') AS INT64)              AS row_count,
            CAST(JSON_VALUE(r, '$.max_modified_date') AS DATETIME)   AS max_modified_date,
            JSON_VALUE(r, '$.gcs_uri')                               AS gcs_uri,
            JSON_VALUE(r, '$.load_job_id')                           AS load_job_id,
            CAST(JSON_VALUE(r, '$.extracted_at') AS TIMESTAMP)       AS extracted_at
        FROM UNNEST(JSON_QUERY_ARRAY(@rows)) AS r
    ) AS s
    ON t.table_name = s.table_name AND t.run_date = s.run_date
    WHEN MATCHED THEN UPDATE SET
        window_start = s.window_start, window_end = s.window_end, row_count = s.row_count,
        max_modified_date = s.max_modified_date, gcs_uri = s.gcs_uri, load_job_id = s.load_job_id,
        extracted_at = s.extracted_at, recorded_at = CURRENT_TIMESTAMP()
    WHEN NOT MATCHED THEN INSERT
        (table_name, run_date, window_start, window_end, row_count, max_modified_date,
         gcs_uri, load_job_id, extracted_at, recorded_at)
    VALUES
        (s.table_name, s.run_date, s.window_start, s.window_end, s.row_count, s.max_modified_date,
         s.gcs_uri, s.load_job_id, s.extracted_at, CURRENT_TIMESTAMP())
    """


def _fmt(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.strftime(DT_FMT) if v.tzinfo is None else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def watermark_rows_json(results: list[dict]) -> str:
    keys = ["table_name", "run_date", "window_start", "window_end", "row_count",
            "max_modified_date", "gcs_uri", "load_job_id", "extracted_at"]
    return json.dumps([{k: _fmt(r.get(k)) for k in keys} for r in results])


def record_watermarks(client: bigquery.Client, project: str, dataset: str, table: str, results: list[dict]) -> None:
    """One MERGE for all tables of a run. A single statement avoids concurrent
    DML on the same small table, which BigQuery can reject."""
    client.query(
        merge_watermarks_sql(project, dataset, table),
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("rows", "STRING", watermark_rows_json(results))]
        ),
    ).result()
