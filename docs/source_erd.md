# Wabash Dynamics: Source Database Design

This document describes the design of the simulated plant/ERP database that feeds my analytics platform. It lists the entities I'm modeling, how they relate, and the design decisions I made along the way. It's version 0.2, so I expect to revise it as I build the data generator and discover what doesn't work.

The source database is intentionally **normalized and transactional**, the way a real plant system would be. The star schema used for reporting is a separate design, and dbt will build it from these tables.

## Conventions

- **Naming:** `snake_case`, singular table names, surrogate integer primary keys named `<table>_id`.
- **Audit columns:** every table has `created_date` and `modified_date` (DATETIME2). `modified_date` is the watermark my Airflow incremental loads will use. I left these columns out of the diagram to keep it readable.
- **Currency:** monetary columns are stored in the originating site's or supplier's currency alongside a `currency_code`. Conversion to a common currency happens in dbt using `fx_rate`.
- **Business keys:** any human-facing code (`part_number`, `po_number`, etc.) is stored separately from the surrogate key. Business keys are where I'll inject most of the deliberate data-quality problems (section 5).
- **Tiers:** Tier 1 is the thin vertical slice I'll build first. Tier 2 gets added once the slice works end to end.

---

## 1. Entity list

### Reference and master data

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `site` | One row per plant | site_code, site_name, city, country, currency_code, timezone | 1 |
| `work_center` | One row per work center within a site | site_id, wc_code, wc_name, wc_type (machining, assembly, test, electronics, repair), rated_hours_per_day | 1 |
| `supplier` | One row per supplier | supplier_code, supplier_name, country, currency_code, payment_terms, qualification_status | 1 |
| `customer` | One row per customer | customer_code, customer_name, customer_type (airline, OEM, operator, MRO), country, currency_code | 1 |
| `part` | One row per part number and revision | part_number, revision, description, part_type (make / buy), product_line (flight control, landing gear, repair), uom, standard_cost, status | 1 |
| `bom_line` | One row per parent/component pair per effective period | parent_part_id, component_part_id, qty_per, effective_from, effective_to. Self-references `part` to support multi-level BOM explosion | 1 |
| `part_supplier` | One row per approved part/supplier source | part_id, supplier_id, supplier_part_number, lead_time_days, unit_price, currency_code | 2 |
| `defect_code` | One row per defect code | defect_code, description, category (dimensional, material, electrical, cosmetic, documentation), default_severity | 1 |
| `fx_rate` | One row per currency pair per day | rate_date, from_currency, to_currency, rate | 2 |

### Procurement

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `purchase_order` | One row per PO | po_number, supplier_id, site_id, order_date, currency_code, status | 1 |
| `purchase_order_line` | One row per PO line | po_id, line_no, part_id, qty_ordered, unit_price, promised_date | 1 |
| `receipt` | One row per goods receipt against a PO line | po_line_id, received_date, qty_received, qty_rejected, supplier_lot_number | 1 |

### Production

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `work_order` | One row per production work order | work_order_number, site_id, part_id, qty_planned, status, planned_start, planned_end, actual_start, actual_end | 1 |
| `work_order_operation` | One row per routing step per work order | work_order_id, work_center_id, op_sequence, planned_hours, actual_start, actual_end. Source of cycle time | 1 |
| `production_lot` | One row per lot produced from a work order | work_order_id, lot_number, qty_produced, produced_date | 1 |
| `serial_number` | One row per serialized unit | lot_id, part_id, serial_no, status, manufactured_date | 1 |
| `component_usage` | One row per component lot consumed into a production lot | lot_id, component_part_id, receipt_id, qty_used. Gives traceability from a finished unit back to a supplier receipt | 2 |

### Quality

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `inspection` | One row per inspection event | inspection_type (incoming, in_process, final_test), serial_id / lot_id / receipt_id (exactly one populated), work_center_id, inspection_date, result (pass / fail / rework), inspector_code | 1 |
| `inspection_defect` | One row per defect found in an inspection | inspection_id, defect_code_id, severity, qty_defective, disposition (scrap, rework, use-as-is, return-to-vendor) | 1 |

### Sales and delivery

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `sales_order` | One row per customer order | so_number, customer_id, site_id, order_date, currency_code, status | 1 |
| `sales_order_line` | One row per order line | sales_order_id, line_no, part_id, qty_ordered, unit_price, requested_date, promised_date | 1 |
| `delivery` | One row per shipment against an order line (partial shipments allowed) | so_line_id, ship_date, delivered_date, qty_shipped, carrier | 1 |

### Repair and overhaul

| Table | Grain | Key columns / notes | Tier |
|---|---|---|---|
| `repair_order` | One row per unit received for repair | repair_number, customer_id, site_id, serial_id (nullable, since the unit may not be Wabash-built), received_date, promised_date, completed_date, shipped_date, repair_type (repair / overhaul / refurb), root_cause, total_cost, currency_code, status | 1 |
| `repair_line` | One row per labor or material line on a repair order | repair_order_id, line_type (labor / part), part_id (nullable), work_center_id, qty_or_hours, cost | 2 |

**Counts:** 24 tables total, 17 in Tier 1. My plan is to trace one slice (`supplier` → `receipt` → `inspection` → `inspection_defect`) all the way to a dashboard before adding Tier 2.

---

## 2. Source ERD

```mermaid
erDiagram
    SITE ||--o{ WORK_CENTER : has
    SITE ||--o{ WORK_ORDER : runs
    SITE ||--o{ PURCHASE_ORDER : buys_for
    SITE ||--o{ SALES_ORDER : sells_from
    SITE ||--o{ REPAIR_ORDER : repairs_at

    SUPPLIER ||--o{ PURCHASE_ORDER : receives
    SUPPLIER ||--o{ PART_SUPPLIER : approved_for
    CUSTOMER ||--o{ SALES_ORDER : places
    CUSTOMER ||--o{ REPAIR_ORDER : sends

    PART ||--o{ BOM_LINE : parent_of
    PART ||--o{ BOM_LINE : component_in
    PART ||--o{ PART_SUPPLIER : sourced_via
    PART ||--o{ PURCHASE_ORDER_LINE : ordered_as
    PART ||--o{ WORK_ORDER : built_by
    PART ||--o{ SALES_ORDER_LINE : sold_as
    PART ||--o{ SERIAL_NUMBER : serialized_as
    PART ||--o{ REPAIR_LINE : consumed_in

    PURCHASE_ORDER ||--|{ PURCHASE_ORDER_LINE : contains
    PURCHASE_ORDER_LINE ||--o{ RECEIPT : fulfilled_by
    RECEIPT ||--o{ COMPONENT_USAGE : consumed_via
    RECEIPT ||--o{ INSPECTION : incoming_check

    WORK_ORDER ||--|{ WORK_ORDER_OPERATION : routed_through
    WORK_CENTER ||--o{ WORK_ORDER_OPERATION : performs
    WORK_ORDER ||--o{ PRODUCTION_LOT : yields
    PRODUCTION_LOT ||--o{ SERIAL_NUMBER : contains
    PRODUCTION_LOT ||--o{ COMPONENT_USAGE : consumes
    PRODUCTION_LOT ||--o{ INSPECTION : lot_check

    SERIAL_NUMBER ||--o{ INSPECTION : unit_test
    WORK_CENTER ||--o{ INSPECTION : performed_at
    INSPECTION ||--o{ INSPECTION_DEFECT : finds
    DEFECT_CODE ||--o{ INSPECTION_DEFECT : classifies

    SALES_ORDER ||--|{ SALES_ORDER_LINE : contains
    SALES_ORDER_LINE ||--o{ DELIVERY : shipped_as

    SERIAL_NUMBER ||--o{ REPAIR_ORDER : returned_as
    REPAIR_ORDER ||--o{ REPAIR_LINE : consists_of
    WORK_CENTER ||--o{ REPAIR_LINE : worked_at

    SITE {
        int site_id PK
        varchar site_code
        varchar site_name
        varchar city
        varchar country
        char currency_code
        varchar timezone
    }
    WORK_CENTER {
        int work_center_id PK
        int site_id FK
        varchar wc_code
        varchar wc_name
        varchar wc_type
        decimal rated_hours_per_day
    }
    SUPPLIER {
        int supplier_id PK
        varchar supplier_code
        varchar supplier_name
        varchar country
        char currency_code
        varchar payment_terms
        varchar qualification_status
    }
    CUSTOMER {
        int customer_id PK
        varchar customer_code
        varchar customer_name
        varchar customer_type
        varchar country
        char currency_code
    }
    PART {
        int part_id PK
        varchar part_number
        varchar revision
        varchar description
        varchar part_type
        varchar product_line
        varchar uom
        decimal standard_cost
        varchar status
    }
    BOM_LINE {
        int bom_line_id PK
        int parent_part_id FK
        int component_part_id FK
        decimal qty_per
        date effective_from
        date effective_to
    }
    PART_SUPPLIER {
        int part_supplier_id PK
        int part_id FK
        int supplier_id FK
        varchar supplier_part_number
        int lead_time_days
        decimal unit_price
        char currency_code
    }
    DEFECT_CODE {
        int defect_code_id PK
        varchar defect_code
        varchar description
        varchar category
        varchar default_severity
    }
    FX_RATE {
        int fx_rate_id PK
        date rate_date
        char from_currency
        char to_currency
        decimal rate
    }
    PURCHASE_ORDER {
        int po_id PK
        varchar po_number
        int supplier_id FK
        int site_id FK
        date order_date
        char currency_code
        varchar status
    }
    PURCHASE_ORDER_LINE {
        int po_line_id PK
        int po_id FK
        int line_no
        int part_id FK
        decimal qty_ordered
        decimal unit_price
        date promised_date
    }
    RECEIPT {
        int receipt_id PK
        int po_line_id FK
        date received_date
        decimal qty_received
        decimal qty_rejected
        varchar supplier_lot_number
    }
    WORK_ORDER {
        int work_order_id PK
        varchar work_order_number
        int site_id FK
        int part_id FK
        decimal qty_planned
        varchar status
        date planned_start
        date planned_end
        datetime actual_start
        datetime actual_end
    }
    WORK_ORDER_OPERATION {
        int operation_id PK
        int work_order_id FK
        int work_center_id FK
        int op_sequence
        decimal planned_hours
        datetime actual_start
        datetime actual_end
    }
    PRODUCTION_LOT {
        int lot_id PK
        int work_order_id FK
        varchar lot_number
        decimal qty_produced
        date produced_date
    }
    SERIAL_NUMBER {
        int serial_id PK
        int lot_id FK
        int part_id FK
        varchar serial_no
        varchar status
        date manufactured_date
    }
    COMPONENT_USAGE {
        int usage_id PK
        int lot_id FK
        int component_part_id FK
        int receipt_id FK
        decimal qty_used
    }
    INSPECTION {
        int inspection_id PK
        varchar inspection_type
        int serial_id FK "nullable"
        int lot_id FK "nullable"
        int receipt_id FK "nullable"
        int work_center_id FK
        datetime inspection_date
        varchar result
        varchar inspector_code
    }
    INSPECTION_DEFECT {
        int inspection_defect_id PK
        int inspection_id FK
        int defect_code_id FK
        varchar severity
        int qty_defective
        varchar disposition
    }
    SALES_ORDER {
        int sales_order_id PK
        varchar so_number
        int customer_id FK
        int site_id FK
        date order_date
        char currency_code
        varchar status
    }
    SALES_ORDER_LINE {
        int so_line_id PK
        int sales_order_id FK
        int line_no
        int part_id FK
        decimal qty_ordered
        decimal unit_price
        date requested_date
        date promised_date
    }
    DELIVERY {
        int delivery_id PK
        int so_line_id FK
        date ship_date
        date delivered_date
        decimal qty_shipped
        varchar carrier
    }
    REPAIR_ORDER {
        int repair_order_id PK
        varchar repair_number
        int customer_id FK
        int site_id FK
        int serial_id FK "nullable"
        date received_date
        date promised_date
        date completed_date
        date shipped_date
        varchar repair_type
        varchar root_cause
        decimal total_cost
        char currency_code
        varchar status
    }
    REPAIR_LINE {
        int repair_line_id PK
        int repair_order_id FK
        varchar line_type
        int part_id FK "nullable"
        int work_center_id FK
        decimal qty_or_hours
        decimal cost
    }
```

`FX_RATE` has no foreign keys on purpose: it joins by currency code and date, not by ID.

---

## 3. Design decisions

1. **One inspection table instead of three.** `inspection` has three nullable FKs (receipt, lot, serial) and a check constraint that exactly one is populated. The alternative was separate tables for incoming, in-process, and final-test inspections. A single table keeps `fct_inspections` simple and mirrors how many real quality systems behave, but it creates a modeling puzzle for dbt that I'll need to handle in staging.
2. **Traceability through `component_usage`.** It links supplier receipts to production lots, so I can connect a supplier's defect trend to downstream finished-unit problems and repairs. This is what makes the planted supplier pattern discoverable end to end.
3. **Repair orders reference `serial_number` optionally.** Aftermarket hardware may be built by someone else or predate the system, so `serial_id` is nullable and unmatched units are an expected data-quality case.
4. **Partial deliveries.** `delivery` is separate from `sales_order_line`, so on-time delivery has to be defined at the line level. I still need to decide whether "on time" means the full quantity shipped by the promised date or any shipment on time, and then document the definition.
5. **Time-varying BOMs.** `effective_from` and `effective_to` on `bom_line` support revisions and make the BOM explosion in dbt non-trivial.
6. **No employee table.** Inspectors are just an `inspector_code` string. I'll add an `employee` table only if a dashboard needs it.
7. **One physical database, four logical sources.** Each site gets its own ID ranges and formatting habits (section 5) rather than four separate databases. That keeps the Airflow layer simple while preserving the "systems disagree" story.

---

## 4. KPI-to-source traceability

Every KPI I plan to report has to be computable from these tables.

| KPI | Source tables | Logic sketch |
|---|---|---|
| First-pass yield | `inspection`, `serial_number` | Units whose first final_test inspection = pass / units tested |
| Defect rate | `inspection_defect`, `inspection`, `production_lot` | Defective qty / qty inspected or produced, by part, site, supplier |
| On-time delivery | `delivery`, `sales_order_line` | delivered_date <= promised_date, at line level |
| Repair turnaround time | `repair_order` | completed_date or shipped_date minus received_date |
| Supplier scorecard | `receipt`, `purchase_order_line`, `inspection`, `inspection_defect` | Reject rate, on-time receipt (received_date vs promised_date), incoming defect rate |
| Work center cycle time | `work_order_operation` | actual_end minus actual_start vs planned_hours |
| Repair return rate by part family | `repair_order`, `serial_number`, `part` | Repairs / units shipped, by product_line |

---

## 5. Planted patterns and data-quality problems

I'll log each of these in `docs/planted_patterns.md` as I implement it, so I can confirm the pipeline recovers them.

**Planted business patterns**
- A supplier whose incoming defect rate climbs over several months
- A work center with creeping cycle times
- A site with seasonal on-time delivery dips
- A part family with an elevated repair-return rate

**Injected data-quality problems**

| Table | Planned issue |
|---|---|
| `part` | Part number formats vary by site (`ACT-1001`, `act1001`, `ACT 1001`); duplicate part rows for the same item |
| `supplier` | Same supplier entered twice with different spellings or codes |
| `purchase_order`, `sales_order`, `delivery` | Mixed date formats stored as text at some sites (Hamburg DD.MM.YYYY, others MM/DD/YYYY) |
| `purchase_order_line`, `sales_order_line`, `repair_order` | Amounts in USD / MXN / EUR depending on site |
| `inspection` | Null `inspector_code`; occasional result values outside the accepted set ("PASSED", "P") |
| `receipt`, `inspection`, `delivery` | Late-arriving rows (event date well before `created_date`) |
| `repair_order` | `serial_id` null or unmatched; completed_date before received_date in a few rows |
| `work_order_operation` | Missing `actual_end` on completed work orders |

---

## 6. Open questions

1. Should `work_order` also cover repair work, or stay production-only with repairs handled solely in `repair_order`? For now I'm keeping them separate. This decision affects the shape of `fct_repair_orders`, so I want it settled before I write the generator.
- I'll keep them separate. It keeps fct_repair_orders clean and the generator simpler.
2. Should I add a soft-delete flag (`is_deleted`) alongside `modified_date` so I can test delete handling in the incremental loads?
- add is_deleted to Tier 1 tables.
3. How many years of history, and roughly how many serial numbers per year? This drives row counts and warehouse cost.
- 3 years of history, roughly 5,000 to 8,000 serial numbers per year across the sites. That is enough to make the planted patterns statistically visible, yet small enough for free-tier warehouse costs.
4. Once this is stable, I'll design the target star schema and cross-check each fact table's grain against this ERD.
