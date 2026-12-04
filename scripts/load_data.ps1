# load_data.ps1
# Generates a BACKFILL of the first-slice source data and loads it into wabash_source:
# every row as it stood at the end of the -Through day. Daily changes after that
# are added with scripts\load_tick.ps1.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File .\scripts\load_data.ps1
# Optional:           ... -File .\scripts\load_data.ps1 -Through 2026-11-30 -Seed 7
#                     (leave -Through off to use BACKFILL_THROUGH in generator\config.py)
#
# Needs: the wabash-sqlserver container running (docker compose up -d),
# the database built by scripts\run_ddl.ps1, and Python 3.10+ on PATH.
# Rerunning replaces all slice data; nothing else in the database is touched.

param(
    [string]$Through = "",
    [int]$Seed = 42
)

$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path ".env")) {
    throw ".env not found. Copy .env.example to .env and set a password."
}
$pw = ((Get-Content ".env" | Where-Object { $_ -match '^MSSQL_SA_PASSWORD=' }) -replace '^MSSQL_SA_PASSWORD=', '').Trim()
if (-not $pw) { throw "MSSQL_SA_PASSWORD is empty in .env" }

$container = "wabash-sqlserver"
$sqlcmd    = "/opt/mssql-tools18/bin/sqlcmd"

Write-Host "=== Generating backfill CSVs (seed $Seed) ===" -ForegroundColor Cyan
$genArgs = @("generator/generate.py", "--seed", $Seed, "--out", "generator/output", "backfill")
if ($Through) { $genArgs += @("--through", $Through) }
python @genArgs
if ($LASTEXITCODE -ne 0) { throw "Generator failed" }

Write-Host ""
Write-Host "=== Checking planted patterns ===" -ForegroundColor Cyan
python generator/check_patterns.py --out generator/output/backfill
if ($LASTEXITCODE -ne 0) { throw "Planted pattern check failed" }

Write-Host ""
Write-Host "=== Copying CSVs into the container ===" -ForegroundColor Cyan
docker exec $container rm -rf /tmp/wabash_data
docker exec $container mkdir -p /tmp/wabash_data
foreach ($f in Get-ChildItem "generator/output/backfill/*.csv") {
    docker cp $f.FullName "${container}:/tmp/wabash_data/$($f.Name)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy $($f.Name)" }
}

Write-Host ""
Write-Host "=== Loading into wabash_source ===" -ForegroundColor Cyan
docker exec -e "SQLCMDPASSWORD=$pw" $container $sqlcmd -S localhost -U sa -C -I -b -i /sql/load/load_slice.sql
if ($LASTEXITCODE -ne 0) { throw "Load failed" }

Write-Host ""
Write-Host "Done. wabash_source now holds the generated slice data." -ForegroundColor Green
