import json
from datetime import datetime

from google.cloud import bigquery

from wabash_ingest.simulate import split_batches
from wabash_ingest.warehouse import load_job_config, watermark_rows_json


def test_existing_table_replaces_one_partition():
    cfg, use_partition = load_job_config(True)
    assert use_partition
    assert cfg.write_disposition == bigquery.WriteDisposition.WRITE_TRUNCATE
    assert cfg.schema_update_options == [bigquery.SchemaUpdateOption.ALLOW_FIELD_ADDITION]


def test_first_load_creates_a_partitioned_table():
    cfg, use_partition = load_job_config(False)
    assert not use_partition
    assert cfg.create_disposition == bigquery.CreateDisposition.CREATE_IF_NEEDED
    assert cfg.time_partitioning.field == "_run_date"


def test_watermark_json_formats_datetimes_for_bigquery():
    rows = json.loads(watermark_rows_json([{
        "table_name": "receipt", "run_date": "2026-10-02", "window_start": datetime(2026, 10, 1, 23),
        "window_end": datetime(2026, 10, 3), "row_count": 5, "max_modified_date": None,
    }]))
    assert rows[0]["window_start"] == "2026-10-01 23:00:00.000000"
    assert rows[0]["max_modified_date"] is None
    assert rows[0]["gcs_uri"] is None


def test_split_batches_on_go_lines_only():
    script = "USE x;\nGO\nSELECT 'GO' AS go_col;\n  go  \nPRINT 1\n"
    assert split_batches(script) == ["USE x;", "SELECT 'GO' AS go_col;", "PRINT 1"]
