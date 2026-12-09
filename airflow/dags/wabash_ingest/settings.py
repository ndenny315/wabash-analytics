"""Settings for the ingest DAG.

Everything that differs between machines comes from environment variables,
which docker-compose.yml fills in from .env. Nothing secret lives here.
"""

from __future__ import annotations

import os
from datetime import timedelta

# Source tables to copy, in the order the DAG lists them. Order doesn't matter
# for loading: raw is append-only and has no foreign keys.
TABLES = [
    "site",
    "work_center",
    "supplier",
    "defect_code",
    "part",
    "purchase_order",
    "purchase_order_line",
    "receipt",
    "inspection",
    "inspection_defect",
]

# Each run re-reads this much time before the previous run's window end.
# modified_date is stamped when a statement runs, not when its transaction
# commits, so a slow transaction can commit a row whose modified_date is already
# behind the last window end. The overlap catches those rows. The cost is a few
# duplicate rows in raw, which dbt removes by keeping the newest version per key.
OVERLAP = timedelta(hours=1)

# Airflow connection ids (defined as AIRFLOW_CONN_* variables in docker-compose.yml).
SOURCE_CONN_ID = "wabash_source"        # read-only login wabash_extract
SIMULATOR_CONN_ID = "wabash_simulator"  # sa: plays the ERP's own nightly batch
GCP_CONN_ID = "google_cloud_default"

GCP_PROJECT = os.environ.get("GCP_PROJECT_ID", "wabash-analytics")
GCS_BUCKET = os.environ.get("WABASH_GCS_BUCKET", "")
GCS_PREFIX = "wabash_source"            # gs://<bucket>/wabash_source/<table>/run_date=YYYY-MM-DD/
BQ_LOCATION = os.environ.get("BQ_LOCATION", "US")
RAW_DATASET = "raw"
OPS_DATASET = "ops"
WATERMARK_TABLE = "extract_watermark"

# Run the generator tick for each day before extracting it (see simulate.py).
SIMULATE_SOURCE = os.environ.get("WABASH_SIMULATE_SOURCE", "true").strip().lower() in ("1", "true", "yes")
GENERATOR_SEED = int(os.environ.get("WABASH_GENERATOR_SEED", "42"))
GENERATOR_DIR = "/opt/wabash/generator"
APPLY_TICK_SQL = "/opt/wabash/sql/load/apply_tick.sql"
TICK_EXCHANGE_DIR = "/opt/wabash/tick"  # shared volume; SQL Server sees it as /tmp/wabash_tick
