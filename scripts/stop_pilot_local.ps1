<#
.SYNOPSIS
    Cleanly stop IA_Sys Local Pilot Stack (Uvicorn + PostgreSQL 17.4).
#>
param(
    [string]$PgBinDir = "E:\PostgreSQL\17\pgsql\bin",
    [string]$PgDataDir = "E:\PostgreSQL\data"
)

$ErrorActionPreference = "Continue"

# 1. Stop local uvicorn backend processes for IA_Sys
$uvicornProcs = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "*python*" -and $_.CommandLine -like "*uvicorn*backend.app.main:app*"
}
foreach ($p in $uvicornProcs) {
    Write-Output "Stopping FastAPI/Uvicorn PID $($p.ProcessId)..."
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

# 2. Cleanly stop PostgreSQL 17.4
$pgCtl = Join-Path $PgBinDir "pg_ctl.exe"
if (Test-Path $pgCtl) {
    Write-Output "Stopping PostgreSQL 17.4 cleanly..."
    & $pgCtl -D $PgDataDir stop -m fast
}
Write-Output "Local Pilot stack stopped."
