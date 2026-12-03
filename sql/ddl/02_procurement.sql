-- 02_procurement.sql
-- Procurement tables: purchase_order, purchase_order_line, receipt

USE wabash_source;
GO

-- ---------------------------------------------------------------
-- purchase_order
-- DQ: order_date is stored as TEXT on purpose.
--     Hamburg uses DD.MM.YYYY, other sites use MM/DD/YYYY. dbt parses it in staging.
-- ---------------------------------------------------------------
CREATE TABLE dbo.purchase_order (
    po_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_purchase_order PRIMARY KEY,
    po_number      VARCHAR(30) NOT NULL,
    supplier_id    INT         NOT NULL CONSTRAINT fk_purchase_order_supplier REFERENCES dbo.supplier(supplier_id),
    site_id        INT         NOT NULL CONSTRAINT fk_purchase_order_site REFERENCES dbo.site(site_id),
    order_date     VARCHAR(20) NULL,   -- DQ: mixed date formats stored as text
    currency_code  CHAR(3)     NOT NULL,
    status         VARCHAR(20) NULL,
    created_date   DATETIME2   NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date  DATETIME2   NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted     BIT         NOT NULL DEFAULT 0
);
CREATE INDEX ix_purchase_order_supplier_id   ON dbo.purchase_order (supplier_id);
CREATE INDEX ix_purchase_order_site_id       ON dbo.purchase_order (site_id);
CREATE INDEX ix_purchase_order_modified_date ON dbo.purchase_order (modified_date);
GO

-- ---------------------------------------------------------------
-- purchase_order_line
-- Amounts are in the PO header's currency_code (USD / MXN / EUR depending on site).
-- ---------------------------------------------------------------
CREATE TABLE dbo.purchase_order_line (
    po_line_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_purchase_order_line PRIMARY KEY,
    po_id          INT           NOT NULL CONSTRAINT fk_po_line_po REFERENCES dbo.purchase_order(po_id),
    line_no        INT           NOT NULL,
    part_id        INT           NOT NULL CONSTRAINT fk_po_line_part REFERENCES dbo.part(part_id),
    qty_ordered    DECIMAL(12,2) NOT NULL CONSTRAINT ck_po_line_qty CHECK (qty_ordered > 0),
    unit_price     DECIMAL(14,4) NULL,
    promised_date  DATE          NULL,
    created_date   DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date  DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted     BIT           NOT NULL DEFAULT 0,
    CONSTRAINT uq_po_line_po_line_no UNIQUE (po_id, line_no)
);
CREATE INDEX ix_po_line_part_id       ON dbo.purchase_order_line (part_id);
CREATE INDEX ix_po_line_modified_date ON dbo.purchase_order_line (modified_date);
GO

-- ---------------------------------------------------------------
-- receipt
-- Late-arriving rows are planned: received_date can be well before created_date.
-- ---------------------------------------------------------------
CREATE TABLE dbo.receipt (
    receipt_id           INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_receipt PRIMARY KEY,
    po_line_id           INT           NOT NULL CONSTRAINT fk_receipt_po_line REFERENCES dbo.purchase_order_line(po_line_id),
    received_date        DATE          NOT NULL,
    qty_received         DECIMAL(12,2) NOT NULL CONSTRAINT ck_receipt_qty_received CHECK (qty_received >= 0),
    qty_rejected         DECIMAL(12,2) NOT NULL DEFAULT 0 CONSTRAINT ck_receipt_qty_rejected CHECK (qty_rejected >= 0),
    supplier_lot_number  VARCHAR(50)   NULL,
    created_date         DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date        DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted           BIT           NOT NULL DEFAULT 0
);
CREATE INDEX ix_receipt_po_line_id    ON dbo.receipt (po_line_id);
CREATE INDEX ix_receipt_modified_date ON dbo.receipt (modified_date);
GO
