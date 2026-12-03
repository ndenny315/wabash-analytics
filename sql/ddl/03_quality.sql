-- 03_quality.sql
-- Quality tables: inspection, inspection_defect

USE wabash_source;
GO

-- ---------------------------------------------------------------
-- inspection
-- One table for incoming / in_process / final_test inspections.
-- Exactly one of serial_id, lot_id, receipt_id must be populated.
--
-- serial_id and lot_id have NO foreign keys yet, because serial_number and
-- production_lot are not part of the vertical slice. When those tables are
-- created, add the FKs with ALTER TABLE (see the commented block at the bottom).
--
-- DQ: result is intentionally unconstrained so the generator can inject
--     "PASSED", "P" and similar. inspector_code is nullable (null inspectors planned).
-- ---------------------------------------------------------------
CREATE TABLE dbo.inspection (
    inspection_id    INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_inspection PRIMARY KEY,
    inspection_type  VARCHAR(20) NOT NULL
        CONSTRAINT ck_inspection_type
        CHECK (inspection_type IN ('incoming', 'in_process', 'final_test')),
    serial_id        INT NULL,   -- FK to serial_number added later
    lot_id           INT NULL,   -- FK to production_lot added later
    receipt_id       INT NULL CONSTRAINT fk_inspection_receipt REFERENCES dbo.receipt(receipt_id),
    work_center_id   INT NOT NULL CONSTRAINT fk_inspection_work_center REFERENCES dbo.work_center(work_center_id),
    inspection_date  DATETIME2 NOT NULL,
    result           VARCHAR(20) NULL,   -- DQ: intentionally unconstrained
    inspector_code   VARCHAR(20) NULL,   -- DQ: nulls planned
    created_date     DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date    DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted       BIT       NOT NULL DEFAULT 0,
    CONSTRAINT ck_inspection_one_target CHECK (
        (CASE WHEN serial_id  IS NOT NULL THEN 1 ELSE 0 END +
         CASE WHEN lot_id     IS NOT NULL THEN 1 ELSE 0 END +
         CASE WHEN receipt_id IS NOT NULL THEN 1 ELSE 0 END) = 1
    )
);
CREATE INDEX ix_inspection_receipt_id     ON dbo.inspection (receipt_id);
CREATE INDEX ix_inspection_work_center_id ON dbo.inspection (work_center_id);
CREATE INDEX ix_inspection_date           ON dbo.inspection (inspection_date);
CREATE INDEX ix_inspection_modified_date  ON dbo.inspection (modified_date);
GO

-- ---------------------------------------------------------------
-- inspection_defect
-- ---------------------------------------------------------------
CREATE TABLE dbo.inspection_defect (
    inspection_defect_id  INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_inspection_defect PRIMARY KEY,
    inspection_id         INT NOT NULL CONSTRAINT fk_inspection_defect_inspection REFERENCES dbo.inspection(inspection_id),
    defect_code_id        INT NOT NULL CONSTRAINT fk_inspection_defect_defect_code REFERENCES dbo.defect_code(defect_code_id),
    severity              VARCHAR(20) NULL,
    qty_defective         INT NOT NULL CONSTRAINT ck_inspection_defect_qty CHECK (qty_defective > 0),
    disposition           VARCHAR(20) NULL
        CONSTRAINT ck_inspection_defect_disposition
        CHECK (disposition IN ('scrap', 'rework', 'use_as_is', 'return_to_vendor')),
    created_date          DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date         DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted            BIT       NOT NULL DEFAULT 0
);
CREATE INDEX ix_inspection_defect_inspection_id  ON dbo.inspection_defect (inspection_id);
CREATE INDEX ix_inspection_defect_defect_code_id ON dbo.inspection_defect (defect_code_id);
CREATE INDEX ix_inspection_defect_modified_date  ON dbo.inspection_defect (modified_date);
GO

-- ---------------------------------------------------------------
-- LATER (Tier 1 expansion): once serial_number and production_lot exist, run:
--
-- ALTER TABLE dbo.inspection ADD CONSTRAINT fk_inspection_serial
--     FOREIGN KEY (serial_id) REFERENCES dbo.serial_number(serial_id);
-- ALTER TABLE dbo.inspection ADD CONSTRAINT fk_inspection_lot
--     FOREIGN KEY (lot_id) REFERENCES dbo.production_lot(lot_id);
-- ---------------------------------------------------------------
