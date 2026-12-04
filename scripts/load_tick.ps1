# load_tick.ps1
# Applies daily TICKS to wabash_source: for each day, the rows inserted or changed
# that day (new POs, receipts, inspections, defects, PO closes, soft deletes,
# supplier changes, late-arriving receipts).
#
# Run from anywhere:
#   powershell -ExecutionPolicy Bypass -File .\scripts\load_tick.ps1 -Date 2026-10-01
#   powershell -ExecutionPolicy Bypass -File .\scripts\load_tick.ps1 -Date 2026-10-01 -Through 2026-10-31
#
# Needs: the database loaded by scripts\load_data.ps1 first. Apply days in order,
# starting the day after the backfill's -Through day, without skipping any.
# Each day is applied in one transaction: if it fails, nothing from that day is kept.
# Re-running a day that was already applied is safe; it changes nothing.

param(
    [Parameter(Mandatory = $true)][string]$Date,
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
if (-not $Through) { $Through = $Date }

Write-Host "=== Generating ticks $Date to $Through (seed $Seed) ===" -ForegroundColor Cyan
python generator/generate.py --seed $Seed --out generator/output tick --date $Date --through $Through
if ($LASTEXITCODE -ne 0) { throw "Generator failed" }

$day  = [datetime]::ParseExact($Date, "yyyy-MM-dd", $null)
$last = [datetime]::ParseExact($Through, "yyyy-MM-dd", $null)
docker exec $container mkdir -p /tmp/wabash_tick

while ($day -le $last) {
    $d = $day.ToString("yyyy-MM-dd")
    Write-Host ""
    Write-Host "=== Applying tick $d ===" -ForegroundColor Cyan
    # Every tick folder has all 10 CSVs (some only a header), so copying them
    # overwrites the previous day's files completely.
    foreach ($f in Get-ChildItem "generator/output/ticks/$d/*.csv") {
        docker cp $f.FullName "${container}:/tmp/wabash_tick/$($f.Name)" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to copy $($f.Name) for $d" }
    }
    docker exec -e "SQLCMDPASSWORD=$pw" $container $sqlcmd -S localhost -U sa -C -I -b -i /sql/load/apply_tick.sql
    if ($LASTEXITCODE -ne 0) {
        throw ("Tick $d failed and was rolled back. A FOREIGN KEY error usually means an " +
               "earlier day was never applied: apply the days in order, starting the day after the backfill.")
    }
    $day = $day.AddDays(1)
}

Write-Host ""
Write-Host "Done. Ticks $Date to $Through applied." -ForegroundColor Green
