# Researcher Agent — Environment Setup Script (Windows PowerShell 5.1+)
# Idempotent: creates/reuses .env, backend\.venv, frontend node_modules, portable PostgreSQL cluster, and runs Alembic migrations.
# Never overwrites existing user data or .env.

[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot "backend"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$VenvDir = Join-Path $BackendDir ".venv"
$EnvFile = Join-Path $ProjectRoot ".env"
$EnvExample = Join-Path $ProjectRoot ".env.example"
$DataReports = Join-Path $ProjectRoot "data\reports"
$DataLogs = Join-Path $ProjectRoot "data\logs"
$PidsDir = Join-Path $ProjectRoot ".runtime\pids"
$PgBinDir = Join-Path $ProjectRoot ".runtime\postgresql\pgsql\bin"
$PgDataDir = Join-Path $ProjectRoot ".runtime\postgresql\pgdata"

function New-RandomHex([int]$ByteLength = 32) {
    $bytes = New-Object byte[] $ByteLength
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
}

function Find-Python312 {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "C:\Python312\python.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    $py = Get-Command python -ErrorAction SilentlyContinue
    if ($py) { return $py.Source }
    throw "Python 3.12+ not found. Please install Python 3.12."
}

Write-Host "=== Researcher Agent Setup ===" -ForegroundColor Cyan

# 1. Required directories
foreach ($d in @($DataReports, $DataLogs, $PidsDir)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

# 2. Create .env with strong random local secrets if missing
if (-not (Test-Path $EnvFile)) {
    if (-not (Test-Path $EnvExample)) { throw ".env.example missing." }
    $secretKey = New-RandomHex 32
    $pgPassword = New-RandomHex 20
    $content = Get-Content $EnvExample -Raw
    $content = $content -replace "SECRET_KEY=replace-with-random-64-hex-chars", "SECRET_KEY=$secretKey"
    $content = $content -replace "POSTGRES_PASSWORD=replace-with-strong-local-password", "POSTGRES_PASSWORD=$pgPassword"
    $content = $content -replace "replace-with-strong-local-password", $pgPassword
    [System.IO.File]::WriteAllText($EnvFile, $content, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "[OK] Created .env with freshly generated local secrets." -ForegroundColor Green
} else {
    Write-Host "[OK] Preserved existing .env file." -ForegroundColor Green
}

# 3. Read POSTGRES settings from .env
$envMap = @{}
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$") {
        $envMap[$Matches[1]] = $Matches[2].Trim()
    }
}

# 4. Python virtual environment + backend dependencies
$PythonExe = Find-Python312
Write-Host "[INFO] Using Python: $PythonExe"
if (-not (Test-Path (Join-Path $VenvDir "Scripts\python.exe"))) {
    & $PythonExe -m venv $VenvDir
    Write-Host "[OK] Created backend\.venv." -ForegroundColor Green
} else {
    Write-Host "[OK] Reusing existing backend\.venv." -ForegroundColor Green
}
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip --quiet
& $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Backend pip install failed." }
Write-Host "[OK] Backend dependencies installed." -ForegroundColor Green

# 5. Frontend dependencies
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw "npm.cmd not found. Install Node.js LTS."
}
Push-Location $FrontendDir
try {
    & npm.cmd install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "Frontend npm install failed." }
    Write-Host "[OK] Frontend dependencies installed." -ForegroundColor Green
} finally {
    Pop-Location
}

# 6. Initialize portable PostgreSQL cluster if binaries exist and pgdata is missing
if (Test-Path (Join-Path $PgBinDir "initdb.exe")) {
    $envMap = @{}
    Get-Content $EnvFile | ForEach-Object {
        if ($_ -match "^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$") {
            $envMap[$Matches[1]] = $Matches[2].Trim()
        }
    }
    $pgPass = $envMap["POSTGRES_PASSWORD"]
    $pgUser = $envMap["POSTGRES_USER"]
    $pgDb = $envMap["POSTGRES_DB"]
    $pgPort = if ($envMap["POSTGRES_PORT"]) { $envMap["POSTGRES_PORT"] } else { "5432" }

    if (-not (Test-Path (Join-Path $PgDataDir "PG_VERSION"))) {
        Write-Host "[INFO] Initializing local PostgreSQL 16 data directory..."
        New-Item -ItemType Directory -Force -Path $PgDataDir | Out-Null
        $pwFile = Join-Path $env:TEMP ("ra_pgpw_" + [guid]::NewGuid().ToString("N") + ".txt")
        try {
            [System.IO.File]::WriteAllText($pwFile, $pgPass, (New-Object System.Text.UTF8Encoding($false)))
            & (Join-Path $PgBinDir "initdb.exe") -D $PgDataDir -U "postgres" --pwfile=$pwFile --encoding=UTF8 --locale=C --auth=scram-sha-256
            if ($LASTEXITCODE -ne 0) { throw "initdb failed." }
            $confPath = Join-Path $PgDataDir "postgresql.conf"
            Add-Content -Path $confPath -Value "`nlisten_addresses = '127.0.0.1'`nport = $pgPort`n"
            Write-Host "[OK] Portable PostgreSQL initialized (loopback-only)." -ForegroundColor Green
        } finally {
            if (Test-Path $pwFile) { Remove-Item -Force $pwFile }
        }
    } else {
        Write-Host "[OK] Reusing existing PostgreSQL data directory." -ForegroundColor Green
    }

    # Ensure dedicated app role and database exist when PostgreSQL is reachable
    $psql = Join-Path $PgBinDir "psql.exe"
    $env:PGPASSWORD = $pgPass
    try {
        $probe = & $psql -h 127.0.0.1 -p $pgPort -U postgres -d postgres -tAc "SELECT 1" 2>$null
        if ($LASTEXITCODE -eq 0 -and (($probe -join "").Trim() -eq "1")) {
            $u = (& $psql -h 127.0.0.1 -p $pgPort -U postgres -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname='$pgUser'") -join ""
            if ($u.Trim() -ne "1") {
                & $psql -h 127.0.0.1 -p $pgPort -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE ROLE $pgUser WITH LOGIN PASSWORD '$pgPass' NOSUPERUSER NOCREATEDB NOCREATEROLE;"
                if ($LASTEXITCODE -ne 0) { throw "Failed to create role $pgUser." }
                Write-Host "[OK] Created PostgreSQL role '$pgUser'." -ForegroundColor Green
            }
            $d = (& $psql -h 127.0.0.1 -p $pgPort -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$pgDb'") -join ""
            if ($d.Trim() -ne "1") {
                & $psql -h 127.0.0.1 -p $pgPort -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $pgDb OWNER $pgUser;"
                if ($LASTEXITCODE -ne 0) { throw "Failed to create database $pgDb." }
                Write-Host "[OK] Created PostgreSQL database '$pgDb'." -ForegroundColor Green
            }
        }
    } finally {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}

Write-Host "[INFO] Run .\scripts\start.ps1 (or .\scripts\migrate.ps1 once PostgreSQL is running) to launch the stack." -ForegroundColor Cyan
