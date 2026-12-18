# Researcher Agent — Start Script (Loopback-only)
# Starts portable PostgreSQL (if configured and not already running), verifies readiness,
# applies migrations, and launches FastAPI backend (127.0.0.1:8000) and Vite frontend (127.0.0.1:5173).

[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot "backend"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$LogsDir = Join-Path $ProjectRoot "data\logs"
$PidsDir = Join-Path $ProjectRoot ".runtime\pids"
$EnvFile = Join-Path $ProjectRoot ".env"
$PgBinDir = Join-Path $ProjectRoot ".runtime\postgresql\pgsql\bin"
$PgDataDir = Join-Path $ProjectRoot ".runtime\postgresql\pgdata"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

foreach ($d in @($LogsDir, $PidsDir)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

if (-not (Test-Path $EnvFile)) { throw ".env missing. Run scripts\setup.ps1 first." }
if (-not (Test-Path $VenvPython)) { throw "backend\.venv missing. Run scripts\setup.ps1 first." }

function Read-EnvMap([string]$Path) {
    $map = @{}
    Get-Content $Path | ForEach-Object {
        if ($_ -match "^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$") {
            $map[$Matches[1]] = $Matches[2].Trim()
        }
    }
    return $map
}

function Test-PortOpen([string]$TargetHost, [int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(500, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Is-TrackedPidAlive([string]$PidFile) {
    if (-not (Test-Path $PidFile)) { return $false }
    $pidVal = (Get-Content $PidFile -Raw).Trim()
    if (-not ($pidVal -match "^\d+$")) { return $false }
    return $null -ne (Get-Process -Id ([int]$pidVal) -ErrorAction SilentlyContinue)
}

$envMap = Read-EnvMap $EnvFile
$pgPort = if ($envMap["POSTGRES_PORT"]) { [int]$envMap["POSTGRES_PORT"] } else { 5432 }
$backendPort = if ($envMap["BACKEND_PORT"]) { [int]$envMap["BACKEND_PORT"] } else { 8000 }
$frontendPort = if ($envMap["FRONTEND_PORT"]) { [int]$envMap["FRONTEND_PORT"] } else { 5173 }

Write-Host "=== Starting Researcher Agent ===" -ForegroundColor Cyan

# 1. Start portable PostgreSQL if port is closed and cluster exists
if (-not (Test-PortOpen "127.0.0.1" $pgPort)) {
    $pgCtl = Join-Path $PgBinDir "pg_ctl.exe"
    if ((Test-Path $pgCtl) -and (Test-Path (Join-Path $PgDataDir "PG_VERSION"))) {
        Write-Host "[INFO] Starting portable PostgreSQL on 127.0.0.1:$pgPort..."
        $pgLog = Join-Path $LogsDir "postgresql.log"
        & $pgCtl -D $PgDataDir -l $pgLog -w start
        if ($LASTEXITCODE -ne 0) { throw "Failed to start portable PostgreSQL. Check $pgLog" }
        Set-Content -Path (Join-Path $PidsDir "postgresql.started") -Value "true"
        Write-Host "[OK] PostgreSQL started." -ForegroundColor Green
    } else {
        Write-Host "[WARN] PostgreSQL is not listening on 127.0.0.1:$pgPort." -ForegroundColor Yellow
    }
} else {
    Write-Host "[OK] PostgreSQL already listening on 127.0.0.1:$pgPort." -ForegroundColor Green
}

# 2. Check Ollama
if (Test-PortOpen "127.0.0.1" 11434) {
    Write-Host "[OK] Ollama API reachable on 127.0.0.1:11434." -ForegroundColor Green
} else {
    Write-Host "[WARN] Ollama not detected on 127.0.0.1:11434. Backend will report it as unhealthy until started." -ForegroundColor Yellow
}

# 3. Apply Alembic migrations if PG is up
if (Test-PortOpen "127.0.0.1" $pgPort) {
    Write-Host "[INFO] Applying Alembic database migrations..."
    Push-Location $BackendDir
    try {
        & $VenvPython -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "Alembic migration failed." }
        Write-Host "[OK] Database schema up to date." -ForegroundColor Green
    } finally {
        Pop-Location
    }
}

# 4. Start FastAPI backend (127.0.0.1 only)
$backendPidFile = Join-Path $PidsDir "backend.pid"
if (Is-TrackedPidAlive $backendPidFile) {
    Write-Host "[OK] Backend already running (PID $((Get-Content $backendPidFile).Trim()))." -ForegroundColor Green
} elseif (Test-PortOpen "127.0.0.1" $backendPort) {
    Write-Host "[WARN] Port $backendPort is already in use by another process; skipping backend launch." -ForegroundColor Yellow
} else {
    $beOut = Join-Path $LogsDir "backend.out.log"
    $beErr = Join-Path $LogsDir "backend.err.log"
    $beProc = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","$backendPort" `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $beOut `
        -RedirectStandardError $beErr `
        -PassThru -WindowStyle Hidden
    Set-Content -Path $backendPidFile -Value $beProc.Id
    Write-Host "[OK] Backend started (PID $($beProc.Id)) on http://127.0.0.1:$backendPort" -ForegroundColor Green
}

# 5. Start Vite frontend (127.0.0.1 only)
$frontendPidFile = Join-Path $PidsDir "frontend.pid"
if (Is-TrackedPidAlive $frontendPidFile) {
    Write-Host "[OK] Frontend already running (PID $((Get-Content $frontendPidFile).Trim()))." -ForegroundColor Green
} elseif (Test-PortOpen "127.0.0.1" $frontendPort) {
    Write-Host "[WARN] Port $frontendPort is already in use by another process; skipping frontend launch." -ForegroundColor Yellow
} else {
    $feOut = Join-Path $LogsDir "frontend.out.log"
    $feErr = Join-Path $LogsDir "frontend.err.log"
    $viteBin = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"
    $feProc = Start-Process -FilePath "node" `
        -ArgumentList "`"$viteBin`"","--host","127.0.0.1","--port","$frontendPort","--strictPort" `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput $feOut `
        -RedirectStandardError $feErr `
        -PassThru -WindowStyle Hidden
    Set-Content -Path $frontendPidFile -Value $feProc.Id
    Write-Host "[OK] Frontend started (PID $($feProc.Id)) on http://127.0.0.1:$frontendPort" -ForegroundColor Green
}

Write-Host "`nService URLs:" -ForegroundColor Cyan
Write-Host "  Dashboard : http://127.0.0.1:$frontendPort"
Write-Host "  API       : http://127.0.0.1:$backendPort/api/v1/health"
Write-Host "  API Docs  : http://127.0.0.1:$backendPort/docs"
Write-Host "  Logs      : $LogsDir"
