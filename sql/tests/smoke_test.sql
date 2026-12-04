-- smoke_test.sql
-- Quick checks that the DDL built correctly. Everything is rolled back at the end.

USE wabash_source;
GO

PRINT '--- Tables created ---';
SELECT name AS table_name FROM sys.tables ORDER BY name;
GO

PRINT '--- Triggers created ---';
SELECT name AS trigger_name FROM sys.triggers WHERE parent_class = 1 ORDER BY name;
GO

BEGIN TRANSACTION;

DECLARE @site INT, @wc INT, @insp INT;

INSERT INTO dbo.site (site_code, site_name, city, country, currency_code, timezone)
VALUES ('TST', 'Test Site', 'Chicago', 'USA', 'USD', 'America/Chicago');
SET @site = SCOPE_IDENTITY();

INSERT INTO dbo.work_center (site_id, wc_code, wc_name, wc_type)
VALUES (@site, 'WC01', 'Test Cell', 'test');
SET @wc = SCOPE_IDENTITY();

-- Test 1: an inspection with TWO targets must be rejected
BEGIN TRY
    INSERT INTO dbo.inspection (inspection_type, serial_id, lot_id, work_center_id, inspection_date, result)
    VALUES ('final_test', 1, 1, @wc, SYSUTCDATETIME(), 'pass');
    PRINT 'FAIL: inspection with two targets was accepted';
END TRY
BEGIN CATCH
    PRINT 'PASS: two-target inspection rejected (' + ERROR_MESSAGE() + ')';
END CATCH

-- Test 2: an inspection with ZERO targets must be rejected
BEGIN TRY
    INSERT INTO dbo.inspection (inspection_type, work_center_id, inspection_date, result)
    VALUES ('final_test', @wc, SYSUTCDATETIME(), 'pass');
    PRINT 'FAIL: inspection with no target was accepted';
END TRY
BEGIN CATCH
    PRINT 'PASS: zero-target inspection rejected';
END CATCH

-- Test 3: an inspection with exactly ONE target, and a dirty result value, is accepted
INSERT INTO dbo.inspection (inspection_type, lot_id, work_center_id, inspection_date, result)
VALUES ('in_process', 1, @wc, SYSUTCDATETIME(), 'PASSED');
SET @insp = SCOPE_IDENTITY();
PRINT 'PASS: one-target inspection with dirty result value accepted';

-- Test 4: the trigger bumps modified_date on UPDATE
WAITFOR DELAY '00:00:00.050';
UPDATE dbo.inspection SET result = 'pass' WHERE inspection_id = @insp;

IF EXISTS (SELECT 1 FROM dbo.inspection WHERE inspection_id = @insp AND modified_date > created_date)
    PRINT 'PASS: modified_date updated by trigger';
ELSE
    PRINT 'FAIL: modified_date did not change on UPDATE';

ROLLBACK TRANSACTION;
PRINT 'Smoke test finished. All test rows were rolled back.';
GO

-- Test 5: the extract login (05_security.sql) can read but not write
BEGIN TRANSACTION;
EXECUTE AS USER = 'wabash_extract';
BEGIN TRY
    DECLARE @n INT = (SELECT COUNT(*) FROM dbo.supplier);
    PRINT 'PASS: wabash_extract can read';
END TRY
BEGIN CATCH
    PRINT 'FAIL: wabash_extract cannot read (' + ERROR_MESSAGE() + ')';
END CATCH
BEGIN TRY
    INSERT INTO dbo.defect_code (defect_code, category) VALUES ('ZZ-TEST', 'cosmetic');
    PRINT 'FAIL: wabash_extract was allowed to insert';
END TRY
BEGIN CATCH
    PRINT 'PASS: wabash_extract cannot write';
END CATCH
REVERT;
IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
GO
