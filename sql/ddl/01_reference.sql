-- 01_reference.sql
-- Reference / master data for the Tier 1 vertical slice:
--   site, work_center, supplier, defect_code, part
--
-- Conventions (see source_erd.md v0.2):
--   * snake_case, singular table names, surrogate PK named <table>_id
--   * every table has created_date, modified_date (watermark for Airflow) and is_deleted
--   * columns marked "DQ" are intentionally loose so the generator can inject dirty data

USE wabash_source;
GO

-- ---------------------------------------------------------------
-- site
-- ---------------------------------------------------------------
CREATE TABLE dbo.site (
    site_id        INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_site PRIMARY KEY,
    site_code      VARCHAR(10)  NOT NULL CONSTRAINT uq_site_site_code UNIQUE,
    site_name      VARCHAR(100) NOT NULL,
    city           VARCHAR(100) NULL,
    country        VARCHAR(100) NULL,
    currency_code  CHAR(3)      NOT NULL,
    timezone       VARCHAR(50)  NULL,
    created_date   DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date  DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted     BIT          NOT NULL DEFAULT 0
);
GO

-- ---------------------------------------------------------------
-- work_center
-- ---------------------------------------------------------------
CREATE TABLE dbo.work_center (
    work_center_id       INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_work_center PRIMARY KEY,
    site_id              INT          NOT NULL CONSTRAINT fk_work_center_site REFERENCES dbo.site(site_id),
    wc_code              VARCHAR(20)  NOT NULL,
    wc_name              VARCHAR(100) NULL,
    wc_type              VARCHAR(20)  NOT NULL
        CONSTRAINT ck_work_center_wc_type
        CHECK (wc_type IN ('machining', 'assembly', 'test', 'electronics', 'repair')),
    rated_hours_per_day  DECIMAL(5,2) NULL,
    created_date         DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date        DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted           BIT          NOT NULL DEFAULT 0,
    CONSTRAINT uq_work_center_site_code UNIQUE (site_id, wc_code)
);
GO

-- ---------------------------------------------------------------
-- supplier
-- DQ: supplier_code and supplier_name are NOT unique on purpose.
--     The same supplier can be entered twice with different spellings or codes.
-- ---------------------------------------------------------------
CREATE TABLE dbo.supplier (
    supplier_id           INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_supplier PRIMARY KEY,
    supplier_code         VARCHAR(20)  NOT NULL,   -- DQ: intentionally not unique
    supplier_name         VARCHAR(150) NOT NULL,   -- DQ: variant spellings allowed
    country               VARCHAR(100) NULL,
    currency_code         CHAR(3)      NOT NULL,
    payment_terms         VARCHAR(30)  NULL,
    qualification_status  VARCHAR(30)  NULL,
    created_date          DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date         DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted            BIT          NOT NULL DEFAULT 0
);
CREATE INDEX ix_supplier_supplier_code ON dbo.supplier (supplier_code);
GO

-- ---------------------------------------------------------------
-- defect_code
-- ---------------------------------------------------------------
CREATE TABLE dbo.defect_code (
    defect_code_id    INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_defect_code PRIMARY KEY,
    defect_code       VARCHAR(20)  NOT NULL CONSTRAINT uq_defect_code_defect_code UNIQUE,
    description       VARCHAR(200) NULL,
    category          VARCHAR(20)  NOT NULL
        CONSTRAINT ck_defect_code_category
        CHECK (category IN ('dimensional', 'material', 'electrical', 'cosmetic', 'documentation')),
    default_severity  VARCHAR(20)  NULL,
    created_date      DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date     DATETIME2    NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted        BIT          NOT NULL DEFAULT 0
);
GO

-- ---------------------------------------------------------------
-- part
-- DQ: part_number is NOT unique and has no format check.
--     Formats vary by site (ACT-1001, act1001, ACT 1001) and duplicate part rows are planned.
-- ---------------------------------------------------------------
CREATE TABLE dbo.part (
    part_id        INT IDENTITY(1,1) NOT NULL CONSTRAINT pk_part PRIMARY KEY,
    part_number    VARCHAR(30)   NOT NULL,   -- DQ: intentionally unconstrained
    revision       VARCHAR(10)   NOT NULL,
    description    VARCHAR(200)  NULL,
    part_type      VARCHAR(10)   NOT NULL
        CONSTRAINT ck_part_part_type CHECK (part_type IN ('make', 'buy')),
    product_line   VARCHAR(30)   NOT NULL
        CONSTRAINT ck_part_product_line
        CHECK (product_line IN ('flight_control', 'landing_gear', 'repair')),
    uom            VARCHAR(10)   NULL,
    standard_cost  DECIMAL(12,4) NULL,
    status         VARCHAR(20)   NULL,
    created_date   DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    modified_date  DATETIME2     NOT NULL DEFAULT SYSUTCDATETIME(),
    is_deleted     BIT           NOT NULL DEFAULT 0
);
CREATE INDEX ix_part_part_number ON dbo.part (part_number);
GO
