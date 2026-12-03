-- 04_triggers.sql
-- Creates an AFTER UPDATE trigger on every table that has a modified_date column.
--
-- Why: a DEFAULT only fires on INSERT. Without this, an UPDATE would leave
-- modified_date unchanged and the Airflow watermark load would silently miss the change.
--
-- The trigger skips rows when the UPDATE statement itself sets modified_date
-- (IF UPDATE(modified_date)), so the data generator can still backdate rows on purpose.
--
-- Run this AFTER all tables exist. Rerun it whenever new tables are added
-- (CREATE OR ALTER makes it safe to rerun).

USE wabash_source;
GO

DECLARE @tbl SYSNAME, @pk SYSNAME, @sql NVARCHAR(MAX);

DECLARE tbl_cur CURSOR LOCAL FAST_FORWARD FOR
    SELECT t.name AS table_name, pkc.name AS pk_column
    FROM sys.tables AS t
    JOIN sys.indexes AS i
        ON i.object_id = t.object_id AND i.is_primary_key = 1
    JOIN sys.index_columns AS ic
        ON ic.object_id = i.object_id AND ic.index_id = i.index_id
    JOIN sys.columns AS pkc
        ON pkc.object_id = ic.object_id AND pkc.column_id = ic.column_id
    WHERE EXISTS (
        SELECT 1 FROM sys.columns AS mc
        WHERE mc.object_id = t.object_id AND mc.name = 'modified_date'
    );

OPEN tbl_cur;
FETCH NEXT FROM tbl_cur INTO @tbl, @pk;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'CREATE OR ALTER TRIGGER dbo.trg_' + @tbl + N'_set_modified
ON dbo.' + QUOTENAME(@tbl) + N'
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF UPDATE(modified_date) RETURN;
    UPDATE t
    SET modified_date = SYSUTCDATETIME()
    FROM dbo.' + QUOTENAME(@tbl) + N' AS t
    INNER JOIN inserted AS i ON t.' + QUOTENAME(@pk) + N' = i.' + QUOTENAME(@pk) + N';
END';

    EXEC sys.sp_executesql @sql;
    PRINT 'Created trigger for dbo.' + @tbl;

    FETCH NEXT FROM tbl_cur INTO @tbl, @pk;
END

CLOSE tbl_cur;
DEALLOCATE tbl_cur;
GO
