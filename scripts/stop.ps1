# Researcher Agent — Safe Stop Script
# Stops ONLY processes started and tracked by this project.

[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PidsDir = Join-Path $ProjectRoot ".runtime\pids"
$PgBinDir = Join-Path $ProjectRoot ".runtime\postgresql\pgsql\bin"
$PgDataDir = Join-Path $ProjectRoot ".runtime\postgresql\pgdata"

function Stop-TrackedProcess([string]$Name, [string]$PidFile) {
    if (-not (Test-Path $PidFile)) {
        Write-Host "[INFO] $Name : no tracked PID file."
        return
    }
    $pidText = (Get-Content $PidFile -Raw).Trim()
    if ($pidText -match "^\d+$") {
        $procId = [int]$pidText
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            Write-Host "[OK] Stopped $Name (PID $procId)." -ForegroundColor Green
        } else {
            Write-Host "[INFO] $Name (PID $procId) already exited."
        }
    }
    Remove-Item -Force $PidFile -ErrorAction SilentlyContinue
}

Write-Host "=== Stopping Researcher Agent ===" -ForegroundColor Cyan
Stop-TrackedProcess "Frontend" (Join-Path $PidsDir "frontend.pid")
Stop-TrackedProcess "Backend" (Join-Path $PidsDir "backend.pid")

$pgMarker = Join-Path $PidsDir "postgresql.started"
if (Test-Path $pgMarker) {
    $pgCtl = Join-Path $PgBinDir "pg_ctl.exe"
    if ((Test-Path $pgCtl) -and (Test-Path (Join-Path $PgDataDir "PG_VERSION"))) {
        & $pgCtl -D $PgDataDir -m fast stop
        Write-Host "[OK] Stopped project-managed portable PostgreSQL." -ForegroundColor Green
    }
    Remove-Item -Force $pgMarker -ErrorAction SilentlyContinue
} else {
    Write-Host "[INFO] PostgreSQL was not started by start.ps1; leaving untouched."
}
