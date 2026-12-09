# CLAUDE.md — wabash-analytics

End-to-end analytics engineering portfolio project for **Wabash Dynamics**, a fictional aerospace actuation manufacturer with four sites (Chicago, Wichita, Queretaro, Hamburg). All data is synthetic.

Pipeline: Python generator → SQL Server (Docker) → Airflow → BigQuery (raw) → dbt (staging → intermediate → marts) → Power BI.

This is a portfolio project. I need to be able to explain every design decision in an interview, so **explain non-obvious choices, and ask before making modeling decisions** (grain, keys, metric definitions). Don't decide those silently.

## Current status

- Done: source ERD (`docs/source_erd.md`, v0.2), Docker Compose for SQL Server, Tier 1 DDL for reference, procurement and quality tables, update triggers, smoke test.
- Tables built so far: `site`, `work_center`, `supplier`, `defect_code`, `part`, `purchase_order`, `purchase_order_line`, `receipt`, `inspection`, `inspection_defect`.
- First vertical slice: `supplier` → `receipt` → `inspection` → `inspection_defect`, carried all the way to a dashboard before adding Tier 2.
- Generator done: backfill plus daily tick mode (`generator/`, PR 1 and PR 2).
- Airflow ingest: DAG `wabash_source_to_bigquery` in `airflow/` copies the slice to BigQuery `raw` daily (see `airflow/README.md`).
- Next up: dbt (`dbt/`).
- Empty placeholders so far: `dbt/`, `powerbi/`, `source_db/`.

## Environment

- Windows, PowerShell. Write commands and scripts for PowerShell, not bash.
- SQL Server 2022 Developer in Docker, container `wabash-sqlserver`, port 1433, database `wabash_source`.
- `./sql` is mounted read-only inside the container at `/sql`.
- Airflow 3.4 in the same Docker Compose file (LocalExecutor, own Postgres). UI at http://localhost:8080, local only, no login.
- GCP project `wabash-analytics`: BigQuery datasets `raw` (append-only copies) and `ops` (`extract_watermark`), GCS landing bucket in `.env` (`WABASH_GCS_BUCKET`). The pipeline signs in as service account `wabash-pipeline`; its key file lives outside the repo (`GCP_KEY_FILE` in `.env`).
- The SA password lives in `.env` (`MSSQL_SA_PASSWORD`). `.env` is gitignored. Never print its contents, commit it, or hardcode the password anywhere. New secrets go in `.env`, with a placeholder added to `.env.example`.

## Commands

```powershell
docker compose up -d --build                                      # start SQL Server and Airflow
docker compose up -d sqlserver                                    # start only SQL Server
powershell -ExecutionPolicy Bypass -File .\scripts\run_ddl.ps1    # rebuild wabash_source + run smoke test
docker logs wabash-sqlserver                                      # if SQL Server won't start
```

`run_ddl.ps1` runs the DDL files in order, then `sql/tests/smoke_test.sql`. After any DDL change, run it and confirm every smoke-test line says PASS.

## Repo layout

```
sql/ddl/00_create_database.sql   DESTRUCTIVE: drops and recreates wabash_source
sql/ddl/01_reference.sql         site, work_center, supplier, defect_code, part
sql/ddl/02_procurement.sql       purchase_order, purchase_order_line, receipt
sql/ddl/03_quality.sql           inspection, inspection_defect
sql/ddl/04_triggers.sql          modified_date triggers (generated for every table)
sql/ddl/05_security.sql          read-only login wabash_extract for the Airflow extract
sql/tests/smoke_test.sql         constraint + trigger checks, all rolled back
scripts/run_ddl.ps1              rebuild script
docs/source_erd.md               source design: entities, ERD, decisions, KPIs, planted patterns
airflow/                         Airflow image, DAG, ingest helpers, tests, README
```

New DDL files keep the numbered prefix and must be added to the `$files` list in `run_ddl.ps1`. Triggers (`04_triggers.sql`) must run after all tables exist, so new table files go before it (renumber if needed). `05_security.sql` grants `SELECT` on the whole `dbo` schema, so new tables need no extra grant. New tables also go in `TABLES` in `airflow/dags/wabash_ingest/settings.py`.

## Source database conventions

- `snake_case`, singular table names, surrogate `INT IDENTITY` PK named `<table>_id`.
- Constraint names: `pk_<table>`, `fk_<table>_<ref>`, `uq_<table>_<cols>`, `ck_<table>_<col>`, `ix_<table>_<col>`.
- Every table has `created_date` and `modified_date` (`DATETIME2`, default `SYSUTCDATETIME()`) and `is_deleted BIT`.
- `modified_date` is the Airflow incremental watermark. The trigger bumps it on UPDATE **unless the UPDATE sets `modified_date` itself**, so the generator can backdate rows on purpose. Index `modified_date` on transactional tables.
- Business keys (`part_number`, `po_number`, ...) are separate from surrogate keys.
- Money is stored in local currency (USD / MXN / EUR) with a `currency_code`. Conversion happens in dbt via `fx_rate`, never in the source.
- Enum-style values are lowercase snake_case (`flight_control`, `use_as_is`, `return_to_vendor`).
- Use the `dbo` schema and put `GO` between batches.

## Intentional data-quality problems — do NOT "fix" these in the source

Columns commented `-- DQ:` are loose on purpose so the generator can inject dirty data, and dbt staging cleans them up. Don't add unique keys, CHECK constraints or type changes to them:

- `part.part_number`: not unique, no format check (`ACT-1001`, `act1001`, `ACT 1001`)
- `supplier.supplier_code` / `supplier_name`: not unique (duplicate suppliers)
- `purchase_order.order_date`: stored as text (Hamburg `DD.MM.YYYY`, others `MM/DD/YYYY`)
- `inspection.result`: unconstrained (`PASSED`, `P`, ...); `inspection.inspector_code`: nullable
- Late-arriving rows: event date well before `created_date`

The full list is in `docs/source_erd.md`, section 5. Log each planted pattern and DQ issue in `docs/planted_patterns.md` as it gets implemented.

`inspection.serial_id` and `lot_id` don't have FKs yet. Add them with the `ALTER TABLE` block at the bottom of `03_quality.sql` once `serial_number` and `production_lot` exist. The exactly-one-target CHECK constraint stays.

## Decisions already made

- Repair work stays in `repair_order`; `work_order` is production only.
- `is_deleted` soft-delete flag on Tier 1 tables, for testing delete handling in incremental loads.
- Data volume: 3 years of history, about 5,000–8,000 serial numbers per year across sites (keeps BigQuery in the free tier).
- One physical database; each site behaves like its own system (ID ranges, formats).
- Still open: the on-time delivery definition (full quantity by promised date vs. any shipment on time). Ask me before implementing.

## Git workflow

- One branch per piece of work. Don't commit to `main` directly.
- Small, focused commits with clear messages. Show me the diff before committing; don't push unless I ask.
- Never commit `.env`, credentials, `profiles.yml` with secrets, or generated data files.
