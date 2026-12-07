<#
.SYNOPSIS
    Start IA_Sys Enterprise Local Pilot Stack (PostgreSQL 17.4 + FastAPI Portal) on 127.0.0.1.
    100% Free Windows Native Stack — No Docker Desktop, No Admin Required.
#>
param(
    [string]$RepoRoot = "E:\AuditSystem",
    [string]$PgBinDir = "E:\PostgreSQL\17\pgsql\bin",
    [string]$PgDataDir = "E:\PostgreSQL\data",
    [string]$PgLogFile = "E:\PostgreSQL\pg.log",
    [int]$ApiPort = 8000,
    [switch]$SeedSynthetic
)

$ErrorActionPreference = "Stop"

$envFile = Join-Path $RepoRoot ".env"
if (-not (Test-Path $envFile)) {
    throw "Missing local .env file at $envFile. Copy .env.example to .env and configure local secrets."
}

$pyExe = Join-Path $RepoRoot "WPy64-313180\python\python.exe"
$pgCtl = Join-Path $PgBinDir "pg_ctl.exe"
$pgIsReady = Join-Path $PgBinDir "pg_isready.exe"

# 1. Load .env into current process without printing secrets
Get-Content $envFile | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

# 2. Ensure PostgreSQL 17.4 is running on 127.0.0.1:5432
& $pgIsReady -h 127.0.0.1 -p 5432 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Output "[1/3] Starting local PostgreSQL 17.4 on 127.0.0.1:5432..."
    & $pgCtl -D $PgDataDir -l $PgLogFile start
    if ($LASTEXITCODE -ne 0) { throw "Failed to start PostgreSQL." }
} else {
    Write-Output "[1/3] PostgreSQL 17.4 is already accepting connections on 127.0.0.1:5432."
}

# 3. Apply pending Alembic migrations
Write-Output "[2/3] Ensuring Alembic migrations are at head..."
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $pyExe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade head failed." }
} finally {
    Pop-Location
}

if ($SeedSynthetic) {
    Write-Output "[*] Seeding 100% synthetic demo accounts/data (idempotent)..."
    Push-Location $RepoRoot
    try {
        & $pyExe -c "import os; from scripts.seed_synthetic_backend import seed_synthetic_data; print(seed_synthetic_data(os.environ['DATABASE_URL']))"
    } finally {
        Pop-Location
    }
}

# 4. Launch FastAPI + Portal strictly on 127.0.0.1 (never 0.0.0.0 directly)
Write-Output "[3/3] Starting FastAPI Enterprise Portal on http://127.0.0.1:$ApiPort/portal/ ..."
Push-Location $RepoRoot
try {
    & $pyExe -m uvicorn backend.app.main:app --host 127.0.0.1 --port $ApiPort
} finally {
    Pop-Location
}
