"""Check that the planted patterns show up in the generated CSVs.

Usage (from the repo root):
    python generator/check_patterns.py                 # reads generator/output/backfill/
    python generator/check_patterns.py --out somewhere/

Pattern 1 (supplier defect rate climbs): prints, per quarter, the share of
receipts that failed or needed rework, and defective units per 1,000 received,
for the climbing supplier against all other suppliers combined. Duplicate
supplier rows (a planted data-quality problem) are folded back into the
original supplier using the answer key in config.py.
It exits with code 1 if the climb is not clearly visible.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import config as cfg


def read(out: Path, table: str, keep_deleted: bool = False) -> list[dict]:
    """Rows of one table. Soft-deleted rows are left out unless keep_deleted is set."""
    with open(out / f"{table}.csv", newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if keep_deleted or r["is_deleted"] != "1"]


def quarter(iso_date: str) -> str:
    y, m = int(iso_date[:4]), int(iso_date[5:7])
    return f"{y}-Q{(m - 1) // 3 + 1}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "output" / "backfill")
    args = ap.parse_args()

    # Answer key: fold duplicate supplier rows back into the original supplier.
    dup_to_orig = {(d[1], d[2]): d[0] for d in cfg.SUPPLIER_DUPLICATES}
    supplier_code = {r["supplier_id"]: dup_to_orig.get((r["supplier_code"], r["supplier_name"]),
                                                       r["supplier_code"])
                     # a soft-deleted duplicate supplier is still named on its old POs
                     for r in read(args.out, "supplier", keep_deleted=True)}
    po_supplier = {r["po_id"]: supplier_code[r["supplier_id"]] for r in read(args.out, "purchase_order")}
    line_supplier = {r["po_line_id"]: po_supplier[r["po_id"]] for r in read(args.out, "purchase_order_line")}
    receipts = {r["receipt_id"]: r for r in read(args.out, "receipt")}
    insp_receipt = {r["inspection_id"]: r["receipt_id"] for r in read(args.out, "inspection")}
    defective = defaultdict(int)
    for r in read(args.out, "inspection_defect"):
        defective[insp_receipt[r["inspection_id"]]] += int(r["qty_defective"])

    # stats[group][quarter] = [receipts, receipts_with_defects, units, defective_units]
    stats = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0, 0]))
    inspected = set(insp_receipt.values())
    for rid, r in receipts.items():
        if rid not in inspected:
            continue  # inspection still pending at the end of history
        group = "climbing" if line_supplier[r["po_line_id"]] == cfg.CLIMBING_SUPPLIER_CODE else "others"
        s = stats[group][quarter(r["received_date"])]
        s[0] += 1
        s[1] += defective[rid] > 0
        s[2] += float(r["qty_received"])
        s[3] += defective[rid]

    quarters = sorted(set(stats["climbing"]) | set(stats["others"]))
    print(f"Pattern 1: incoming defects, {cfg.CLIMBING_SUPPLIER_CODE} vs all other suppliers\n")
    print(f"{'quarter':<9}{'receipts':>9}{'% w/ defects':>14}{'def/1000':>10}   |"
          f"{'others rcpts':>13}{'% w/ defects':>14}{'def/1000':>10}")
    for q in quarters:
        c, o = stats["climbing"][q], stats["others"][q]
        def fmt(s):
            pct = 100 * s[1] / s[0] if s[0] else 0
            ppk = 1000 * s[3] / s[2] if s[2] else 0
            return f"{s[0]:>9}{pct:>13.1f}%{ppk:>10.1f}"
        print(f"{q:<9}{fmt(c)}   |  {fmt(o)}")

    def rate(group, qs):
        n = sum(stats[group][q][0] for q in qs)
        return sum(stats[group][q][1] for q in qs) / n if n else 0

    before = [q for q in quarters if q < quarter(cfg.CLIMB_START.isoformat())]
    after = [q for q in quarters if q > quarter(cfg.CLIMB_END.isoformat())]
    b, a, others = rate("climbing", before), rate("climbing", after), rate("others", quarters)
    print(f"\nShare of receipts with defects: before climb {b:.1%}, after climb {a:.1%}, "
          f"other suppliers overall {others:.1%}")
    ok = a > 3 * b and a > 3 * others
    print("PASS: the climb is clearly visible" if ok else "FAIL: the climb is not clear enough")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
