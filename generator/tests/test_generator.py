"""Rules a backfill must always follow (checked on a backfill through HISTORY_END).

Run from the repo root:  python -m pytest generator/tests
"""

import csv
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pytest

import config as cfg
import generate as gen

GENERATOR_DIR = Path(gen.__file__).parent
NOW = gen.end_of_day(cfg.HISTORY_END).strftime(gen.DT_FMT)


def run(out_dir: Path, seed: int = cfg.DEFAULT_SEED) -> Path:
    tables = gen.Generator(seed).snapshot(cfg.HISTORY_END)
    gen.validate(tables, cfg.HISTORY_END)
    gen.write(tables, out_dir)
    return out_dir


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> Path:
    return run(tmp_path_factory.mktemp("seed42"))


@pytest.fixture(scope="module")
def data(out) -> dict[str, list[dict]]:
    tables = {}
    for table in gen.LOAD_ORDER:
        with open(out / f"{table}.csv", newline="", encoding="utf-8") as f:
            tables[table] = list(csv.DictReader(f))
    return tables


def by_id(rows: list[dict], key: str) -> dict[str, dict]:
    return {r[key]: r for r in rows}


# ----------------------------------------------------------------- basics
def test_same_seed_gives_identical_files(out, tmp_path):
    again = run(tmp_path / "again")
    for table in gen.LOAD_ORDER:
        assert (out / f"{table}.csv").read_bytes() == (again / f"{table}.csv").read_bytes(), table


def test_columns_match_ddl_order(data):
    for table, rows in data.items():
        assert list(rows[0]) == gen.COLUMNS[table] + gen.AUDIT_COLUMNS, table


def test_primary_keys_are_gap_free_and_follow_created_date(data):
    for table, rows in data.items():
        ids = [int(r[gen.COLUMNS[table][0]]) for r in rows]
        assert ids == list(range(1, len(rows) + 1)), table
        created = [r["created_date"] for r in rows]
        assert created == sorted(created), f"{table} keys do not go up with created_date"


@pytest.mark.parametrize("child,col", list(gen.FOREIGN_KEYS))
def test_foreign_keys_point_at_real_rows(data, child, col):
    parent = gen.FOREIGN_KEYS[(child, col)]
    pk = gen.COLUMNS[parent][0]
    parents = {r[pk] for r in data[parent]}
    orphans = [r for r in data[child] if r[col] and r[col] not in parents]
    assert not orphans, f"{len(orphans)} {child}.{col} values have no {parent}"


# -------------------------------------------------------------- timestamps
def test_no_timestamp_after_run_now(data):
    for table, rows in data.items():
        late = [r for r in rows if r["created_date"] > NOW or r["modified_date"] > NOW]
        assert not late, f"{len(late)} {table} rows are stamped after {NOW}"


def test_modified_never_before_created(data):
    for table, rows in data.items():
        bad = [r for r in rows if r["modified_date"] < r["created_date"]]
        assert not bad, f"{len(bad)} {table} rows were modified before they were created"


def test_po_lines_created_after_their_header(data):
    pos = by_id(data["purchase_order"], "po_id")
    bad = [l for l in data["purchase_order_line"] if l["created_date"] < pos[l["po_id"]]["created_date"]]
    assert not bad, f"{len(bad)} PO lines were created before their PO"


def test_receipts_created_after_their_po_line(data):
    lines = by_id(data["purchase_order_line"], "po_line_id")
    bad = [r for r in data["receipt"] if r["created_date"] < lines[r["po_line_id"]]["created_date"]]
    assert not bad, f"{len(bad)} receipts were created before their PO line"


def test_inspections_after_their_receipt(data):
    receipts = by_id(data["receipt"], "receipt_id")
    for i in data["inspection"]:
        r = receipts[i["receipt_id"]]
        assert i["created_date"] >= r["created_date"], i
        assert i["inspection_date"][:10] >= r["received_date"], i


def test_defects_after_their_inspection(data):
    inspections = by_id(data["inspection"], "inspection_id")
    bad = [d for d in data["inspection_defect"]
           if d["created_date"] < inspections[d["inspection_id"]]["created_date"]]
    assert not bad, f"{len(bad)} defects were created before their inspection"


def test_closed_po_modified_at_its_last_receipt(data):
    # Closing is the only change a live PO gets, so its modified_date is its last receipt.
    line_po = {l["po_line_id"]: l["po_id"] for l in data["purchase_order_line"]}
    last = defaultdict(str)
    for r in data["receipt"]:
        po = line_po[r["po_line_id"]]
        last[po] = max(last[po], r["created_date"])
    closed = [p for p in data["purchase_order"] if p["status"] == "closed"]
    assert closed
    for p in closed:
        assert p["modified_date"] == max(p["created_date"], last[p["po_id"]]), p


# --------------------------------------------------------------- business rules
def test_every_inspection_targets_exactly_one_receipt(data):
    for i in data["inspection"]:
        assert i["inspection_type"] == "incoming"
        assert i["receipt_id"] and not i["serial_id"] and not i["lot_id"]


def test_at_most_one_inspection_per_receipt(data):
    counts = defaultdict(int)
    for i in data["inspection"]:
        counts[i["receipt_id"]] += 1
    assert max(counts.values()) == 1


def test_rejected_qty_matches_scrap_and_return_to_vendor(data):
    insp_receipt = {i["inspection_id"]: i["receipt_id"] for i in data["inspection"]}
    rejected = defaultdict(int)
    for d in data["inspection_defect"]:
        if d["disposition"] in ("scrap", "return_to_vendor"):
            rejected[insp_receipt[d["inspection_id"]]] += int(d["qty_defective"])
    for r in data["receipt"]:
        assert float(r["qty_rejected"]) == rejected[r["receipt_id"]], r
        assert float(r["qty_rejected"]) <= float(r["qty_received"]), r


def test_ddl_check_values(data):
    assert {w["wc_type"] for w in data["work_center"]} <= {"machining", "assembly", "test", "electronics", "repair"}
    assert {d["category"] for d in data["defect_code"]} <= {"dimensional", "material", "electrical", "cosmetic", "documentation"}
    assert {p["part_type"] for p in data["part"]} <= {"make", "buy"}
    assert {p["product_line"] for p in data["part"]} <= {"flight_control", "landing_gear", "repair"}
    assert {d["disposition"] for d in data["inspection_defect"]} <= {"scrap", "rework", "use_as_is", "return_to_vendor"}
    assert all(int(d["qty_defective"]) > 0 for d in data["inspection_defect"])


# --------------------------------------------------- planted pattern and dirty data
def test_planted_supplier_climb_is_visible(out):
    result = subprocess.run([sys.executable, str(GENERATOR_DIR / "check_patterns.py"), "--out", str(out)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_d1_site_part_number_formats(data):
    numbers = {p["part_number"] for p in data["part"]}
    assert "MCH-1001" in numbers and "MCH 1001" in numbers and "mch1001" in numbers


def test_d2_duplicate_suppliers_are_used(data):
    used = {p["supplier_id"] for p in data["purchase_order"]}
    for code, dup_code, dup_name, *_ in cfg.SUPPLIER_DUPLICATES:
        dup = [s for s in data["supplier"] if (s["supplier_code"], s["supplier_name"]) == (dup_code, dup_name)]
        assert len(dup) == 1 and dup[0]["supplier_id"] in used, dup_code


def test_d3_hamburg_dates_are_day_first(data):
    sites = {s["site_id"]: s["site_code"] for s in data["site"]}
    for p in data["purchase_order"]:
        fmt = "%d.%m.%Y" if sites[p["site_id"]] == "HAM" else "%m/%d/%Y"
        datetime.strptime(p["order_date"], fmt)


def test_d5_d6_dirty_inspections(data):
    results = {i["result"] for i in data["inspection"]}
    assert results - {"pass", "fail", "rework"}, "no nonstandard results"
    assert any(i["inspector_code"] == "" for i in data["inspection"]), "no null inspectors"


def test_d7_late_arriving_receipts(data):
    late = [r for r in data["receipt"]
            if (datetime.strptime(r["created_date"], gen.DT_FMT).date()
                - datetime.strptime(r["received_date"], "%Y-%m-%d").date()).days >= 10]
    assert late


# ------------------------------------------------------- changes over time
def test_error_pos_are_soft_deleted_with_their_lines_and_never_received(data):
    deleted_pos = {p["po_id"] for p in data["purchase_order"] if p["is_deleted"] == "1"}
    assert deleted_pos, "no soft-deleted POs"
    lines = [l for l in data["purchase_order_line"] if l["po_id"] in deleted_pos]
    assert lines and all(l["is_deleted"] == "1" for l in lines)
    received_lines = {r["po_line_id"] for r in data["receipt"]}
    assert not any(l["po_line_id"] in received_lines for l in lines)


def test_soft_deletes_are_changes_after_insert(data):
    for table, rows in data.items():
        for r in rows:
            if r["is_deleted"] == "1":
                assert r["modified_date"] > r["created_date"], (table, r)


def test_supplier_master_changes(data):
    by_code_name = {(s["supplier_code"], s["supplier_name"]): s for s in data["supplier"]}
    ridgeline = by_code_name[("SUP-1001", "Ridgeline Precision Machining")]
    assert ridgeline["qualification_status"] == "probation"
    assert by_code_name[("RIDG-01", "RIDGELINE PRECISION MACH.")]["qualification_status"] == "approved"
    assert sum(s["modified_date"] > s["created_date"] for s in data["supplier"]) >= 3


def test_retired_duplicate_supplier_is_deleted_and_no_longer_used(data):
    sites = {s["site_id"]: s["site_code"] for s in data["site"]}
    for code, dup_code, dup_name, site_code, start, retired in cfg.SUPPLIER_DUPLICATES:
        if not retired:
            continue
        dup = next(s for s in data["supplier"] if (s["supplier_code"], s["supplier_name"]) == (dup_code, dup_name))
        assert dup["is_deleted"] == "1"
        fmt = "%m/%d/%Y" if site_code != "HAM" else "%d.%m.%Y"
        for p in data["purchase_order"]:
            if p["supplier_id"] == dup["supplier_id"]:
                assert sites[p["site_id"]] == site_code
                assert start <= datetime.strptime(p["order_date"], fmt).date() < retired
