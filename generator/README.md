# Data generator

Generates source data for the `wabash_source` SQL Server database. It currently covers the first vertical slice: `site`, `work_center`, `supplier`, `defect_code`, `part`, `purchase_order`, `purchase_order_line`, `receipt`, `inspection` and `inspection_defect`.

The generator uses only the Python standard library (3.10+), so there is nothing to install to run it.

## Two modes: backfill and tick

The generator plays out one fixed timeline for a seed, from `START_DATE` (2023-12-01) to `SIM_END` (2027-12-31). Rows get keyed in, and some change later: POs close, mistakes get soft-deleted, supplier details change. Then it cuts that timeline by day:

- **`backfill --through D`**: every row in the source system at the end of day D, as it stood then. This is the first big load.
- **`tick --date D`**: only the rows inserted or changed on day D, as they stood at the end of D. This is one day of new activity, like a nightly batch.

Because the timeline never changes, a backfill through D1 plus the ticks for every day after it up to D2 gives exactly the same data as a backfill through D2. The tests check this.

Days are UTC days, because `created_date` and `modified_date` are UTC (see D8 in the planted-patterns doc). A tick never contains a timestamp after its day.

## Run it

From the repo root, with the SQL Server container up and the empty database built (`scripts\run_ddl.ps1`):

```powershell
# 1. Backfill: history through BACKFILL_THROUGH (2026-09-30), checked and loaded
powershell -ExecutionPolicy Bypass -File .\scripts\load_data.ps1

# 2. Ticks: apply each day after that, in order
powershell -ExecutionPolicy Bypass -File .\scripts\load_tick.ps1 -Date 2026-10-01 -Through 2026-11-30

# Later, one day at a time
powershell -ExecutionPolicy Bypass -File .\scripts\load_tick.ps1 -Date 2026-12-01
```

`load_data.ps1` replaces all slice data. `load_tick.ps1` inserts new rows and updates changed ones with `sql/load/apply_tick.sql`. Each day runs in one transaction. Re-running a day is safe and changes nothing. Apply days in order. If a day is skipped, its rows are missing, and a later day may fail with a foreign key error and roll back. Applying the missed day then fixes it.

To only write CSVs:

```powershell
python generator/generate.py backfill                          # generator/output/backfill/
python generator/generate.py backfill --through 2026-11-30
python generator/generate.py tick --date 2026-10-01            # generator/output/ticks/2026-10-01/
python generator/generate.py tick --date 2026-10-01 --through 2026-10-31
python generator/generate.py --seed 7 backfill                 # different noise, same patterns
python generator/check_patterns.py                             # planted-pattern table for the backfill
```

## Tests

```powershell
python -m pip install -r generator/requirements-dev.txt
python -m pytest generator/tests
```

`test_generator.py` checks a backfill: same seed gives the same files, foreign keys point at real rows, keys go up with `created_date` like a real IDENTITY column, no timestamp is in the future or out of order (PO line after PO, receipt after line, inspection after receipt, defect after inspection), closed POs carry their last receipt time, soft deletes are consistent, the planted pattern passes, and each kind of dirty data is present.

`test_ticks.py` checks the ticks: backfill plus ticks equals a later backfill, replaying old ticks changes nothing, the same seed and day give the same tick, a longer timeline doesn't change history, every row in a tick belongs to that day, new keys follow on from earlier ones, every kind of change shows up, and `sql/load/apply_tick.sql` is up to date.

## Files

| File | What it does |
|---|---|
| `config.py` | All settings: timeline, sites, suppliers, parts, defect codes, volumes, the planted-pattern knobs, dirty data and changes over time. Lines marked `GUESS` are unconfirmed first choices. |
| `generate.py` | Plays out the timeline and writes backfill or tick CSVs. Columns match the DDL exactly, including surrogate keys and `created_date` / `modified_date` / `is_deleted`. |
| `check_patterns.py` | Reads a backfill's CSVs and checks that each planted pattern is visible. Exits 1 if not. |
| `build_tick_sql.py` | Writes `sql/load/apply_tick.sql` from the column lists. Run it after changing a table's columns. |
| `tests/` | pytest checks of the rules above. |
| `output/` | Generated CSVs (git-ignored). |

## How the data is built

- **Master data** (sites, work centers, suppliers, defect codes, parts) is keyed in a month before history starts. Parts are all `buy` parts for now, grouped by commodity (machined, forging, fastener, and so on), and each supplier sells 4 to 10 parts of its commodity to 1 to 3 sites.
- **Purchase orders** arrive for each supplier and site pair at random intervals. POs are in the site's currency (USD, MXN or EUR). `order_date` is stored as text in the site's format. Each site numbers its POs in the order they were keyed.
- **Receipts** land near the promised date. Each supplier has its own on-time habit. About a quarter of PO lines arrive in 2 or 3 partial shipments.
- **Inspections:** every receipt gets exactly one `incoming` inspection 0 to 3 business days later, at the site's `RCV-INSP` work center. A receipt can be in the system a little before its inspection.
- **Defects:** each supplier has a chance that a receipt has any defects. A bad receipt gets 1 to 3 `inspection_defect` rows with codes that fit the commodity. Disposition follows severity and category. Units dispositioned `scrap` or `return_to_vendor` are posted to `receipt.qty_rejected`, and the inspection `result` is `fail`, `rework` or `pass` to match.
- **Changes over time:** POs close at their last receipt, about 1% of POs are entered in error and soft-deleted, a duplicate supplier is soft-deleted, and supplier status and payment terms change. See section C of the planted-patterns doc.
- **Audit columns:** `created_date` is when the row was keyed in (UTC). `modified_date` is its latest change, or `created_date` if it never changed. Keys go up with `created_date`.
- **Dirty data:** part numbers formatted per site with duplicate part rows, duplicate suppliers, nonstandard inspection results, null inspectors and late-arriving receipts. All of it is switched by `DIRTY_DATA` in `config.py` and listed in section D of the planted-patterns doc.
- **Randomness:** each supplier and site pair has its own random stream, seeded from the seed and the pair. That is why a longer timeline only adds to the end and never reshuffles earlier days.

Planted patterns and dirty data are documented in [docs/planted_patterns.md](../docs/planted_patterns.md).
