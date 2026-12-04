# Planted Patterns

This is the answer key for the generated data. Each entry says what was planted, where it lives, how big it is, and how to confirm the pipeline recovers it. If a dashboard can't find one of these, either the pipeline or the generator is wrong.

All numbers below are for the default run (`python generator/generate.py`, seed 42). Other seeds give the same shape with different noise.

| # | Pattern | Status |
|---|---|---|
| 1 | A supplier whose incoming defect rate climbs over several months | Planted (first slice) |
| 2 | A work center with creeping cycle times | Not yet (needs `work_order_operation`) |
| 3 | A site with seasonal on-time delivery dips | Not yet (needs `delivery`) |
| 4 | A part family with an elevated repair-return rate | Not yet (needs `repair_order`) |

Injected data-quality problems (source_erd.md section 5) will be logged here too as they are added. So far only one is in: `purchase_order.order_date` is text, `DD.MM.YYYY` at Hamburg (HAM) and `MM/DD/YYYY` at every other site, because the DDL calls for it.

---

## 1. Supplier defect rate climbs

**Supplier:** `SUP-1001`, Ridgeline Precision Machining (USA, machined parts). It sells to all three of its eligible sites (WAB, WIC, QRO) and gets twice the normal PO volume, so it has roughly 60 to 130 receipts a quarter and the trend is not lost in noise.

**Shape** (by `receipt.received_date`):

- **Baseline, Dec 2023 to Feb 2025:** about 5% of receipts have any defect, the same as other suppliers.
- **Climb, Mar 2025 to Dec 2025:** the chance rises in a straight line from 5% to 30%. The share of units defective in a bad receipt also rises, from 1-8% to 4-20%.
- **Plateau, Jan 2026 to Nov 2026:** it stays around 30%. Nothing fixes it within the data.
- **Defect mix:** as the rate climbs, defects shift toward the `dimensional` category (DIM-001 out of tolerance, DIM-004 hole position, DIM-005 flatness and runout). In 2026 about 90% of its defect rows are dimensional, against about 60% before the climb. The story is tool wear or a process change at the supplier's machine shop.

All other suppliers stay flat, between 3% and 7% depending on the supplier, with no trend.

**Where it shows up:**

- `inspection_defect` rows per incoming `inspection`, and their `qty_defective`
- `inspection.result` (`fail` or `rework` more often)
- `receipt.qty_rejected` (the units dispositioned `scrap` or `return_to_vendor`)

**Expected result (seed 42):**

| Quarter | SUP-1001 receipts | % with defects | Defective units per 1,000 | Other suppliers % with defects |
|---|---|---|---|---|
| 2024-Q1 | 126 | 6.3% | 4.1 | 5.5% |
| 2024-Q3 | 134 | 4.5% | 1.8 | 4.7% |
| 2025-Q1 | 88 | 9.1% | 4.4 | 4.7% |
| 2025-Q3 | 61 | 21.3% | 19.1 | 3.2% |
| 2025-Q4 | 95 | 25.3% | 33.4 | 3.3% |
| 2026-Q2 | 79 | 36.7% | 53.6 | 5.3% |
| 2026-Q3 | 82 | 31.7% | 40.3 | 3.8% |

Before the climb it averages 6.1% of receipts with defects. After it, 30.7%. Other suppliers average 4.3% over the whole period. (2024-Q4 reads 10.2% by chance, which is ordinary noise at this volume and a good test that a dashboard doesn't over-read one quarter.)

**How to check it:**

- From the CSVs: `python generator/check_patterns.py` prints the full quarterly table and fails if the climb is not at least 3 times the baseline.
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
WHERE sup.supplier_code = 'SUP-1001'
GROUP BY DATEFROMPARTS(YEAR(r.received_date), (DATEPART(QUARTER, r.received_date) - 1) * 3 + 1, 1)
ORDER BY quarter_start;
```

**Settings:** `CLIMBING_SUPPLIER_CODE`, `CLIMB_START`, `CLIMB_END`, `CLIMB_PEAK_DEFECT_PROB`, `CLIMB_PEAK_FRACTION`, `CLIMB_DOMINANT_CATEGORY` and `CLIMBING_SUPPLIER_VOLUME` in `generator/config.py`. If any of these change, update this entry.

**Later, end to end:** once `component_usage` exists (Tier 2), receipts from SUP-1001's bad period should be traceable into production lots, so the same trend can show up downstream in in-process and final-test failures.
