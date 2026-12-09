"""Read one table's changed rows from SQL Server and write them to a Parquet file.

Raw keeps the source values exactly as they are, dirty data included: no
trimming, no case changes, no date parsing. purchase_order.order_date stays
text, inspection.result keeps 'PASSED' and 'P'. Cleaning is dbt's job.

The Parquet schema is built from the table's own column types
(INFORMATION_SCHEMA.COLUMNS), so a new source column flows through without a
code change. Every column is written as nullable, because raw should accept
whatever the source sends rather than fail a load.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from wabash_ingest.windows import Window

FETCH_BATCH = 10_000


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    precision: int | None = None
    scale: int | None = None


def arrow_type(col: Column) -> pa.DataType:
    """Map a SQL Server column type to an Arrow (and so Parquet) type."""
    t = col.data_type.lower()
    if t in ("int", "smallint", "tinyint", "bigint"):
        return pa.int64()
    if t == "bit":
        return pa.bool_()
    if t in ("decimal", "numeric", "money", "smallmoney"):
        return pa.decimal128(col.precision or 18, col.scale or 0)
    if t in ("float", "real"):
        return pa.float64()
    if t == "date":
        return pa.date32()
    if t in ("datetime2", "datetime", "smalldatetime"):
        # Naive (no time zone), like the source. Audit columns hold UTC; event
        # columns such as inspection_date hold site-local time. dbt sorts that out.
        return pa.timestamp("us")
    # varchar, nvarchar, char, nchar, and anything unexpected: keep as text.
    return pa.string()


def read_columns(conn, table: str) -> list[Column]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT COLUMN_NAME, DATA_TYPE, NUMERIC_PRECISION, NUMERIC_SCALE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        ORDER BY ORDINAL_POSITION
        """,
        (table,),
    )
    cols = [Column(r[0], r[1], r[2], r[3]) for r in cur.fetchall()]
    if not cols:
        raise ValueError(f"dbo.{table} not found, or the extract login can't see it")
    if "modified_date" not in {c.name for c in cols}:
        raise ValueError(f"dbo.{table} has no modified_date column to use as a watermark")
    return cols


def build_query(table: str, cols: list[Column], window: Window) -> tuple[str, tuple]:
    """SELECT for one window. Table and column names come from the catalog and
    the fixed table list, never from user input; values are parameters."""
    select = ", ".join(f"[{c.name}]" for c in cols)
    sql = f"SELECT {select} FROM dbo.[{table}] WHERE modified_date < %s"
    params: tuple = (window.upper,)
    if window.lower is not None:
        sql += " AND modified_date >= %s"
        params = (window.upper, window.lower)
    return sql, params


def arrow_schema(cols: list[Column]) -> pa.Schema:
    fields = [pa.field(c.name, arrow_type(c), nullable=True) for c in cols]
    fields.append(pa.field("_extracted_at", pa.timestamp("us", tz="UTC"), nullable=True))
    fields.append(pa.field("_run_date", pa.date32(), nullable=True))
    return pa.schema(fields)


def extract_to_parquet(
    conn, table: str, window: Window, run_date: date, extracted_at: datetime, path: Path
) -> dict:
    """Write the window's rows to `path`. Returns the row count and the highest
    modified_date seen (None if no rows)."""
    cols = read_columns(conn, table)
    schema = arrow_schema(cols)
    sql, params = build_query(table, cols, window)

    cur = conn.cursor()
    cur.execute(sql, params)
    mod_idx = [c.name for c in cols].index("modified_date")
    rows = 0
    max_modified = None
    path.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(str(path), schema, compression="snappy") as writer:
        while True:
            batch = cur.fetchmany(FETCH_BATCH)
            if not batch:
                break
            columns = list(zip(*batch))
            arrays = [pa.array(list(values), type=schema.field(i).type) for i, values in enumerate(columns)]
            arrays.append(pa.array([extracted_at] * len(batch), type=schema.field("_extracted_at").type))
            arrays.append(pa.array([run_date] * len(batch), type=pa.date32()))
            writer.write_table(pa.Table.from_arrays(arrays, schema=schema))
            rows += len(batch)
            batch_max = max(r[mod_idx] for r in batch)
            max_modified = batch_max if max_modified is None else max(max_modified, batch_max)
    return {"rows": rows, "max_modified_date": max_modified}
