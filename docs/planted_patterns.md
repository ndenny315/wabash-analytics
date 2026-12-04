# Planted Patterns

This is the answer key for the generated data. Each entry says what was planted, where it lives, how big it is, and how to confirm the pipeline recovers it. If a dashboard can't find one of these, either the pipeline or the generator is wrong.

All numbers below are for the default run (`python generator/generate.py`, seed 42). Other seeds give the same shape with different noise.

| # | Pattern | Status |
|---|---|---|
| 1 | A supplier whose incoming defect rate climbs over several months | Planted (first slice) |
| 2 | A work center with creeping cycle times | Not yet (needs `work_order_operation`) |
| 3 | A site with seasonal on-time delivery dips | Not yet (needs `delivery`) |
| 4 | A part family with an elevated repair-return rate | Not yet (needs `repair_order`) |

The injected data-quality problems are listed in section D below.

---

## 1. Supplier defect rate climbs

**Supplier:** `SUP-1001`, Ridgeline Precision Machining (USA, machined parts). It sells to all three of its eligible sites (CHI, WIC, QUE) and gets twice the normal PO volume, so it has roughly 75 to 135 receipts a quarter and the trend is not lost in noise.

**Shape** (by `receipt.received_date`):

- **Baseline, Dec 2023 to Feb 2025:** about 5% of receipts have any defect, the same as other suppliers.
- **Climb, Mar 2025 to Dec 2025:** the chance rises in a straight line from 5% to 30%. The share of units defective in a bad receipt also rises, from 1-8% to 4-20%.
- **Plateau, Jan 2026 to Nov 2026:** it stays around 30%. Nothing fixes it within the data.
- **Defect mix:** as the rate climbs, defects shift toward the `dimensional` category (DIM-001 out of tolerance, DIM-004 hole position, DIM-005 flatness and runout). In 2026 about 93% of its defect rows are dimensional, against about 63% before the climb. The story is tool wear or a process change at the supplier's machine shop.

All other suppliers stay flat, between 3% and 7% depending on the supplier, with no trend.

**Watch out:** from September 2024, Wichita's POs for this supplier go to a duplicate supplier row, `RIDG-01` "RIDGELINE PRECISION MACH." (see D2). Grouping by `supplier_code` splits the trend across two rows. It is only fully visible after the two are merged.

**Where it shows up:**

- `inspection_defect` rows per incoming `inspection`, and their `qty_defective`
- `inspection.result` (`fail` or `rework` more often)
- `receipt.qty_rejected` (the units dispositioned `scrap` or `return_to_vendor`)

**Expected result (seed 42, SUP-1001 and RIDG-01 combined):**

| Quarter | SUP-1001 receipts | % with defects | Defective units per 1,000 | Other suppliers % with defects |
|---|---|---|---|---|
| 2024-Q3 | 84 | 7.1% | 3.2 | 5.5% |
| 2025-Q1 | 112 | 2.7% | 1.5 | 3.6% |
| 2025-Q2 | 83 | 7.2% | 3.3 | 3.5% |
| 2025-Q3 | 129 | 18.6% | 12.6 | 4.4% |
| 2025-Q4 | 109 | 32.1% | 29.7 | 4.0% |
| 2026-Q1 | 108 | 31.5% | 37.2 | 4.2% |
| 2026-Q2 | 133 | 30.8% | 37.9 | 5.2% |
| 2026-Q3 | 76 | 23.7% | 26.6 | 6.1% |

Before the climb it averages 5.0% of receipts with defects. After it, 31.4%. Other suppliers average 4.5% over the whole period. A single quarter can swing several points from noise at this volume (2024-Q2 happens to read 0% and 2026-Q3 dips to 23.7%), so a dashboard should not over-read one quarter.

**How to check it:**

- From the CSVs: `python generator/check_patterns.py` prints the full quarterly table, with the duplicate rows merged, and fails if the climb is not at least 3 times the baseline.
- In SQL Server, after loading:

```sql
SELECT DATEFROMPARTS(YEAR(r.received_date), (DATEPART(QUARTER, r.received_date) - 1) * 3 + 1, 1) AS quarter_start,
       COUNT(DISTINCT r.receipt_id) AS receipts,
       CAST(100.0 * COUNT(DISTINCT CASE WHEN d.inspection_defect_id IS NOT NULL THEN r.receipt_id END)
            / COUNT(DISTINCT r.receipt_id) AS DECIMAL(5,1)) AS pct_receipts_with_defects
FROM dbo.receipt AS r
JOIN dbo.purchase_order_line AS pol ON pol.po_line_id = r.po_line_id
JOIN dbo.purchase_order AS po ON po.po_id = pol.po_id
JOIN dbo.supplier AS sup ON sup.supplier_id = po.supplier_id
JOIN dbo.inspection AS i ON i.receipt_id = r.receipt_id AND i.inspection_type = 'incoming'
LEFT JOIN dbo.inspection_defect AS d ON d.inspection_id = i.inspection_id
WHERE sup.supplier_code IN ('SUP-1001', 'RIDG-01')  -- RIDG-01 is the duplicate row
GROUP BY DATEFROMPARTS(YEAR(r.received_date), (DATEPART(QUARTER, r.received_date) - 1) * 3 + 1, 1)
ORDER BY quarter_start;
```

**Settings:** `CLIMBING_SUPPLIER_CODE`, `CLIMB_START`, `CLIMB_END`, `CLIMB_PEAK_DEFECT_PROB`, `CLIMB_PEAK_FRACTION`, `CLIMB_DOMINANT_CATEGORY` and `CLIMBING_SUPPLIER_VOLUME` in `generator/config.py`. If any of these change, update this entry.

**Later, end to end:** once `component_usage` exists (Tier 2), receipts from SUP-1001's bad period should be traceable into production lots, so the same trend can show up downstream in in-process and final-test failures.

---

## D. Injected data-quality problems

These are the slice's problems from source_erd.md section 5. All of them can be turned off with `DIRTY_DATA = False` in `generator/config.py`, and each rate is a setting there. Counts are for seed 42.

| # | Table | Problem | Detail | Count (seed 42) |
|---|---|---|---|---|
| D1 | `part` | Part number format varies by site, with duplicate rows for the same item | CHI and WIC write `MCH-1001` and share one row. QUE writes `MCH 1001` and HAM writes `mch1001`, each in its own row for every part that site buys. Revision, description and cost are copied, so the rows describe the same item. | 152 originals, 112 duplicates |
| D2 | `supplier` | Same supplier entered twice | From a set date, one site's POs use the duplicate row instead of the original. See the table below. | 4 duplicates |
| D3 | `purchase_order` | Order date stored as text in mixed formats | `DD.MM.YYYY` at HAM, `MM/DD/YYYY` everywhere else | All POs |
| D4 | `purchase_order_line` | Amounts in the site's currency | USD at CHI and WIC, MXN at QUE, EUR at HAM | All lines |
| D5 | `inspection` | `result` outside the accepted set | 3% of inspections use `PASSED`, `P`, `Pass`, `OK`, `FAILED`, `F`, `Fail`, `REJ`, `REWORK`, `RW` or `Rework`. SQL Server's default collation ignores case, so `Pass` groups with `pass` there but not in BigQuery. | 297 |
| D6 | `inspection` | Null `inspector_code` | 2% of inspections | 191 |
| D7 | `receipt`, `inspection`, `inspection_defect` | Late-arriving rows | 2% of receipts are keyed in 10 to 75 days after `received_date`. Their inspection and defect rows are created after that too. An incremental load on `modified_date` picks them up late, in a batch for a period that was already loaded. | 218 receipts |

**D2 duplicate suppliers:**

| Original | Duplicate code | Duplicate name | Used by | From |
|---|---|---|---|---|
| SUP-1001 Ridgeline Precision Machining | `RIDG-01` | RIDGELINE PRECISION MACH. | WIC | 2024-09-01 |
| SUP-1003 Northfield Fastener Co. | `SUP-1003` (same code) | Northfield Fastener Company | QUE | 2024-04-15 |
| SUP-1015 Hanseatische Praezisionsteile GmbH | `HPT-4410` | Hanseatische Praezisionsteile | CHI | 2025-06-02 |
| SUP-1022 Bluewater Electronic Assemblies | `SUP-1022B` | Blue Water Electronic Assemblies Inc | CHI | 2025-01-06 |

The SUP-1001 duplicate is deliberate: the planted defect climb (pattern 1) is only fully visible after deduplication.

**Not dirty data (on purpose):** the extract is taken at 2026-11-30 23:59:59. Nothing is stamped after that. A receipt keyed after it is left out, and a receipt whose inspection would be keyed after it has no inspection yet (19 receipts at the very end, with `qty_rejected` = 0). Closed POs have `modified_date` set to their last receipt, because that is when their status changed.

Not in yet: dirty data for tables outside this slice (dates on `sales_order` and `delivery`, `repair_order` serials, missing `actual_end` on `work_order_operation`).
