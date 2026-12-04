"""Generate the first-slice source data for wabash_source as CSV files.

Slice tables: site, work_center, supplier, defect_code, part,
purchase_order, purchase_order_line, receipt, inspection, inspection_defect.

Usage (from the repo root):
    python generator/generate.py                    # seed 42, writes generator/output/
    python generator/generate.py --seed 7 --out somewhere/

Only the standard library is used, so no install is needed to generate.
Every column of every CSV matches the DDL in sql/ddl/, including the
surrogate keys and audit columns, so the loader can insert them as-is.
The same seed always produces identical files.
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import string
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import config as cfg

DT_FMT = "%Y-%m-%d %H:%M:%S"

# The moment the extract is taken. No created_date or modified_date may be later
# than this: anything that would happen after it has not happened yet.
RUN_NOW = datetime.combine(cfg.END_DATE, time(23, 59, 59))

# Column order for each table, matching sql/ddl/.
COLUMNS = {
    "site": ["site_id", "site_code", "site_name", "city", "country", "currency_code", "timezone"],
    "work_center": ["work_center_id", "site_id", "wc_code", "wc_name", "wc_type", "rated_hours_per_day"],
    "supplier": ["supplier_id", "supplier_code", "supplier_name", "country", "currency_code",
                 "payment_terms", "qualification_status"],
    "defect_code": ["defect_code_id", "defect_code", "description", "category", "default_severity"],
    "part": ["part_id", "part_number", "revision", "description", "part_type", "product_line",
             "uom", "standard_cost", "status"],
    "purchase_order": ["po_id", "po_number", "supplier_id", "site_id", "order_date",
                       "currency_code", "status"],
    "purchase_order_line": ["po_line_id", "po_id", "line_no", "part_id", "qty_ordered",
                            "unit_price", "promised_date"],
    "receipt": ["receipt_id", "po_line_id", "received_date", "qty_received", "qty_rejected",
                "supplier_lot_number"],
    "inspection": ["inspection_id", "inspection_type", "serial_id", "lot_id", "receipt_id",
                   "work_center_id", "inspection_date", "result", "inspector_code"],
    "inspection_defect": ["inspection_defect_id", "inspection_id", "defect_code_id", "severity",
                          "qty_defective", "disposition"],
}
AUDIT_COLUMNS = ["created_date", "modified_date", "is_deleted"]
LOAD_ORDER = list(COLUMNS)  # parents before children


class Generator:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        # Most dirty-data choices draw from their own stream, so tuning their
        # rates does not reshuffle the rest of the data.
        self.dq_rng = random.Random(seed + 1_000_003)
        self.tables: dict[str, list[dict]] = {t: [] for t in COLUMNS}
        # Master data is created as of the start of history.
        self.master_created = datetime.combine(cfg.START_DATE - timedelta(days=30), time(9, 0))

    # ------------------------------------------------------------------ helpers
    def _add(self, table: str, row: dict, created: datetime) -> dict:
        row[COLUMNS[table][0]] = len(self.tables[table]) + 1  # first column is the PK
        row["created_date"] = created.strftime(DT_FMT)
        row["modified_date"] = created.strftime(DT_FMT)
        row["is_deleted"] = 0
        self.tables[table].append(row)
        return row

    def _business_day(self, d: date) -> date:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d

    def _work_time(self, d: date) -> datetime:
        return datetime.combine(d, time(self.rng.randint(6, 17), self.rng.randint(0, 59),
                                        self.rng.randint(0, 59)))

    # ------------------------------------------------------------- master data
    def build_master_data(self) -> None:
        rng = self.rng
        self.site_by_code = {}
        for s in cfg.SITES:
            row = self._add("site", {k: s[k] for k in COLUMNS["site"][1:]}, self.master_created)
            self.site_by_code[s["site_code"]] = {**s, "site_id": row["site_id"]}

        self.rcv_wc = {}
        for code, site in self.site_by_code.items():
            for wc_code, name, wc_type, hours in cfg.WORK_CENTERS + cfg.SITE_EXTRA_WORK_CENTERS.get(code, []):
                row = self._add("work_center", dict(site_id=site["site_id"], wc_code=wc_code,
                                                    wc_name=name, wc_type=wc_type,
                                                    rated_hours_per_day=f"{hours:.2f}"),
                                self.master_created)
                if wc_code == "RCV-INSP":
                    self.rcv_wc[code] = row["work_center_id"]
            site["inspectors"] = [f"{code}-I{n:02d}" for n in range(1, cfg.INSPECTORS_PER_SITE + 1)]

        self.defects = []
        for code, desc, cat, sev, bias in cfg.DEFECT_CODES:
            row = self._add("defect_code", dict(defect_code=code, description=desc, category=cat,
                                                default_severity=sev), self.master_created)
            self.defects.append(dict(id=row["defect_code_id"], category=cat, severity=sev, bias=bias))

        # Parts, grouped by commodity.
        self.parts_by_commodity = defaultdict(list)
        lines = list(cfg.PRODUCT_LINE_WEIGHTS)
        weights = list(cfg.PRODUCT_LINE_WEIGHTS.values())
        for commodity, c in cfg.COMMODITIES.items():
            for i in range(c["n_parts"]):
                lo, hi = c["price"]
                cost = math.exp(rng.uniform(math.log(lo), math.log(hi)))
                noun = rng.choice(c["nouns"])
                row = self._add("part", dict(
                    part_number=f"{c['prefix']}-{1001 + i}",
                    revision=rng.choice("ABBCCD"),
                    description=f"{noun}, {c['prefix']} series {1001 + i}",
                    part_type="buy",
                    product_line=rng.choices(lines, weights)[0],
                    uom=c["uom"],
                    standard_cost=f"{cost:.4f}",
                    status="active",
                ), self.master_created)
                self.parts_by_commodity[commodity].append(dict(
                    id=row["part_id"], cost=cost, qty=c["qty"], row=row,
                    prefix=c["prefix"], number=1001 + i, site_ids={}))

        # Suppliers, the parts they sell, and the sites they serve.
        self.suppliers = []
        for code, name, country, ccy, commodity, base_p in cfg.SUPPLIERS:
            row = self._add("supplier", dict(
                supplier_code=code, supplier_name=name, country=country, currency_code=ccy,
                payment_terms=rng.choice(cfg.PAYMENT_TERMS), qualification_status="approved",
            ), self.master_created)
            pool = self.parts_by_commodity[commodity]
            n_parts = min(len(pool), rng.randint(*cfg.PARTS_PER_SUPPLIER))
            sites_pool = cfg.COUNTRY_SITE_AFFINITY[country]
            climbing = code == cfg.CLIMBING_SUPPLIER_CODE
            n_sites = len(sites_pool) if climbing else rng.randint(1, len(sites_pool))
            self.suppliers.append(dict(
                id=row["supplier_id"], code=code, commodity=commodity, base_p=base_p,
                climbing=climbing,
                parts=rng.sample(pool, n_parts),
                # supplier's own price markup on each part's standard cost
                markup=rng.uniform(0.9, 1.15),
                sites=[sites_pool[0]] + rng.sample(sites_pool[1:], n_sites - 1),
                lead_time=rng.randint(*cfg.LEAD_TIME_DAYS),
                on_time_skill=rng.uniform(0.6, 0.95),
                duplicates={},  # site_code -> (supplier_id, start_date)
            ))

        if cfg.DIRTY_DATA:
            self._add_duplicate_suppliers()
            self._add_site_part_rows()

    # ------------------------------------------------------------ dirty data
    def _add_duplicate_suppliers(self) -> None:
        """DQ: the same supplier entered a second time with a different spelling or code."""
        by_code = {s["code"]: s for s in self.suppliers}
        originals = {r["supplier_code"]: r for r in self.tables["supplier"]}
        for code, dup_code, dup_name, site_code, start in cfg.SUPPLIER_DUPLICATES:
            orig = originals[code]
            created = datetime.combine(start - timedelta(days=self.dq_rng.randint(1, 10)), time(10, 30))
            row = self._add("supplier", dict(
                supplier_code=dup_code, supplier_name=dup_name, country=orig["country"],
                currency_code=orig["currency_code"], payment_terms=self.dq_rng.choice(cfg.PAYMENT_TERMS),
                qualification_status="approved",
            ), created)
            sup = by_code[code]
            if site_code not in sup["sites"]:
                sup["sites"].append(site_code)
            sup["duplicates"][site_code] = (row["supplier_id"], start)

    def _add_site_part_rows(self) -> None:
        """DQ: sites that write part numbers differently get their own duplicate part rows."""
        formats = {
            "dashed": lambda p: f"{p['prefix']}-{p['number']}",
            "spaced": lambda p: f"{p['prefix']} {p['number']}",
            "compact_lower": lambda p: f"{p['prefix'].lower()}{p['number']}",
        }
        for site_code, site in self.site_by_code.items():
            if site["part_format"] == "dashed":
                continue
            # Only parts this site actually buys get a local row.
            parts = {id(p): p for s in self.suppliers if site_code in s["sites"] for p in s["parts"]}
            for p in sorted(parts.values(), key=lambda p: p["id"]):
                row = self._add("part", {**{k: p["row"][k] for k in COLUMNS["part"][1:]},
                                         "part_number": formats[site["part_format"]](p)},
                                self.master_created + timedelta(days=self.dq_rng.randint(0, 20)))
                p["site_ids"][site_code] = row["part_id"]

    # ------------------------------------------------------- planted pattern 1
    def climb_progress(self, d: date) -> float:
        """0 before the climb, 1 after it, linear in between."""
        if d < cfg.CLIMB_START:
            return 0.0
        if d >= cfg.CLIMB_END:
            return 1.0
        return (d - cfg.CLIMB_START).days / (cfg.CLIMB_END - cfg.CLIMB_START).days

    def defect_profile(self, supplier: dict, d: date) -> tuple[float, tuple[float, float], float]:
        """Return (chance a receipt has defects, defective-fraction range, dominant-category share)."""
        if not supplier["climbing"]:
            return supplier["base_p"], cfg.BASE_DEFECTIVE_FRACTION, 0.0
        k = self.climb_progress(d)
        p = supplier["base_p"] + k * (cfg.CLIMB_PEAK_DEFECT_PROB - supplier["base_p"])
        lo = cfg.BASE_DEFECTIVE_FRACTION[0] + k * (cfg.CLIMB_PEAK_FRACTION[0] - cfg.BASE_DEFECTIVE_FRACTION[0])
        hi = cfg.BASE_DEFECTIVE_FRACTION[1] + k * (cfg.CLIMB_PEAK_FRACTION[1] - cfg.BASE_DEFECTIVE_FRACTION[1])
        return p, (lo, hi), 0.8 * k

    # --------------------------------------------------------------- procurement
    def build_transactions(self) -> None:
        rng = self.rng
        po_seq = defaultdict(int)
        for sup in self.suppliers:
            for site_code in sup["sites"]:
                site = self.site_by_code[site_code]
                volume = site["po_volume"] * (cfg.CLIMBING_SUPPLIER_VOLUME if sup["climbing"] else 1.0)
                mean_gap = cfg.MEAN_DAYS_BETWEEN_POS / volume
                # Start before history so early receipts exist from day one.
                d = cfg.START_DATE - timedelta(days=sup["lead_time"]) + timedelta(
                    days=rng.expovariate(1 / mean_gap))
                while True:
                    d = self._business_day(d)
                    if d > cfg.END_DATE:
                        break
                    po_seq[site_code] += 1
                    self._make_po(sup, site, d, po_seq[site_code])
                    d += timedelta(days=max(1, round(rng.expovariate(1 / mean_gap))))

    def _make_po(self, sup: dict, site: dict, order_date: date, seq: int) -> None:
        rng = self.rng
        po_number = site["po_format"].format(yy=order_date.strftime("%y"), seq=seq)
        supplier_id = sup["id"]
        dup = sup["duplicates"].get(site["site_code"])
        if dup and order_date >= dup[1]:
            supplier_id = dup[0]
        po = self._add("purchase_order", dict(
            po_number=po_number, supplier_id=supplier_id, site_id=site["site_id"],
            order_date=order_date.strftime(site["date_format"]),
            currency_code=site["currency_code"], status=None,
        ), self._work_time(order_date))

        n_lines = min(len(sup["parts"]), rng.randint(*cfg.LINES_PER_PO))
        fx = cfg.FX_FROM_USD[site["currency_code"]]
        fully_received = True
        last_receipt_at = None
        po_created = datetime.strptime(po["created_date"], DT_FMT)
        for line_no, part in enumerate(rng.sample(sup["parts"], n_lines), start=1):
            qty = rng.randint(*part["qty"])
            price = part["cost"] * sup["markup"] * fx * rng.uniform(0.97, 1.03)
            promised = self._business_day(order_date + timedelta(
                days=sup["lead_time"] + rng.randint(-7, 7)))
            line = self._add("purchase_order_line", dict(
                po_id=po["po_id"], line_no=line_no,
                part_id=part["site_ids"].get(site["site_code"], part["id"]), qty_ordered=f"{qty:.2f}",
                unit_price=f"{price:.4f}", promised_date=promised.isoformat(),
            ), po_created + timedelta(minutes=2 * line_no))  # lines are keyed right after the header
            line_done, line_last = self._make_receipts(sup, site, line, qty, promised)
            fully_received &= line_done
            if line_last and (last_receipt_at is None or line_last > last_receipt_at):
                last_receipt_at = line_last

        po["status"] = "closed" if fully_received else "open"
        if fully_received:
            # The PO row was updated when it closed, at its last receipt.
            po["modified_date"] = max(po_created, last_receipt_at).strftime(DT_FMT)

    def _make_receipts(self, sup: dict, site: dict, line: dict, qty: int,
                       promised: date) -> tuple[bool, datetime | None]:
        """Create receipts (and their inspections) for a PO line.

        Returns (fully received?, newest created_date among its receipts).
        """
        rng = self.rng
        if qty >= 3 and rng.random() < cfg.PARTIAL_RECEIPT_PROB:
            n = rng.randint(2, 3)
            cuts = sorted(rng.sample(range(1, qty), n - 1))
            splits = [b - a for a, b in zip([0] + cuts, cuts + [qty])]
        else:
            splits = [qty]

        # On-time behaviour: skilled suppliers usually land within a few days of promise.
        if rng.random() < sup["on_time_skill"]:
            first = promised + timedelta(days=rng.randint(-5, 0))
        else:
            first = promised + timedelta(days=rng.randint(1, 25))
        d = self._business_day(first)

        last = None
        for split in splits:
            if d > cfg.END_DATE:
                return False, last
            recorded = self._make_receipt(sup, site, line, split, d)
            if recorded is None:
                return False, last
            last = recorded if last is None else max(last, recorded)  # a late-keyed split can be newest
            d = self._business_day(d + timedelta(days=rng.randint(5, 20)))
        return True, last

    def _make_receipt(self, sup: dict, site: dict, line: dict, qty: int,
                      received: date) -> datetime | None:
        """Create one receipt, its inspection and any defects.

        Returns the receipt's created_date, or None if it is not in the
        system yet as of RUN_NOW.
        """
        marks = {t: len(self.tables[t]) for t in ("receipt", "inspection", "inspection_defect")}
        self._build_receipt(sup, site, line, qty, received)
        receipt = self.tables["receipt"][marks["receipt"]]

        def drop(*tables):
            for t in tables:
                del self.tables[t][marks[t]:]

        # Anything keyed after RUN_NOW has not happened yet, so it is left out.
        # (Rows are only dropped from the end of each table, so keys stay gap-free.)
        if receipt["created_date"] > RUN_NOW.strftime(DT_FMT):
            drop("receipt", "inspection", "inspection_defect")
            return None
        later = [r for t in ("inspection", "inspection_defect")
                 for r in self.tables[t][marks[t]:]
                 if r["created_date"] > RUN_NOW.strftime(DT_FMT)]
        if later:
            # Goods are in, but the inspection is still pending at extract time.
            drop("inspection", "inspection_defect")
            receipt["qty_rejected"] = "0.00"
            receipt["modified_date"] = receipt["created_date"]
        return datetime.strptime(receipt["created_date"], DT_FMT)

    def _build_receipt(self, sup: dict, site: dict, line: dict, qty: int, received: date) -> None:
        rng = self.rng
        received_at = self._work_time(received)
        late = cfg.DIRTY_DATA and self.dq_rng.random() < cfg.LATE_ARRIVING_PROB
        keyed_at = received_at
        if late:
            # DQ: keyed in weeks after the goods arrived.
            keyed_at = self._work_time(self._business_day(
                received + timedelta(days=self.dq_rng.randint(*cfg.LATE_ARRIVING_DAYS))))
        lot = f"{sup['code'][-4:]}-{received:%y%m}-" + "".join(
            rng.choices(string.ascii_uppercase + string.digits, k=5))
        receipt = self._add("receipt", dict(
            po_line_id=line["po_line_id"], received_date=received.isoformat(),
            qty_received=f"{qty:.2f}", qty_rejected="0.00", supplier_lot_number=lot,
        ), keyed_at)

        # Every receipt gets one incoming inspection, 0-3 business days later.
        insp_day = self._business_day(received + timedelta(days=rng.choice([0, 0, 1, 1, 2, 3])))
        insp_at = self._work_time(insp_day)
        if insp_at < received_at:
            insp_at = received_at + timedelta(hours=rng.uniform(1, 6))
        inspection = self._add("inspection", dict(
            inspection_type="incoming", serial_id=None, lot_id=None,
            receipt_id=receipt["receipt_id"], work_center_id=self.rcv_wc[site["site_code"]],
            inspection_date=insp_at.strftime(DT_FMT), result="pass",
            inspector_code=rng.choice(site["inspectors"]),
        ), max(insp_at, keyed_at) + timedelta(minutes=rng.randint(5, 240)))
        if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.NULL_INSPECTOR_PROB:
            inspection["inspector_code"] = None  # DQ: inspector not recorded
        insp_keyed = datetime.strptime(inspection["created_date"], DT_FMT)

        p, frac, dominant_share = self.defect_profile(sup, received)
        if rng.random() >= p:
            self._dirty_result(inspection)
            return

        # This receipt has defects.
        defective_total = min(qty, max(1, round(qty * rng.uniform(*frac))))
        n_codes = min(defective_total, rng.choices([1, 2, 3], [0.7, 0.22, 0.08])[0])
        cuts = sorted(rng.sample(range(1, defective_total), n_codes - 1)) if n_codes > 1 else []
        qtys = [b - a for a, b in zip([0] + cuts, cuts + [defective_total])]

        rejected = 0
        results = set()
        for q in qtys:
            dc = self._pick_defect(sup["commodity"], dominant_share)
            severity = dc["severity"]
            if rng.random() < 0.1:
                severity = {"minor": "major", "major": "critical", "critical": "critical"}[severity]
            disposition = self._pick_disposition(dc["category"], severity)
            if disposition in ("scrap", "return_to_vendor"):
                rejected += q
                results.add("fail")
            elif disposition == "rework":
                results.add("rework")
            self._add("inspection_defect", dict(
                inspection_id=inspection["inspection_id"], defect_code_id=dc["id"],
                severity=severity, qty_defective=q, disposition=disposition,
            ), insp_keyed + timedelta(minutes=rng.randint(0, 30)))

        inspection["result"] = "fail" if "fail" in results else "rework" if "rework" in results else "pass"
        self._dirty_result(inspection)
        receipt["qty_rejected"] = f"{rejected:.2f}"
        if rejected:
            # The receipt row is updated when inspection posts the rejection.
            receipt["modified_date"] = inspection["modified_date"]

    def _dirty_result(self, inspection: dict) -> None:
        """DQ: result written outside the accepted set (PASSED, P, ...)."""
        if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.NONSTANDARD_RESULT_PROB:
            inspection["result"] = self.dq_rng.choice(cfg.NONSTANDARD_RESULTS[inspection["result"]])

    def _pick_defect(self, commodity: str, dominant_share: float) -> dict:
        rng = self.rng
        if dominant_share and rng.random() < dominant_share:
            pool = [d for d in self.defects if d["category"] == cfg.CLIMB_DOMINANT_CATEGORY
                    and d["bias"] and commodity in d["bias"]]
            if pool:
                return rng.choice(pool)
        weights = [5 if d["bias"] and commodity in d["bias"] else 2 if d["bias"] is None else 0.3
                   for d in self.defects]
        return rng.choices(self.defects, weights)[0]

    def _pick_disposition(self, category: str, severity: str) -> str:
        rng = self.rng
        if category == "documentation":
            return rng.choices(["use_as_is", "return_to_vendor"], [0.7, 0.3])[0]
        if severity == "critical":
            return rng.choices(["scrap", "return_to_vendor"], [0.4, 0.6])[0]
        if category == "cosmetic":
            return rng.choices(["use_as_is", "rework", "return_to_vendor"], [0.5, 0.3, 0.2])[0]
        return rng.choices(["return_to_vendor", "rework", "scrap", "use_as_is"],
                           [0.45, 0.3, 0.15, 0.1])[0]

    # ---------------------------------------------------------------- output
    def validate(self) -> None:
        """Fail loudly if any audit timestamp is in the future or out of order."""
        now = RUN_NOW.strftime(DT_FMT)
        for table, rows in self.tables.items():
            for row in rows:
                assert row["created_date"] <= now, f"{table} {row} created after RUN_NOW"
                assert row["modified_date"] <= now, f"{table} {row} modified after RUN_NOW"
                assert row["created_date"] <= row["modified_date"], f"{table} {row} modified before created"

    def write(self, out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        for table in LOAD_ORDER:
            cols = COLUMNS[table] + AUDIT_COLUMNS
            with open(out_dir / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                for row in self.tables[table]:
                    w.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in cols})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=cfg.DEFAULT_SEED)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "output")
    args = ap.parse_args()

    gen = Generator(args.seed)
    gen.build_master_data()
    gen.build_transactions()
    gen.validate()
    gen.write(args.out)
    for table in LOAD_ORDER:
        print(f"{table:<22}{len(gen.tables[table]):>8,} rows")
    print(f"Wrote CSVs to {args.out}")


if __name__ == "__main__":
    main()
