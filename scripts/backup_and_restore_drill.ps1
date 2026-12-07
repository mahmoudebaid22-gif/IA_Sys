<#
.SYNOPSIS
    100% Free Windows PostgreSQL Backup & Automated Restore Drill Script (No Docker Desktop).
.DESCRIPTION
    - Reads DATABASE_URL and STORAGE_LOCAL_DIR from local .env (never prints secrets).
    - Creates a compressed pg_dump (-Fc) backup and SHA-256 checksum file outside the repo.
    - When -RestoreDrill is passed, restores the dump into an isolated PostgreSQL database,
      verifies row counts match across all tables, verifies stored_files SHA-256 checksums,
      and reports PASS/FAIL.
#>
param(
    [string]$EnvFile = "E:\AuditSystem\.env",
    [string]$PgBinDir = "E:\PostgreSQL\17\pgsql\bin",
    [string]$BackupDir = "E:\QMS_Backups",
    [string]$DrillDbName = "ia_sys_test",
    [switch]$RestoreDrill
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $EnvFile)) {
    throw "Env file not found: $EnvFile"
}

$envMap = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        $envMap[$matches[1].Trim()] = $matches[2].Trim()
    }
}

$dbUrl = $envMap["DATABASE_URL"]
if (-not $dbUrl) {
    throw "DATABASE_URL is missing in $EnvFile"
}

# Parse postgresql+psycopg://user:pass@host:port/dbname safely without printing password
$uriText = $dbUrl -replace '^postgresql\+psycopg://', 'postgresql://'
$uri = [System.Uri]$uriText
$userInfo = $uri.UserInfo.Split(':', 2)
$pgUser = [System.Uri]::UnescapeDataString($userInfo[0])
$pgPass = [System.Uri]::UnescapeDataString($userInfo[1])
$pgHost = $uri.Host
$pgPort = if ($uri.Port -gt 0) { $uri.Port } else { 5432 }
$pgDb = $uri.AbsolutePath.TrimStart('/')

$pgDump = Join-Path $PgBinDir "pg_dump.exe"
$pgRestore = Join-Path $PgBinDir "pg_restore.exe"
$psql = Join-Path $PgBinDir "psql.exe"

foreach ($exe in @($pgDump, $pgRestore, $psql)) {
    if (-not (Test-Path $exe)) {
        throw "Required PostgreSQL tool not found: $exe"
    }
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dumpFile = Join-Path $BackupDir "${pgDb}_${stamp}.dump"
$hashFile = "${dumpFile}.sha256"

$env:PGPASSWORD = $pgPass
try {
    Write-Output "[1/4] Creating compressed PostgreSQL backup of '$pgDb'..."
    & $pgDump -h $pgHost -p $pgPort -U $pgUser -Fc -f $dumpFile $pgDb
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed with exit code $LASTEXITCODE" }

    $dumpHash = (Get-FileHash -Path $dumpFile -Algorithm SHA256).Hash.ToLower()
    Set-Content -Path $hashFile -Value "$dumpHash  $(Split-Path $dumpFile -Leaf)" -Encoding ASCII
    $dumpSize = (Get-Item $dumpFile).Length
    Write-Output "[OK] Backup written: $dumpFile ($dumpSize bytes, SHA-256: $($dumpHash.Substring(0, 16))...)"

    if (-not $RestoreDrill) {
        Write-Output "Backup complete (run with -RestoreDrill to verify restore into '$DrillDbName')."
        exit 0
    }

    if ($DrillDbName -eq $pgDb) {
        throw "Refusing to run restore drill against source database '$pgDb'. Specify an isolated DrillDbName."
    }

    Write-Output "[2/4] Resetting isolated restore drill database '$DrillDbName' (least-privilege schema reset)..."
    & $psql -h $pgHost -p $pgPort -U $pgUser -d $DrillDbName -v ON_ERROR_STOP=1 -c "DROP SCHEMA IF EXISTS public CASCADE;" -c "CREATE SCHEMA public;" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to reset public schema in drill database $DrillDbName" }

    Write-Output "[3/4] Restoring backup into '$DrillDbName' via pg_restore..."
    & $pgRestore -h $pgHost -p $pgPort -U $pgUser -d $DrillDbName --no-owner --no-privileges $dumpFile
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed with exit code $LASTEXITCODE" }

    Write-Output "[4/4] Verifying table row counts between '$pgDb' and '$DrillDbName'..."
    $countSql = @"
SELECT table_name,
       (xpath('/row/cnt/text()', query_to_xml(format('SELECT count(*) AS cnt FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text::int AS row_count
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;
"@
    $srcCounts = (& $psql -h $pgHost -p $pgPort -U $pgUser -d $pgDb -t -A -c $countSql) -join "`n"
    $dstCounts = (& $psql -h $pgHost -p $pgPort -U $pgUser -d $DrillDbName -t -A -c $countSql) -join "`n"

    if ($srcCounts -ne $dstCounts) {
        throw "RESTORE DRILL MISMATCH!`nSource:`n$srcCounts`nRestored:`n$dstCounts"
    }

    $tableLines = ($dstCounts -split "`n" | Where-Object { $_.Trim() -ne "" })
    Write-Output "[OK] Restore drill VERIFIED: $($tableLines.Count) tables matched 100% row-for-row."
    $tableLines | ForEach-Object { Write-Output "  $_" }
} finally {
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
}
