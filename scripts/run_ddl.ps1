# run_ddl.ps1
# Rebuilds the wabash_source database from the DDL files and runs the smoke test.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File .\scripts\run_ddl.ps1
#
# Repo layout this script expects:
#   docker-compose.yml, .env
#   scripts\run_ddl.ps1
#   sql\ddl\00_create_database.sql ... 05_security.sql
#   sql\tests\smoke_test.sql

$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path ".env")) {
    throw ".env not found. Copy .env.example to .env and set a password."
}

$pw = ((Get-Content ".env" | Where-Object { $_ -match '^MSSQL_SA_PASSWORD=' }) -replace '^MSSQL_SA_PASSWORD=', '').Trim()
if (-not $pw) { throw "MSSQL_SA_PASSWORD is empty in .env" }

# Password for the read-only extract login (05_security.sql). sqlcmd reads it
# from the EXTRACT_PASSWORD environment variable, so it never appears in a file.
$extractPw = ((Get-Content ".env" | Where-Object { $_ -match '^WABASH_EXTRACT_PASSWORD=' }) -replace '^WABASH_EXTRACT_PASSWORD=', '').Trim()
if (-not $extractPw) { throw "WABASH_EXTRACT_PASSWORD is empty in .env (see .env.example)" }

$container = "wabash-sqlserver"
$sqlcmd    = "/opt/mssql-tools18/bin/sqlcmd"

# Wait for SQL Server to accept connections (first start can take 20-40 seconds)
Write-Host "Waiting for SQL Server to be ready..."
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    docker exec -e "SQLCMDPASSWORD=$pw" $container $sqlcmd -S localhost -U sa -C -Q "SELECT 1" 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready) {
    throw "SQL Server did not become ready. Check: docker logs $container"
}

$files = @(
    "/sql/ddl/00_create_database.sql",
    "/sql/ddl/01_reference.sql",
    "/sql/ddl/02_procurement.sql",
    "/sql/ddl/03_quality.sql",
    "/sql/ddl/04_triggers.sql",
    "/sql/ddl/05_security.sql",
    "/sql/tests/smoke_test.sql"
)

foreach ($f in $files) {
    Write-Host ""
    Write-Host "=== Running $f ===" -ForegroundColor Cyan
    # -C trust server certificate, -I quoted identifiers ON, -b stop with error code on failure
    docker exec -e "SQLCMDPASSWORD=$pw" -e "EXTRACT_PASSWORD=$extractPw" $container $sqlcmd -S localhost -U sa -C -I -b -i $f
    if ($LASTEXITCODE -ne 0) { throw "Failed while running $f" }
}

Write-Host ""
Write-Host "Done. wabash_source has been rebuilt." -ForegroundColor Green
