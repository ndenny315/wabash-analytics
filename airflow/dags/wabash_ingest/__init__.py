"""Helpers for the wabash_source_to_bigquery DAG.

Kept apart from the DAG file so the logic can be unit-tested without Airflow:
    settings.py   tables and settings (from environment variables)
    windows.py    which modified_date window each run extracts
    source.py     read SQL Server, write Parquet
    warehouse.py  BigQuery: load jobs and the watermark control table
    simulate.py   play one day of source-system activity (generator tick)
"""
