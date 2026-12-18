# Researcher Agent — Non-Destructive Diagnostics Script

[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Write-Host "=== Researcher Agent Doctor ===" -ForegroundColor Cyan

$checks = @(
    @{ Name = ".env exists"; Ok = (Test-Path (Join-Path $ProjectRoot ".env")) },
    @{ Name = "backend\.venv Python"; Ok = (Test-Path (Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe")) },
    @{ Name = "frontend\node_modules"; Ok = (Test-Path (Join-Path $ProjectRoot "frontend\node_modules")) },
    @{ Name = "Portable PostgreSQL binaries"; Ok = (Test-Path (Join-Path $ProjectRoot ".runtime\postgresql\pgsql\bin\postgres.exe")) },
    @{ Name = "PostgreSQL data initialized"; Ok = (Test-Path (Join-Path $ProjectRoot ".runtime\postgresql\pgdata\PG_VERSION")) },
    @{ Name = "Node.js available"; Ok = ($null -ne (Get-Command node -ErrorAction SilentlyContinue)) },
    @{ Name = "npm.cmd available"; Ok = ($null -ne (Get-Command npm.cmd -ErrorAction SilentlyContinue)) },
    @{ Name = "Ollama CLI available"; Ok = ($null -ne (Get-Command ollama -ErrorAction SilentlyContinue)) }
)

foreach ($c in $checks) {
    $tag = if ($c.Ok) { "[PASS]" } else { "[FAIL]" }
    $color = if ($c.Ok) { "Green" } else { "Red" }
    Write-Host ("  {0} {1}" -f $tag, $c.Name) -ForegroundColor $color
}

$freeGB = [math]::Round((Get-PSDrive C).Free / 1GB, 2)
Write-Host "  [INFO] Disk C: free space = $freeGB GB"
& (Join-Path $PSScriptRoot "status.ps1")
