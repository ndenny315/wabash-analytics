from datetime import date, datetime, timezone
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from wabash_ingest.source import Column, arrow_type, build_query, extract_to_parquet
from wabash_ingest.windows import Window

COLS = [
    ("receipt_id", "int", 10, 0),
    ("received_date", "date", None, None),
    ("qty_received", "decimal", 12, 2),
    ("supplier_lot_number", "varchar", None, None),
    ("created_date", "datetime2", None, None),
    ("modified_date", "datetime2", None, None),
    ("is_deleted", "bit", None, None),
]
ROWS = [
    (1, date(2026, 10, 1), Decimal("56.00"), " lot-a ", datetime(2026, 10, 1, 9), datetime(2026, 10, 1, 9), False),
    (2, date(2026, 9, 20), Decimal("3.50"), None, datetime(2026, 10, 1, 10), datetime(2026, 10, 1, 22, 5), True),
]


class FakeCursor:
    def __init__(self, db):
        self.db, self.rows = db, []

    def execute(self, sql, params=()):
        self.db.queries.append((sql, params))
        self.rows = list(COLS) if "INFORMATION_SCHEMA" in sql else list(ROWS)

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows

    def fetchmany(self, n):
        rows, self.rows = self.rows[:n], self.rows[n:]
        return rows


class FakeConn:
    def __init__(self):
        self.queries = []

    def cursor(self):
        return FakeCursor(self)


def test_type_mapping():
    assert arrow_type(Column("a", "int")) == pa.int64()
    assert arrow_type(Column("a", "bit")) == pa.bool_()
    assert arrow_type(Column("a", "decimal", 14, 4)) == pa.decimal128(14, 4)
    assert arrow_type(Column("a", "date")) == pa.date32()
    assert arrow_type(Column("a", "datetime2")) == pa.timestamp("us")
    assert arrow_type(Column("a", "varchar")) == pa.string()
    assert arrow_type(Column("a", "char")) == pa.string()


def test_query_uses_parameters_and_both_bounds():
    cols = [Column("receipt_id", "int"), Column("modified_date", "datetime2")]
    sql, params = build_query("receipt", cols, Window(datetime(2026, 10, 1, 23), datetime(2026, 10, 3)))
    assert sql == ("SELECT [receipt_id], [modified_date] FROM dbo.[receipt] "
                   "WHERE modified_date < %s AND modified_date >= %s")
    assert params == (datetime(2026, 10, 3), datetime(2026, 10, 1, 23))


def test_full_load_has_no_lower_bound():
    cols = [Column("modified_date", "datetime2")]
    sql, params = build_query("site", cols, Window(None, datetime(2026, 10, 2)))
    assert ">=" not in sql and params == (datetime(2026, 10, 2),)


def test_parquet_keeps_values_exactly(tmp_path):
    path = tmp_path / "receipt.parquet"
    extracted_at = datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc)
    out = extract_to_parquet(FakeConn(), "receipt", Window(None, datetime(2026, 10, 2)),
                             date(2026, 10, 1), extracted_at, path)
    assert out == {"rows": 2, "max_modified_date": datetime(2026, 10, 1, 22, 5)}
    t = pq.read_table(path)
    assert t.column_names[-2:] == ["_extracted_at", "_run_date"]
    rows = t.to_pylist()
    assert rows[0]["supplier_lot_number"] == " lot-a "  # untouched, spaces and all
    assert rows[1]["supplier_lot_number"] is None
    assert rows[1]["qty_received"] == Decimal("3.50")
    assert rows[1]["is_deleted"] is True
    assert rows[0]["_run_date"] == date(2026, 10, 1)
    assert all(f.nullable for f in t.schema)
