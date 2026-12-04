# Data generator

Generates source data for the `wabash_source` SQL Server database. It currently covers the first vertical slice: `site`, `work_center`, `supplier`, `defect_code`, `part`, `purchase_order`, `purchase_order_line`, `receipt`, `inspection` and `inspection_defect`.

The generator uses only the Python standard library (3.10+), so there is nothing to install.

## Run it

From the repo root, with the SQL Server container up and the DDL built (`scripts\run_ddl.ps1`):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\load_data.ps1
```

That generates the CSVs, checks the planted patterns, copies the CSVs into the container and bulk-loads them with `sql/load/load_slice.sql`. Rerunning replaces the slice data.

To generate without loading:

```powershell
python generator/generate.py               # seed 42, writes generator/output/*.csv
python generator/generate.py --seed 7      # different noise, same patterns
python generator/check_patterns.py         # prints the planted-pattern table
```

## Tests

```powershell
python -m pip install -r generator/requirements-dev.txt
python -m pytest generator/tests
```

The tests check that the same seed gives the same files, that every foreign key points at a real row, that no timestamp is in the future or out of order (PO line after PO, receipt after line, inspection after receipt, defect after inspection), that closed POs carry their last receipt time, that the planted pattern passes, and that each kind of dirty data is present.

## Files

| File | What it does |
|---|---|
| `config.py` | All settings: date range, sites, suppliers, parts, defect codes, volumes, and the planted-pattern knobs. Lines marked `GUESS` are unconfirmed first choices. |
| `generate.py` | Builds every row in memory and writes one CSV per table. Columns match the DDL exactly, including surrogate keys and `created_date` / `modified_date` / `is_deleted`. |
| `check_patterns.py` | Reads the CSVs and checks that each planted pattern is visible. Exits 1 if not. |
| `tests/` | pytest checks of the rules above. |
| `output/` | Generated CSVs (git-ignored). |

## How the data is built

- **Master data** (sites, work centers, suppliers, defect codes, parts) is created a month before history starts. Parts are all `buy` parts for now, grouped by commodity (machined, forging, fastener, and so on), and each supplier sells 4 to 10 parts of its commodity to 1 to 3 sites.
- **Purchase orders** arrive for each supplier and site pair at random intervals. POs are in the site's currency (USD, MXN or EUR). `order_date` is stored as text in the site's format.
- **Receipts** land near the promised date. Each supplier has its own on-time habit. About a quarter of PO lines arrive in 2 or 3 partial shipments.
- **Inspections:** every receipt gets exactly one `incoming` inspection 0 to 3 business days later, at the site's `RCV-INSP` work center. Receipts from the last day or two of history may not be inspected yet.
- **Defects:** each supplier has a chance that a receipt has any defects. A bad receipt gets 1 to 3 `inspection_defect` rows with codes that fit the commodity. Disposition follows severity and category. Units dispositioned `scrap` or `return_to_vendor` are written to `receipt.qty_rejected`, and the inspection `result` is `fail`, `rework` or `pass` to match.
- **Audit columns:** `created_date` is the event time plus a short delay. PO lines are created a couple of minutes after their PO. `modified_date` equals `created_date`, except a receipt updated with rejections (the inspection time) and a closed PO (its last receipt). Nothing is stamped after the end of history (`RUN_NOW` in `generate.py`), and the generator refuses to write files if anything is. `is_deleted` is 0.

- **Dirty data:** part numbers formatted per site with duplicate part rows, duplicate suppliers, nonstandard inspection results, null inspectors and late-arriving receipts. All of it is switched by `DIRTY_DATA` in `config.py` and listed in section D of the planted-patterns doc.

Planted patterns and dirty data are documented in [docs/planted_patterns.md](../docs/planted_patterns.md).
