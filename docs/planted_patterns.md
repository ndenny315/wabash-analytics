# Planted Patterns

This is the answer key for the generated data. Each entry says what was planted, where it lives, how big it is, and how to confirm the pipeline recovers it. If a dashboard can't find one of these, either the pipeline or the generator is wrong.

All numbers below are for seed 42, as the source system stood at the end of 2026-11-30 (`python generator/generate.py backfill --through 2026-11-30`, or the default backfill plus daily ticks through that day, which give the same data). Other seeds give the same shape with different noise.

| # | Pattern | Status |
|---|---|---|
| 1 | A supplier whose incoming defect rate climbs over several months | Planted (first slice) |
| 2 | A work center with creeping cycle times | Not yet (needs `work_order_operation`) |
| 3 | A site with seasonal on-time delivery dips | Not yet (needs `delivery`) |
| 4 | A part family with an elevated repair-return rate | Not yet (needs `repair_order`) |

The injected data-quality problems are listed in section D, and the ways rows change after they are inserted are in section C.

---

## 1. Supplier defect rate climbs

**Supplier:** `SUP-1001`, Ridgeline Precision Machining (USA, machined parts). It sells to all three of its eligible sites (CHI, WIC, QUE) and gets twice the normal PO volume, so it has roughly 80 to 135 receipts a quarter and the trend is not lost in noise.

**Shape** (by `receipt.received_date`):

- **Baseline, Dec 2023 to Feb 2025:** about 5% of receipts have any defect, the same as other suppliers.
- **Climb, Mar 2025 to Dec 2025:** the chance rises in a straight line from 5% to 30%. The share of units defective in a bad receipt also rises, from 1-8% to 4-20%.
- **Plateau, from Jan 2026:** it stays around 30% for the rest of the timeline. Nothing fixes it.
- **Defect mix:** as the rate climbs, defects shift toward the `dimensional` category (DIM-001 out of tolerance, DIM-004 hole position, DIM-005 flatness and runout). In 2026 about 88% of its defect rows are dimensional, against about 60% before the climb. The story is tool wear or a process change at the supplier's machine shop.

- **Quality reacts late:** Ridgeline's `qualification_status` goes from `approved` to `conditional` on 2026-10-12 and to `probation` on 2026-11-16 (see C3). Only the original supplier row changes; the `RIDG-01` duplicate stays `approved`.

All other suppliers stay flat, between 3% and 7% depending on the supplier, with no trend.

**Watch out:** from September 2024, Wichita's POs for this supplier go to a duplicate supplier row, `RIDG-01` "RIDGELINE PRECISION MACH." (see D2). Grouping by `supplier_code` splits the trend across two rows. It is only fully visible after the two are merged.

**Where it shows up:**

- `inspection_defect` rows per incoming `inspection`, and their `qty_defective`
- `inspection.result` (`fail` or `rework` more often)
- `receipt.qty_rejected` (the units dispositioned `scrap` or `return_to_vendor`)

**Expected result (seed 42, SUP-1001 and RIDG-01 combined):**

| Quarter | SUP-1001 receipts | % with defects | Defective units per 1,000 | Other suppliers % with defects |
|---|---|---|---|---|
| 2024-Q3 | 89 | 5.6% | 3.0 | 4.7% |
| 2025-Q1 | 90 | 5.6% | 3.1 | 3.7% |
| 2025-Q2 | 125 | 8.8% | 7.3 | 4.7% |
| 2025-Q3 | 78 | 12.8% | 16.5 | 6.4% |
| 2025-Q4 | 103 | 26.2% | 30.2 | 4.1% |
| 2026-Q1 | 89 | 28.1% | 35.5 | 2.8% |
| 2026-Q2 | 133 | 31.6% | 36.7 | 5.5% |
| 2026-Q3 | 79 | 29.1% | 53.3 | 4.1% |

Before the climb it averages 3.3% of receipts with defects. After it, 31.3%. Other suppliers average 4.6% over the whole period. A single quarter can swing several points from noise at this volume (2023-Q4 has only one month and 28 receipts), so a dashboard should not over-read one quarter.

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
| D5 | `inspection` | `result` outside the accepted set | 3% of inspections use `PASSED`, `P`, `Pass`, `OK`, `FAILED`, `F`, `Fail`, `REJ`, `REWORK`, `RW` or `Rework`. SQL Server's default collation ignores case, so `Pass` groups with `pass` there but not in BigQuery. | 265 |
| D6 | `inspection` | Null `inspector_code` | 2% of inspections | 176 |
| D7 | `receipt`, `inspection`, `inspection_defect` | Late-arriving rows | 2% of receipts are keyed in 10 to 75 days after `received_date`. Their inspection and defect rows are created after that too. An incremental load on `modified_date` picks them up late, in a batch for a period that was already loaded. With daily ticks they arrive in the tick for the day they were keyed in. | 152 receipts |
| D8 | all tables | Audit times are UTC, event times are local | `created_date` and `modified_date` are UTC, like `SYSUTCDATETIME()`. `received_date`, `inspection_date` and `order_date` are the site's local time. Hamburg is 1 hour ahead of UTC and the American sites 6 hours behind, so a Chicago inspection keyed after 6 PM local has a `created_date` on the next UTC day, and a Hamburg `inspection_date` can read later than its `created_date`. (Fixed offsets, no daylight saving.) | All rows |

**D2 duplicate suppliers:**

| Original | Duplicate code | Duplicate name | Used by | From | Until |
|---|---|---|---|---|---|
| SUP-1001 Ridgeline Precision Machining | `RIDG-01` | RIDGELINE PRECISION MACH. | WIC | 2024-09-01 | (still in use) |
| SUP-1003 Northfield Fastener Co. | `SUP-1003` (same code) | Northfield Fastener Company | QUE | 2024-04-15 | (still in use) |
| SUP-1015 Hanseatische Praezisionsteile GmbH | `HPT-4410` | Hanseatische Praezisionsteile | CHI | 2025-06-02 | (still in use) |
| SUP-1022 Bluewater Electronic Assemblies | `SUP-1022B` | Blue Water Electronic Assemblies Inc | CHI | 2025-01-06 | 2026-10-20, then soft-deleted (C2) |

The SUP-1001 duplicate is deliberate: the planted defect climb (pattern 1) is only fully visible after deduplication.

---

## C. Changes over time

Rows change after they are inserted, the way a live ERP does. These are what make the `modified_date` watermark, soft-delete handling and dbt snapshots worth testing. Each change sets `modified_date` to the moment it happened, and arrives in that day's tick.

| # | Table | Change | Detail | Count (seed 42, through 2026-11-30) |
|---|---|---|---|---|
| C1 | `purchase_order` | PO closes | `status` goes from `open` to `closed` when the last receipt is keyed in. `modified_date` is that receipt's `created_date`. | 2,747 closed, 208 open |
| C2 | `purchase_order`, `purchase_order_line`, `supplier` | Soft deletes | About 1% of POs are entered in error and soft-deleted (`is_deleted` = 1) with their lines 1 to 5 days later. They never get receipts. The `SUP-1022B` duplicate supplier is soft-deleted on 2026-10-20, but its old POs still point at it, so dbt must not drop deleted suppliers before joining. | 46 POs, 92 lines, 1 supplier |
| C3 | `supplier` | Master data changes | Ridgeline's `qualification_status`: `conditional` on 2026-10-12, `probation` on 2026-11-16. Plus 3 random `payment_terms` changes a year. The Ridgeline changes come after the default backfill cutoff (2026-09-30), so they arrive through daily ticks and a dbt snapshot can record the history. | 2 status changes, plus the terms changes |
| C4 | `receipt` | Rejections posted | `qty_rejected` starts at 0 and is updated when the inspection posts scrap or return-to-vendor quantities. | Every receipt with rejections |
| C5 | `receipt`, `inspection` | Pending inspection | A receipt can be in the system before its inspection. At the end of 2026-11-30, 19 receipts are still waiting. | 19 |

Not in yet: dirty data for tables outside this slice (dates on `sales_order` and `delivery`, `repair_order` serials, missing `actual_end` on `work_order_operation`).
