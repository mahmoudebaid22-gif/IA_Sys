<#
.SYNOPSIS
    Register 100% free Windows Task Scheduler jobs for daily PostgreSQL backup & monthly restore drill.
    Runs under the current Windows user account (no Administrator privileges required).
#>
param(
    [string]$ScriptPath = "E:\AuditSystem\scripts\backup_and_restore_drill.ps1",
    [string]$DailyTime = "02:00",
    [string]$MonthlyTime = "03:00"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ScriptPath)) {
    throw "Backup script not found: $ScriptPath"
}

$dailyTask = "IA_Sys_Daily_PG_Backup"
$monthlyTask = "IA_Sys_Monthly_Restore_Drill"

$dailyCmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ScriptPath`""
$monthlyCmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ScriptPath`" -RestoreDrill"

Write-Output "[1/2] Registering daily backup task '$dailyTask' at $DailyTime..."
schtasks.exe /Create /F /SC DAILY /ST $DailyTime /TN $dailyTask /TR $dailyCmd
if ($LASTEXITCODE -ne 0) { throw "Failed to register $dailyTask" }

Write-Output "[2/2] Registering monthly restore drill task '$monthlyTask' on day 1 at $MonthlyTime..."
schtasks.exe /Create /F /SC MONTHLY /D 1 /ST $MonthlyTime /TN $monthlyTask /TR $monthlyCmd
if ($LASTEXITCODE -ne 0) { throw "Failed to register $monthlyTask" }

Write-Output "=== Registered Tasks ==="
schtasks.exe /Query /TN $dailyTask /FO LIST | Select-String "TaskName|Next Run Time|Status|Task To Run"
schtasks.exe /Query /TN $monthlyTask /FO LIST | Select-String "TaskName|Next Run Time|Status|Task To Run"
