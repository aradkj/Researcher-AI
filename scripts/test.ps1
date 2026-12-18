# Researcher Agent — Automated Test Suite Runner

[CmdletBinding()]
param(
    [switch]$IncludeE2E
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot "backend"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

Write-Host "=== Backend Quality Gates ===" -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $VenvPython -m ruff check app tests
    if ($LASTEXITCODE -ne 0) { throw "Ruff check failed." }
    & $VenvPython -m mypy app
    if ($LASTEXITCODE -ne 0) { throw "Mypy check failed." }
    & $VenvPython -m pytest -m "not live"
    if ($LASTEXITCODE -ne 0) { throw "Pytest failed." }
} finally {
    Pop-Location
}

Write-Host "`n=== Frontend Quality Gates ===" -ForegroundColor Cyan
Push-Location $FrontendDir
try {
    & npm.cmd run typecheck
    if ($LASTEXITCODE -ne 0) { throw "Frontend typecheck failed." }
    & npm.cmd test
    if ($LASTEXITCODE -ne 0) { throw "Vitest failed." }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
    if ($IncludeE2E) {
        & npm.cmd run test:e2e
        if ($LASTEXITCODE -ne 0) { throw "Playwright E2E failed." }
    }
} finally {
    Pop-Location
}

Write-Host "`n[PASS] All requested quality gates succeeded." -ForegroundColor Green
