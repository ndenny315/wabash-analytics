-- 00_create_database.sql
-- Creates (or RECREATES) the wabash_source database.
-- WARNING: destructive. If the database exists it is dropped, including all data.
-- That is intentional while we are in development: rerunning the DDL gives a clean rebuild.
-- Once real data has been loaded, stop using this file for routine reruns.

USE master;
GO

IF DB_ID(N'wabash_source') IS NOT NULL
BEGIN
    ALTER DATABASE wabash_source SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE wabash_source;
END
GO

CREATE DATABASE wabash_source;
GO
