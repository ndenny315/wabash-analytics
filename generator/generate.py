"""Generate first-slice source data for wabash_source as CSV files.

Slice tables: site, work_center, supplier, defect_code, part,
purchase_order, purchase_order_line, receipt, inspection, inspection_defect.

How it works: the generator simulates one fixed timeline (START_DATE to
SIM_END in config.py), where rows are inserted and later changed. It then
slices that timeline by the day each change was keyed into the source system:

    backfill --through D   every row as it stood at the end of day D (UTC)
    tick --date D          only the rows inserted or changed on day D, as they
                           stood at the end of D

Because the timeline is fixed for a seed, a backfill through D1 followed by
the ticks for D1+1 .. D2 always equals a backfill through D2.

Usage (from the repo root):
    python generator/generate.py backfill                       # through BACKFILL_THROUGH
    python generator/generate.py backfill --through 2026-11-30
    python generator/generate.py tick --date 2026-10-01
    python generator/generate.py tick --date 2026-10-01 --through 2026-10-31

Output goes to generator/output/backfill/ and generator/output/ticks/<date>/.
Every CSV has exactly the table's columns, including surrogate keys and audit
columns, so the loaders can insert or merge them as-is. Only the standard
library is used.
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

# Foreign keys: (child table, column) -> parent table.
FOREIGN_KEYS = {
    ("work_center", "site_id"): "site",
    ("purchase_order", "supplier_id"): "supplier",
    ("purchase_order", "site_id"): "site",
    ("purchase_order_line", "po_id"): "purchase_order",
    ("purchase_order_line", "part_id"): "part",
    ("receipt", "po_line_id"): "purchase_order_line",
    ("inspection", "receipt_id"): "receipt",
    ("inspection", "work_center_id"): "work_center",
    ("inspection_defect", "inspection_id"): "inspection",
    ("inspection_defect", "defect_code_id"): "defect_code",
}


def end_of_day(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59))


class Row:
    """One source row: its values when inserted, plus later changes.

    While simulating, foreign-key columns hold the parent's internal key.
    finalize() turns internal keys into the surrogate keys SQL Server sees.
    """

    __slots__ = ("table", "key", "values", "created", "changes", "pk")

    def __init__(self, table: str, key: int, values: dict, created: datetime):
        self.table, self.key, self.values, self.created = table, key, values, created
        self.changes: list[tuple[datetime, dict]] = []  # (when, {column: new value})
        self.pk = None

    def change(self, when: datetime, **new_values) -> None:
        assert when >= self.created, f"{self.table} changed before it was created"
        self.changes.append((when, new_values))

    def state_at(self, moment: datetime) -> dict:
        """The row as the source system shows it at `moment`."""
        state = dict(self.values, is_deleted=0)
        modified = self.created
        for when, new_values in sorted(self.changes, key=lambda c: c[0]):
            if when <= moment:
                state.update(new_values)
                modified = when
        state["created_date"] = self.created.strftime(DT_FMT)
        state["modified_date"] = modified.strftime(DT_FMT)
        return state

    def touched_on(self, day: date) -> bool:
        return self.created.date() == day or any(w.date() == day for w, _ in self.changes)


class Generator:
    def __init__(self, seed: int = cfg.DEFAULT_SEED, sim_end: date = cfg.SIM_END):
        self.seed = seed
        self.sim_end = sim_end
        self.rng = random.Random(seed)
        self.dq_rng = random.Random(f"{seed}:dq")
        self.tables: dict[str, list[Row]] = {t: [] for t in COLUMNS}
        # Master data is keyed in a month before history starts.
        self.master_created = datetime.combine(cfg.START_DATE - timedelta(days=30), time(14, 0))
        self.built = False

    # ------------------------------------------------------------------ helpers
    def _add(self, table: str, values: dict, created: datetime) -> Row:
        row = Row(table, len(self.tables[table]) + 1, values, created)
        self.tables[table].append(row)
        return row

    def _business_day(self, d: date) -> date:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d

    def _work_time(self, d: date) -> datetime:
        """A random time in the local working day."""
        return datetime.combine(d, time(self.rng.randint(6, 17), self.rng.randint(0, 59),
                                        self.rng.randint(0, 59)))

    @staticmethod
    def _utc(site: dict, local: datetime) -> datetime:
        return local + timedelta(hours=site["utc_offset"])

    # ------------------------------------------------------------------- build
    def build(self) -> "Generator":
        if not self.built:
            self.build_master_data()
            self.build_master_changes()
            self.build_transactions()
            self.finalize()
            self.built = True
        return self

    # ------------------------------------------------------------- master data
    def build_master_data(self) -> None:
        rng = self.rng
        self.site_by_code = {}
        for s in cfg.SITES:
            row = self._add("site", {k: s[k] for k in COLUMNS["site"][1:]}, self.master_created)
            self.site_by_code[s["site_code"]] = {**s, "row": row}

        self.rcv_wc = {}
        for code, site in self.site_by_code.items():
            for wc_code, name, wc_type, hours in cfg.WORK_CENTERS + cfg.SITE_EXTRA_WORK_CENTERS.get(code, []):
                row = self._add("work_center", dict(site_id=site["row"].key, wc_code=wc_code,
                                                    wc_name=name, wc_type=wc_type,
                                                    rated_hours_per_day=f"{hours:.2f}"),
                                self.master_created)
                if wc_code == "RCV-INSP":
                    self.rcv_wc[code] = row.key
            site["inspectors"] = [f"{code}-I{n:02d}" for n in range(1, cfg.INSPECTORS_PER_SITE + 1)]

        self.defects = []
        for code, desc, cat, sev, bias in cfg.DEFECT_CODES:
            row = self._add("defect_code", dict(defect_code=code, description=desc, category=cat,
                                                default_severity=sev), self.master_created)
            self.defects.append(dict(id=row.key, category=cat, severity=sev, bias=bias))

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
                    id=row.key, cost=cost, qty=c["qty"], row=row,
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
                id=row.key, row=row, code=code, commodity=commodity, base_p=base_p,
                climbing=climbing,
                parts=rng.sample(pool, n_parts),
                # supplier's own price markup on each part's standard cost
                markup=rng.uniform(0.9, 1.15),
                sites=[sites_pool[0]] + rng.sample(sites_pool[1:], n_sites - 1),
                lead_time=rng.randint(*cfg.LEAD_TIME_DAYS),
                on_time_skill=rng.uniform(0.6, 0.95),
                duplicates={},  # site_code -> (supplier key, start_date, retired_date)
            ))

        if cfg.DIRTY_DATA:
            self._add_duplicate_suppliers()
            self._add_site_part_rows()

    # ------------------------------------------------------------ dirty data
    def _add_duplicate_suppliers(self) -> None:
        """DQ: the same supplier entered a second time with a different spelling or code."""
        by_code = {s["code"]: s for s in self.suppliers}
        for code, dup_code, dup_name, site_code, start, retired in cfg.SUPPLIER_DUPLICATES:
            sup = by_code[code]
            orig = sup["row"].values
            created = datetime.combine(start - timedelta(days=self.dq_rng.randint(1, 10)), time(15, 30))
            row = self._add("supplier", dict(
                supplier_code=dup_code, supplier_name=dup_name, country=orig["country"],
                currency_code=orig["currency_code"], payment_terms=self.dq_rng.choice(cfg.PAYMENT_TERMS),
                qualification_status="approved",
            ), created)
            if retired:
                # Someone spots the duplicate and soft-deletes it.
                row.change(datetime.combine(retired, time(16, 10)), is_deleted=1)
            if site_code not in sup["sites"]:
                sup["sites"].append(site_code)
            sup["duplicates"][site_code] = (row.key, start, retired)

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
                row = self._add("part", {**p["row"].values,
                                         "part_number": formats[site["part_format"]](p)},
                                self.master_created + timedelta(days=self.dq_rng.randint(0, 20)))
                p["site_ids"][site_code] = row.key

    # ---------------------------------------------------- master data changes
    def build_master_changes(self) -> None:
        """Supplier rows that change after they are created (for dbt snapshots)."""
        by_code = {s["code"]: s["row"] for s in self.suppliers}
        for code, day, status in cfg.SUPPLIER_STATUS_CHANGES:
            if day <= self.sim_end:
                by_code[code].change(datetime.combine(day, time(15, 45)), qualification_status=status)

        # Payment terms changes, drawn per calendar year so a longer timeline
        # never reshuffles earlier years.
        for year in range(cfg.START_DATE.year, self.sim_end.year + 1):
            rng = random.Random(f"{self.seed}:terms:{year}")
            for sup in rng.sample(self.suppliers, cfg.PAYMENT_TERMS_CHANGES_PER_YEAR):
                day = date(year, 1, 1) + timedelta(days=rng.randint(0, 364))
                when = datetime.combine(self._business_day(day), time(rng.randint(13, 22), rng.randint(0, 59)))
                if not (datetime.combine(cfg.START_DATE, time()) <= when <= end_of_day(self.sim_end)):
                    continue
                current = sup["row"].state_at(when)["payment_terms"]
                new_terms = rng.choice([t for t in cfg.PAYMENT_TERMS if t != current])
                sup["row"].change(when, payment_terms=new_terms)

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
        for sup in self.suppliers:
            for site_code in sup["sites"]:
                # Each supplier-site pair gets its own random streams, so the
                # pairs don't affect each other and a longer timeline only
                # appends to each stream instead of reshuffling everything.
                self.rng = random.Random(f"{self.seed}:{sup['code']}:{site_code}")
                self.dq_rng = random.Random(f"{self.seed}:{sup['code']}:{site_code}:dq")
                rng = self.rng
                site = self.site_by_code[site_code]
                volume = site["po_volume"] * (cfg.CLIMBING_SUPPLIER_VOLUME if sup["climbing"] else 1.0)
                mean_gap = cfg.MEAN_DAYS_BETWEEN_POS / volume
                # Start before history so early receipts exist from day one.
                d = cfg.START_DATE - timedelta(days=sup["lead_time"]) + timedelta(
                    days=rng.expovariate(1 / mean_gap))
                while True:
                    d = self._business_day(d)
                    if d > self.sim_end:
                        break
                    self._make_po(sup, site, d)
                    if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.ERROR_PO_PROB:
                        self._make_error_po(sup, site, d)
                    d += timedelta(days=max(1, round(rng.expovariate(1 / mean_gap))))

    def _supplier_key(self, sup: dict, site: dict, order_date: date) -> int:
        dup = sup["duplicates"].get(site["site_code"])
        if dup and order_date >= dup[1] and not (dup[2] and order_date >= dup[2]):
            return dup[0]
        return sup["id"]

    def _new_po(self, sup: dict, site: dict, order_date: date, created: datetime) -> Row:
        # po_number is assigned in finalize(), in the order POs were keyed in.
        return self._add("purchase_order", dict(
            po_number=None, supplier_id=self._supplier_key(sup, site, order_date),
            site_id=site["row"].key, order_date=order_date.strftime(site["date_format"]),
            currency_code=site["currency_code"], status="open",
            _site=site["site_code"], _order_date=order_date,
        ), created)

    def _make_po(self, sup: dict, site: dict, order_date: date) -> None:
        rng = self.rng
        po_created = self._utc(site, self._work_time(order_date))
        po = self._new_po(sup, site, order_date, po_created)

        n_lines = min(len(sup["parts"]), rng.randint(*cfg.LINES_PER_PO))
        fx = cfg.FX_FROM_USD[site["currency_code"]]
        fully_received = True
        last_receipt_at = None
        for line_no, part in enumerate(rng.sample(sup["parts"], n_lines), start=1):
            qty = rng.randint(*part["qty"])
            price = part["cost"] * sup["markup"] * fx * rng.uniform(0.97, 1.03)
            promised = self._business_day(order_date + timedelta(
                days=sup["lead_time"] + rng.randint(-7, 7)))
            line = self._add("purchase_order_line", dict(
                po_id=po.key, line_no=line_no,
                part_id=part["site_ids"].get(site["site_code"], part["id"]), qty_ordered=f"{qty:.2f}",
                unit_price=f"{price:.4f}", promised_date=promised.isoformat(),
            ), po_created + timedelta(minutes=2 * line_no))  # lines are keyed right after the header
            line_done, line_last = self._make_receipts(sup, site, line, qty, promised)
            fully_received &= line_done
            if line_last and (last_receipt_at is None or line_last > last_receipt_at):
                last_receipt_at = line_last

        if fully_received:
            # The PO closes when its last receipt is keyed in.
            po.change(max(po_created, last_receipt_at), status="closed")

    def _make_error_po(self, sup: dict, site: dict, order_date: date) -> None:
        """A PO keyed in by mistake, then soft-deleted with its lines a few days later."""
        rng = self.dq_rng
        created = self._utc(site, datetime.combine(order_date, time(rng.randint(6, 17), rng.randint(0, 59))))
        po = self._new_po(sup, site, order_date, created)
        deleted = created + timedelta(days=rng.randint(*cfg.ERROR_PO_DELETE_AFTER_DAYS),
                                      hours=rng.randint(0, 6))
        fx = cfg.FX_FROM_USD[site["currency_code"]]
        lines = []
        for line_no, part in enumerate(rng.sample(sup["parts"], min(2, len(sup["parts"]))), start=1):
            qty = rng.randint(*part["qty"])
            lines.append(self._add("purchase_order_line", dict(
                po_id=po.key, line_no=line_no,
                part_id=part["site_ids"].get(site["site_code"], part["id"]), qty_ordered=f"{qty:.2f}",
                unit_price=f"{part['cost'] * sup['markup'] * fx:.4f}",
                promised_date=(order_date + timedelta(days=sup["lead_time"])).isoformat(),
            ), created + timedelta(minutes=2 * line_no)))
        for row in [po] + lines:
            row.change(max(deleted, row.created), is_deleted=1)

    def _make_receipts(self, sup: dict, site: dict, line: Row, qty: int,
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

        # Receipts are simulated even past sim_end, so every PO draws the same
        # random numbers however long the timeline is. Rows keyed after the
        # last sliced day are simply never shown.
        last = None
        for split in splits:
            keyed = self._make_receipt(sup, site, line, split, d)
            last = keyed if last is None else max(last, keyed)  # a late-keyed split can be newest
            d = self._business_day(d + timedelta(days=rng.randint(5, 20)))
        return True, last

    def _make_receipt(self, sup: dict, site: dict, line: Row, qty: int, received: date) -> datetime:
        """Create one receipt, its inspection and any defects. Returns when the receipt was keyed."""
        rng = self.rng
        received_at = self._work_time(received)
        keyed_at = received_at
        if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.LATE_ARRIVING_PROB:
            # DQ: keyed in weeks after the goods arrived.
            keyed_at = self._work_time(self._business_day(
                received + timedelta(days=self.dq_rng.randint(*cfg.LATE_ARRIVING_DAYS))))
        lot = f"{sup['code'][-4:]}-{received:%y%m}-" + "".join(
            rng.choices(string.ascii_uppercase + string.digits, k=5))
        receipt_created = self._utc(site, keyed_at)
        receipt = self._add("receipt", dict(
            po_line_id=line.key, received_date=received.isoformat(),
            qty_received=f"{qty:.2f}", qty_rejected="0.00", supplier_lot_number=lot,
        ), receipt_created)

        # Every receipt gets one incoming inspection, 0-3 business days later.
        insp_day = self._business_day(received + timedelta(days=rng.choice([0, 0, 1, 1, 2, 3])))
        insp_at = self._work_time(insp_day)
        if insp_at < received_at:
            insp_at = received_at + timedelta(hours=rng.uniform(1, 6))
        insp_created = self._utc(site, max(insp_at, keyed_at) + timedelta(minutes=rng.randint(5, 240)))
        inspector = rng.choice(site["inspectors"])
        if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.NULL_INSPECTOR_PROB:
            inspector = None  # DQ: inspector not recorded
        inspection = self._add("inspection", dict(
            inspection_type="incoming", serial_id=None, lot_id=None,
            receipt_id=receipt.key, work_center_id=self.rcv_wc[site["site_code"]],
            inspection_date=insp_at.strftime(DT_FMT), result="pass", inspector_code=inspector,
        ), insp_created)

        p, frac, dominant_share = self.defect_profile(sup, received)
        if rng.random() >= p:
            self._dirty_result(inspection)
            return receipt_created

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
                inspection_id=inspection.key, defect_code_id=dc["id"],
                severity=severity, qty_defective=q, disposition=disposition,
            ), insp_created + timedelta(minutes=rng.randint(0, 30)))

        inspection.values["result"] = "fail" if "fail" in results else "rework" if "rework" in results else "pass"
        self._dirty_result(inspection)
        if rejected:
            # The receipt row is updated when inspection posts the rejection.
            receipt.change(insp_created, qty_rejected=f"{rejected:.2f}")
        return receipt_created

    def _dirty_result(self, inspection: Row) -> None:
        """DQ: result written outside the accepted set (PASSED, P, ...)."""
        if cfg.DIRTY_DATA and self.dq_rng.random() < cfg.NONSTANDARD_RESULT_PROB:
            inspection.values["result"] = self.dq_rng.choice(cfg.NONSTANDARD_RESULTS[inspection.values["result"]])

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

    # ---------------------------------------------------------------- finalize
    def finalize(self) -> None:
        """Assign surrogate keys and PO numbers in the order rows were keyed in.

        Like a real IDENTITY column, keys go up with created_date, so the rows
        in any backfill are keys 1..n and every tick's inserts come after them.
        """
        for table, rows in self.tables.items():
            for pk, row in enumerate(sorted(rows, key=lambda r: (r.created, r.key)), start=1):
                row.pk = pk
        pk_of = {t: {r.key: r.pk for r in rows} for t, rows in self.tables.items()}

        # Each site numbers its POs in sequence, in the order they were keyed.
        seq = defaultdict(int)
        for row in sorted(self.tables["purchase_order"], key=lambda r: r.pk):
            v = row.values
            site = self.site_by_code[v.pop("_site")]
            order_date = v.pop("_order_date")
            seq[site["site_code"]] += 1
            v["po_number"] = site["po_format"].format(yy=order_date.strftime("%y"), seq=seq[site["site_code"]])

        for table, rows in self.tables.items():
            pk_col = COLUMNS[table][0]
            fks = [(col, parent) for (child, col), parent in FOREIGN_KEYS.items() if child == table]
            for row in rows:
                row.values[pk_col] = row.pk
                for col, parent in fks:
                    row.values[col] = pk_of[parent][row.values[col]]
            rows.sort(key=lambda r: r.pk)

    # ------------------------------------------------------------------ slices
    def _check_day(self, day: date) -> None:
        last = self.sim_end
        if not (cfg.START_DATE - timedelta(days=31) <= day <= last):
            raise ValueError(f"{day} is outside the simulated timeline (up to {last}).")

    def snapshot(self, through: date) -> dict[str, list[dict]]:
        """Every row in the source system at the end of `through`, as it stood then."""
        self._check_day(through)
        moment = end_of_day(through)
        return {t: [r.state_at(moment) for r in rows if r.created <= moment]
                for t, rows in self.build().tables.items()}

    def tick(self, day: date) -> dict[str, list[dict]]:
        """Rows inserted or changed on `day`, as they stood at the end of it."""
        self._check_day(day)
        moment = end_of_day(day)
        return {t: [r.state_at(moment) for r in rows if r.touched_on(day)]
                for t, rows in self.build().tables.items()}


# -------------------------------------------------------------------- output
def validate(tables: dict[str, list[dict]], through: date) -> None:
    """Fail loudly if any audit timestamp is after the slice's day or out of order."""
    limit = end_of_day(through).strftime(DT_FMT)
    for table, rows in tables.items():
        for row in rows:
            assert row["modified_date"] <= limit, f"{table} row stamped after {through}: {row}"
            assert row["created_date"] <= row["modified_date"], f"{table} modified before created: {row}"


def write(tables: dict[str, list[dict]], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for table in LOAD_ORDER:
        cols = COLUMNS[table] + AUDIT_COLUMNS
        with open(out_dir / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
            w.writeheader()
            for row in tables[table]:
                w.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in cols})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=cfg.DEFAULT_SEED)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "output")
    sub = ap.add_subparsers(dest="mode", required=True)
    b = sub.add_parser("backfill", help="everything in the source system as of the end of a day")
    b.add_argument("--through", type=date.fromisoformat, default=cfg.BACKFILL_THROUGH)
    t = sub.add_parser("tick", help="only the rows inserted or changed on a day (or each day of a range)")
    t.add_argument("--date", type=date.fromisoformat, required=True)
    t.add_argument("--through", type=date.fromisoformat, help="last day of a range of ticks")
    args = ap.parse_args()

    gen = Generator(args.seed).build()
    if args.mode == "backfill":
        tables = gen.snapshot(args.through)
        validate(tables, args.through)
        out = args.out / "backfill"
        write(tables, out)
        for table in LOAD_ORDER:
            print(f"{table:<22}{len(tables[table]):>8,} rows")
        print(f"Backfill through {args.through} written to {out}")
    else:
        last = args.through or args.date
        if last < args.date:
            ap.error("--through must not be before --date")
        day = args.date
        while day <= last:
            tables = gen.tick(day)
            validate(tables, day)
            out = args.out / "ticks" / day.isoformat()
            write(tables, out)
            changed = sum(len(r) for r in tables.values())
            print(f"Tick {day}: {changed:>4} rows inserted or changed -> {out}")
            day += timedelta(days=1)


if __name__ == "__main__":
    main()
