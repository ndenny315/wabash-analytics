-- 05_security.sql
-- Read-only login for the Airflow extract.
--
-- The extract only needs to read, so it gets its own login with SELECT on the
-- dbo schema and nothing else, instead of using sa. If its password leaked,
-- nobody could change or delete source data with it.
--
-- The password is never written in this file. scripts\run_ddl.ps1 reads
-- WABASH_EXTRACT_PASSWORD from .env and hands it to sqlcmd as the scripting
-- variable EXTRACT_PASSWORD (through an environment variable, which sqlcmd
-- picks up automatically).
--
-- Safe to re-run: the login is server-level and survives the database rebuild
-- in 00_create_database.sql, so it is created once and its password refreshed
-- after that. The database user is recreated with the database.

USE master;
GO

IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = 'wabash_extract')
    CREATE LOGIN wabash_extract
        WITH PASSWORD = '$(EXTRACT_PASSWORD)', DEFAULT_DATABASE = wabash_source, CHECK_POLICY = ON;
ELSE
    ALTER LOGIN wabash_extract WITH PASSWORD = '$(EXTRACT_PASSWORD)';
GO

USE wabash_source;
GO

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = 'wabash_extract')
    CREATE USER wabash_extract FOR LOGIN wabash_extract;
GO

-- SELECT on the schema covers every current and future dbo table.
GRANT SELECT ON SCHEMA::dbo TO wabash_extract;
GO

PRINT 'wabash_extract: read-only login ready';
GO
