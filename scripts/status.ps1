# Researcher Agent — Service Status Script

[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PidsDir = Join-Path $ProjectRoot ".runtime\pids"
$LogsDir = Join-Path $ProjectRoot "data\logs"

function Test-PortOpen([string]$TargetHost, [int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(500, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch { return $false } finally { $client.Close() }
}

$EnvFile = Join-Path $ProjectRoot ".env"
$PgPort = 5432
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        if ($_ -match "^\s*POSTGRES_PORT=(\d+)\s*$") {
            $PgPort = [int]$Matches[1]
        }
    }
}

Write-Host "=== Researcher Agent Status ===" -ForegroundColor Cyan
foreach ($entry in @(
    @{ Name = "Backend API"; Port = 8000; PidFile = "backend.pid" },
    @{ Name = "Frontend UI"; Port = 5173; PidFile = "frontend.pid" },
    @{ Name = "PostgreSQL";  Port = $PgPort; PidFile = "" },
    @{ Name = "Ollama API";  Port = 11434; PidFile = "" }
)) {
    $open = Test-PortOpen "127.0.0.1" $entry.Port
    $pidInfo = ""
    if ($entry.PidFile) {
        $pf = Join-Path $PidsDir $entry.PidFile
        if (Test-Path $pf) { $pidInfo = " (tracked PID $((Get-Content $pf -Raw).Trim()))" }
    }
    $state = if ($open) { "RUNNING" } else { "STOPPED" }
    $color = if ($open) { "Green" } else { "Yellow" }
    Write-Host ("  {0,-14} 127.0.0.1:{1,-6} {2}{3}" -f $entry.Name, $entry.Port, $state, $pidInfo) -ForegroundColor $color
}

try {
    $tags = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3
    $names = ($tags.models | ForEach-Object { $_.name }) -join ", "
    Write-Host "  Ollama Models  : $(if ($names) { $names } else { 'none installed' })"
} catch {
    Write-Host "  Ollama Models  : unavailable"
}

try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -TimeoutSec 3
    Write-Host "  API Health     : $($health.status)"
} catch {
    Write-Host "  API Health     : unavailable"
}

Write-Host "  Logs Directory : $LogsDir"
