-- load_slice.sql
-- Replaces all first-slice data in wabash_source with the generator's CSVs.
-- Run by scripts/load_data.ps1, which first copies generator/output/backfill/*.csv
-- into the container at /tmp/wabash_data/.
--
-- KEEPIDENTITY keeps the generator's surrogate keys, so foreign keys line up.
-- The CSVs are plain ASCII (CODEPAGE is not supported on SQL Server for Linux).
-- KEEPNULLS turns empty CSV fields into NULL instead of column defaults.
-- Inserts do not fire the modified_date triggers (they are AFTER UPDATE only),
-- so the generator's created_date / modified_date values are kept as written.

USE wabash_source;
GO
SET NOCOUNT ON;

PRINT '--- Removing existing rows (children first) ---';
DELETE FROM dbo.inspection_defect;
DELETE FROM dbo.inspection;
DELETE FROM dbo.receipt;
DELETE FROM dbo.purchase_order_line;
DELETE FROM dbo.purchase_order;
DELETE FROM dbo.part;
DELETE FROM dbo.defect_code;
DELETE FROM dbo.supplier;
DELETE FROM dbo.work_center;
DELETE FROM dbo.site;
GO

PRINT '--- Loading CSVs (parents first) ---';
BULK INSERT dbo.site FROM '/tmp/wabash_data/site.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.work_center FROM '/tmp/wabash_data/work_center.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.supplier FROM '/tmp/wabash_data/supplier.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.defect_code FROM '/tmp/wabash_data/defect_code.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.part FROM '/tmp/wabash_data/part.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.purchase_order FROM '/tmp/wabash_data/purchase_order.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.purchase_order_line FROM '/tmp/wabash_data/purchase_order_line.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.receipt FROM '/tmp/wabash_data/receipt.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.inspection FROM '/tmp/wabash_data/inspection.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);
BULK INSERT dbo.inspection_defect FROM '/tmp/wabash_data/inspection_defect.csv'
    WITH (FORMAT = 'CSV', FIRSTROW = 2, ROWTERMINATOR = '0x0a', KEEPIDENTITY, KEEPNULLS, TABLOCK);

-- Move each identity counter past the loaded keys, so later inserts do not collide.
DBCC CHECKIDENT ('dbo.site') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.work_center') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.supplier') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.defect_code') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.part') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.purchase_order') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.purchase_order_line') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.receipt') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.inspection') WITH NO_INFOMSGS;
DBCC CHECKIDENT ('dbo.inspection_defect') WITH NO_INFOMSGS;
GO

PRINT '--- Row counts ---';
SELECT 'site' AS table_name, COUNT(*) AS row_count FROM dbo.site
UNION ALL SELECT 'work_center' AS table_name, COUNT(*) AS row_count FROM dbo.work_center
UNION ALL SELECT 'supplier' AS table_name, COUNT(*) AS row_count FROM dbo.supplier
UNION ALL SELECT 'defect_code' AS table_name, COUNT(*) AS row_count FROM dbo.defect_code
UNION ALL SELECT 'part' AS table_name, COUNT(*) AS row_count FROM dbo.part
UNION ALL SELECT 'purchase_order' AS table_name, COUNT(*) AS row_count FROM dbo.purchase_order
UNION ALL SELECT 'purchase_order_line' AS table_name, COUNT(*) AS row_count FROM dbo.purchase_order_line
UNION ALL SELECT 'receipt' AS table_name, COUNT(*) AS row_count FROM dbo.receipt
UNION ALL SELECT 'inspection' AS table_name, COUNT(*) AS row_count FROM dbo.inspection
UNION ALL SELECT 'inspection_defect' AS table_name, COUNT(*) AS row_count FROM dbo.inspection_defect;
GO
