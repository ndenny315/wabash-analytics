"""Settings and reference data for the Wabash Dynamics source-data generator.

Everything a person might want to tune lives here. Lines marked GUESS are
first-version choices that have not been confirmed yet; change them freely.
"""

from datetime import date

# ---------------------------------------------------------------------------
# Run settings
# ---------------------------------------------------------------------------
DEFAULT_SEED = 42

# Time model. The generator simulates one fixed timeline from START_DATE to
# SIM_END, then slices it by the day each row was keyed in (created_date) or
# changed (modified_date):
#   backfill --through D   everything in the source system as of the end of day D
#   tick --date D          only the rows inserted or changed on day D
# Because the timeline never changes, backfill(D1) plus ticks D1+1 .. D2 gives
# exactly backfill(D2).
START_DATE = date(2023, 12, 1)          # first day of history (3 years, source_erd.md Q3)
HISTORY_END = date(2026, 11, 30)        # 36 full months; the doc's numbers use this
BACKFILL_THROUGH = date(2026, 9, 30)    # default backfill cutoff; ticks pick up from here
SIM_END = date(2027, 12, 31)            # last day a tick can be generated for

# ---------------------------------------------------------------------------
# Sites. Four logical sources in one physical database (source_erd.md, decision 7).
# po_format: how each site's ERP formats PO numbers ("systems disagree" story).
# date_format: how order_date is stored as text (Hamburg DD.MM.YYYY, others MM/DD/YYYY).
# part_format: how each site writes part numbers (DQ, see DIRTY DATA below).
# utc_offset: hours to add to local time to get UTC. Work happens in local time,
#   but created_date / modified_date are UTC like SYSUTCDATETIME().
#   GUESS: standard-time offsets all year (no daylight saving).
# ---------------------------------------------------------------------------
SITES = [
    dict(site_code="CHI", site_name="Chicago Plant", city="Chicago", country="USA",
         currency_code="USD", timezone="America/Chicago",
         po_format="PO-{yy}-{seq:05d}", date_format="%m/%d/%Y", part_format="dashed",
         utc_offset=6, po_volume=1.0),
    dict(site_code="WIC", site_name="Wichita Repair Center", city="Wichita", country="USA",
         currency_code="USD", timezone="America/Chicago",
         po_format="WIC{seq:06d}", date_format="%m/%d/%Y", part_format="dashed",
         utc_offset=6, po_volume=0.6),
    dict(site_code="QUE", site_name="Queretaro Plant", city="Queretaro", country="Mexico",
         currency_code="MXN", timezone="America/Mexico_City",
         po_format="QUE/PO/{seq:05d}", date_format="%m/%d/%Y", part_format="spaced",
         utc_offset=6, po_volume=0.8),
    dict(site_code="HAM", site_name="Hamburg Plant", city="Hamburg", country="Germany",
         currency_code="EUR", timezone="Europe/Berlin",
         po_format="45{seq:08d}", date_format="%d.%m.%Y", part_format="compact_lower",
         utc_offset=-1, po_volume=0.8),
]

# GUESS: fixed FX for converting a USD base price into the site's currency.
# fx_rate is a Tier 2 table, so no daily rates yet.
FX_FROM_USD = {"USD": 1.0, "MXN": 18.0, "EUR": 0.92}

# ---------------------------------------------------------------------------
# Work centers. Incoming inspection needs a work_center_id.
# GUESS: receiving inspection is a "test"-type work center at every site,
# since wc_type has no "inspection" value. The other centers are created now
# so later slices (work orders, repairs) can use them.
# ---------------------------------------------------------------------------
WORK_CENTERS = [
    # (wc_code, wc_name, wc_type, rated_hours_per_day)
    ("RCV-INSP", "Receiving Inspection", "test", 16.0),
    ("MACH-01", "CNC Machining Cell 1", "machining", 20.0),
    ("MACH-02", "CNC Machining Cell 2", "machining", 20.0),
    ("ASSY-01", "Final Assembly", "assembly", 16.0),
    ("ELEC-01", "Electronics Assembly", "electronics", 16.0),
    ("TEST-01", "Functional Test", "test", 16.0),
]
SITE_EXTRA_WORK_CENTERS = {
    "WIC": [("REP-01", "Repair and Overhaul Bay", "repair", 16.0)],
    "HAM": [("REP-01", "Repair and Overhaul Bay", "repair", 16.0)],
}

# ---------------------------------------------------------------------------
# Suppliers. All names are invented.
# commodity decides which parts a supplier can sell.
# base_defect_prob: chance that a receipt contains any defects (no trend).
# ---------------------------------------------------------------------------
SUPPLIERS = [
    # code, name, country, currency, commodity, base_defect_prob
    ("SUP-1001", "Ridgeline Precision Machining", "USA", "USD", "machined", 0.05),
    ("SUP-1002", "Calloway Forge and Casting", "USA", "USD", "forging", 0.06),
    ("SUP-1003", "Northfield Fastener Co.", "USA", "USD", "fastener", 0.03),
    ("SUP-1004", "Brennan Hydraulics", "USA", "USD", "hydraulic", 0.05),
    ("SUP-1005", "Tri-County Seal and Gasket", "USA", "USD", "seal", 0.04),
    ("SUP-1006", "Kestrel Electronics", "USA", "USD", "electronic", 0.04),
    ("SUP-1007", "Halvorsen Bearing Works", "USA", "USD", "bearing", 0.03),
    ("SUP-1008", "Summit Wire and Cable", "USA", "USD", "harness", 0.05),
    ("SUP-1009", "Ostrander Aero Machining", "USA", "USD", "machined", 0.06),
    ("SUP-1010", "Prairie Composite Structures", "USA", "USD", "composite", 0.07),
    ("SUP-1011", "Aceros Industriales del Bajio", "Mexico", "MXN", "forging", 0.07),
    ("SUP-1012", "Maquinados Precisos de Queretaro", "Mexico", "MXN", "machined", 0.06),
    ("SUP-1013", "Tornilleria Norte", "Mexico", "MXN", "fastener", 0.04),
    ("SUP-1014", "Arneses Electricos Celaya", "Mexico", "MXN", "harness", 0.06),
    ("SUP-1015", "Hanseatische Praezisionsteile GmbH", "Germany", "EUR", "machined", 0.03),
    ("SUP-1016", "Elbtal Hydraulik GmbH", "Germany", "EUR", "hydraulic", 0.04),
    ("SUP-1017", "Nordlicht Elektronik AG", "Germany", "EUR", "electronic", 0.03),
    ("SUP-1018", "Weser Dichtungstechnik GmbH", "Germany", "EUR", "seal", 0.04),
    ("SUP-1019", "Bergmann Lager KG", "Germany", "EUR", "bearing", 0.03),
    ("SUP-1020", "Lindqvist Verbundwerkstoffe GmbH", "Germany", "EUR", "composite", 0.06),
    ("SUP-1021", "Granite State Castings", "USA", "USD", "forging", 0.05),
    ("SUP-1022", "Bluewater Electronic Assemblies", "USA", "USD", "electronic", 0.05),
    ("SUP-1023", "Copperline Harness Systems", "USA", "USD", "harness", 0.04),
    ("SUP-1024", "Midland Fastening Solutions", "USA", "USD", "fastener", 0.03),
]
PAYMENT_TERMS = ["Net 30", "Net 45", "Net 60", "2/10 Net 30"]

# Which sites buy from suppliers in each country. A supplier serves 1-3 sites.
# GUESS: domestic suppliers mostly serve sites in their own country.
COUNTRY_SITE_AFFINITY = {
    "USA": ["CHI", "WIC", "QUE"],
    "Mexico": ["QUE", "CHI"],
    "Germany": ["HAM", "CHI"],
}

# ---------------------------------------------------------------------------
# Commodities -> purchased ("buy") parts.
# prefix feeds part_number (e.g. MCH-1001). qty_range is units per PO line.
# product_lines: which product lines the parts belong to.
# ---------------------------------------------------------------------------
COMMODITIES = {
    "machined":   dict(prefix="MCH", n_parts=30, price=(80, 2500), qty=(5, 80), uom="EA",
                       nouns=["Actuator Housing", "Piston Rod", "Bracket", "Torque Arm",
                              "Valve Body", "End Cap", "Clevis", "Bushing Sleeve"]),
    "forging":    dict(prefix="FRG", n_parts=14, price=(300, 6000), qty=(2, 30), uom="EA",
                       nouns=["Trunnion Forging", "Axle Forging", "Side Brace Casting",
                              "Torque Link Forging", "Lug Forging"]),
    "fastener":   dict(prefix="FST", n_parts=24, price=(0.4, 25), qty=(200, 5000), uom="EA",
                       nouns=["Hex Bolt", "Lock Nut", "Rivet", "Washer", "Cotter Pin", "Shear Pin"]),
    "hydraulic":  dict(prefix="HYD", n_parts=16, price=(150, 4000), qty=(4, 60), uom="EA",
                       nouns=["Servo Valve", "Check Valve", "Hydraulic Fitting",
                              "Accumulator", "Hose Assembly"]),
    "seal":       dict(prefix="SEL", n_parts=16, price=(1, 60), qty=(100, 2000), uom="EA",
                       nouns=["O-Ring", "Rod Seal", "Wiper Seal", "Gasket", "Backup Ring"]),
    "electronic": dict(prefix="ELC", n_parts=18, price=(20, 3000), qty=(10, 300), uom="EA",
                       nouns=["Position Sensor", "Control Board", "Connector",
                              "Proximity Sensor", "Motor Driver"]),
    "bearing":    dict(prefix="BRG", n_parts=12, price=(15, 900), qty=(20, 400), uom="EA",
                       nouns=["Spherical Bearing", "Roller Bearing", "Needle Bearing", "Rod End"]),
    "harness":    dict(prefix="HRN", n_parts=12, price=(60, 1800), qty=(5, 100), uom="EA",
                       nouns=["Wire Harness", "Cable Assembly", "Sensor Lead"]),
    "composite":  dict(prefix="CMP", n_parts=10, price=(200, 5000), qty=(2, 40), uom="EA",
                       nouns=["Fairing Panel", "Access Door", "Composite Bracket"]),
}
PRODUCT_LINE_WEIGHTS = {"flight_control": 0.5, "landing_gear": 0.4, "repair": 0.1}

# ---------------------------------------------------------------------------
# Defect codes. category must match the DDL check constraint.
# commodity_bias: which commodities tend to show this defect.
# ---------------------------------------------------------------------------
DEFECT_CODES = [
    # code, description, category, default_severity, commodity_bias
    ("DIM-001", "Dimension out of tolerance", "dimensional", "major", ["machined", "forging", "composite"]),
    ("DIM-002", "Thread form nonconforming", "dimensional", "major", ["fastener", "machined", "hydraulic"]),
    ("DIM-003", "Surface finish out of spec", "dimensional", "minor", ["machined", "bearing"]),
    ("DIM-004", "Hole position out of tolerance", "dimensional", "major", ["machined", "composite"]),
    ("DIM-005", "Flatness / runout out of spec", "dimensional", "major", ["machined", "bearing"]),
    ("MAT-001", "Wrong material or alloy", "material", "critical", ["forging", "fastener", "machined"]),
    ("MAT-002", "Hardness out of range", "material", "major", ["forging", "fastener", "bearing"]),
    ("MAT-003", "Porosity / inclusion", "material", "major", ["forging", "composite"]),
    ("MAT-004", "Corrosion present", "material", "minor", ["fastener", "bearing", "hydraulic"]),
    ("MAT-005", "Delamination", "material", "critical", ["composite"]),
    ("MAT-006", "Seal compound out of spec", "material", "major", ["seal"]),
    ("ELE-001", "Failed continuity test", "electrical", "major", ["harness", "electronic"]),
    ("ELE-002", "Insulation resistance low", "electrical", "major", ["harness", "electronic"]),
    ("ELE-003", "Component out of tolerance", "electrical", "major", ["electronic"]),
    ("ELE-004", "Connector pin damage", "electrical", "minor", ["harness", "electronic"]),
    ("COS-001", "Scratch or ding", "cosmetic", "minor", ["machined", "composite", "hydraulic"]),
    ("COS-002", "Paint / coating defect", "cosmetic", "minor", ["machined", "forging", "composite"]),
    ("COS-003", "Packaging damage", "cosmetic", "minor", ["seal", "electronic", "bearing", "fastener"]),
    ("DOC-001", "Missing certificate of conformance", "documentation", "major", None),
    ("DOC-002", "Wrong revision supplied", "documentation", "major", None),
    ("DOC-003", "Lot traceability missing", "documentation", "minor", None),
]

# ---------------------------------------------------------------------------
# Procurement volume.
# GUESS: tuned so the 3-year run gives ~10k receipts, in line with
# 5-8k serial numbers a year downstream.
# ---------------------------------------------------------------------------
MEAN_DAYS_BETWEEN_POS = 14          # per supplier-site pair, before site po_volume scaling
LINES_PER_PO = (1, 4)
PARTS_PER_SUPPLIER = (4, 10)
LEAD_TIME_DAYS = (21, 90)
PARTIAL_RECEIPT_PROB = 0.25         # chance a PO line arrives in 2-3 shipments
INSPECTORS_PER_SITE = 6

# ---------------------------------------------------------------------------
# Planted pattern 1: one supplier's incoming defect rate climbs over several months.
# See docs/planted_patterns.md. Dates are the receipt's received_date.
# ---------------------------------------------------------------------------
CLIMBING_SUPPLIER_CODE = "SUP-1001"        # Ridgeline Precision Machining
CLIMB_START = date(2025, 3, 1)             # flat baseline before this
CLIMB_END = date(2025, 12, 31)             # elevated plateau after this
CLIMB_PEAK_DEFECT_PROB = 0.30              # vs base 0.05 for this supplier
CLIMB_PEAK_FRACTION = (0.04, 0.20)         # share of a bad receipt's units that are defective, at peak
CLIMB_DOMINANT_CATEGORY = "dimensional"    # defect mix shifts toward this category as rate climbs
CLIMBING_SUPPLIER_VOLUME = 2.0             # extra PO volume so the trend is statistically clear

# Normal (non-trend) share of a bad receipt's units that are defective.
BASE_DEFECTIVE_FRACTION = (0.01, 0.08)

# ---------------------------------------------------------------------------
# DIRTY DATA (source_erd.md section 5). Logged in docs/planted_patterns.md.
# Set DIRTY_DATA = False for a clean run.
# ---------------------------------------------------------------------------
DIRTY_DATA = True

# Part numbers: each site writes them its own way, and a site that does not
# share the canonical format gets its own duplicate part row for the same item.
#   dashed:        MCH-1001  (CHI and WIC share these rows)
#   spaced:        MCH 1001  (QUE)
#   compact_lower: mch1001   (HAM)

# Suppliers entered twice. From start_date, the named site's POs use the
# duplicate row instead of the original. If retired is set, someone spots the
# duplicate that day, soft-deletes it (is_deleted = 1) and the site goes back
# to the original row. Old POs still point at the deleted row.
# (original code, duplicate code, duplicate name, site, start_date, retired)
SUPPLIER_DUPLICATES = [
    ("SUP-1001", "RIDG-01", "RIDGELINE PRECISION MACH.", "WIC", date(2024, 9, 1), None),
    ("SUP-1003", "SUP-1003", "Northfield Fastener Company", "QUE", date(2024, 4, 15), None),
    ("SUP-1015", "HPT-4410", "Hanseatische Praezisionsteile", "CHI", date(2025, 6, 2), None),
    ("SUP-1022", "SUP-1022B", "Blue Water Electronic Assemblies Inc", "CHI", date(2025, 1, 6),
     date(2026, 10, 20)),
]

# inspection.result written outside the accepted set (pass / fail / rework).
NONSTANDARD_RESULT_PROB = 0.03
NONSTANDARD_RESULTS = {
    "pass": ["PASSED", "P", "Pass", "OK"],
    "fail": ["FAILED", "F", "Fail", "REJ"],
    "rework": ["REWORK", "RW", "Rework"],
}

# inspection.inspector_code left null.
NULL_INSPECTOR_PROB = 0.02

# Late-arriving receipts: the receipt (and its inspection) is keyed in long
# after the goods arrived, so created_date is well after received_date.
LATE_ARRIVING_PROB = 0.02
LATE_ARRIVING_DAYS = (10, 75)

# ---------------------------------------------------------------------------
# CHANGES OVER TIME. These make rows change after they are inserted, so the
# incremental loads (modified_date watermark) and dbt snapshots have work to do.
# ---------------------------------------------------------------------------
# Supplier qualification_status changes (original supplier row only; the
# RIDG-01 duplicate is not updated, which is realistic). Quality reacts to the
# Ridgeline climb late, after the default backfill cutoff, so the change history
# arrives through daily ticks and a dbt snapshot can capture it.
SUPPLIER_STATUS_CHANGES = [
    ("SUP-1001", date(2026, 10, 12), "conditional"),
    ("SUP-1001", date(2026, 11, 16), "probation"),
]
# Random payment_terms changes on original supplier rows, per calendar year.
PAYMENT_TERMS_CHANGES_PER_YEAR = 3

# POs entered in error: a buyer keys a PO, notices the mistake a few days later
# and soft-deletes the PO and its lines (is_deleted = 1). They never get receipts.
ERROR_PO_PROB = 0.01
ERROR_PO_DELETE_AFTER_DAYS = (1, 5)
