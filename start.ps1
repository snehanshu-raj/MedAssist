<#
    MedAssist AI - start both servers in one go.

        .\start.ps1            start backend + frontend
        .\start.ps1 -Setup     install dependencies first
        .\start.ps1 -Seed      load demo data, then start

    Each server opens in its own PowerShell window so you can read the logs.
    Close that window (or Ctrl+C in it) to stop one; .\stop.ps1 stops both.

    NOTE: keep this file pure ASCII. Windows PowerShell 5.1 reads .ps1 as ANSI
    unless the file has a UTF-8 BOM, so smart quotes and dashes break parsing.
#>
param(
    [switch]$Setup,
    [switch]$Seed
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

# ---- Setup ---------------------------------------------------------------
if ($Setup -or -not (Test-Path $python)) {
    Write-Step 'Creating the Python virtual environment'
    python -m venv (Join-Path $backend '.venv')

    Write-Step 'Installing Python dependencies (this takes a few minutes)'
    & $python -m pip install --quiet --upgrade pip
    & $python -m pip install -r (Join-Path $backend 'requirements.txt')
}

if ($Setup -or -not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Write-Step 'Installing frontend dependencies'
    Push-Location $frontend
    npm install
    Pop-Location
}

# ---- Environment file ----------------------------------------------------
$envFile = Join-Path $backend '.env'
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $backend '.env.example') $envFile
    Write-Host "`nCreated backend\.env - add your GEMINI_API_KEY to it." -ForegroundColor Yellow
    Write-Host "Get a free key at https://aistudio.google.com/apikey`n" -ForegroundColor Yellow
}

if (-not (Select-String -Path $envFile -Pattern '^GEMINI_API_KEY=.+' -Quiet)) {
    Write-Host 'WARNING: GEMINI_API_KEY is not set in backend\.env.' -ForegroundColor Yellow
    Write-Host '         Uploads and chat will show a setup message until you add one.' -ForegroundColor Yellow
}

# ---- Free the ports ------------------------------------------------------
# A previous run left holding 8000/5173 would make the new server fail or,
# worse, silently serve stale code from the old process.
foreach ($p in 8000, 5173) {
    $conns = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
    foreach ($procId in ($conns.OwningProcess | Select-Object -Unique)) {
        Write-Host "Freeing port $p (stopping PID $procId)" -ForegroundColor DarkGray
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
}

# ---- Demo data -----------------------------------------------------------
if ($Seed) {
    Write-Step 'Loading demo data'
    Push-Location $backend
    & $python -m app.seed_demo
    Pop-Location
}

# ---- Launch --------------------------------------------------------------
Write-Step 'Starting the backend on http://localhost:8000'
Start-Process powershell -ArgumentList @(
    '-NoExit', '-Command',
    "Set-Location '$backend'; & '$python' -m uvicorn app.main:app --port 8000"
)

Start-Sleep -Seconds 4

Write-Step 'Starting the frontend on http://localhost:5173'
Start-Process powershell -ArgumentList @(
    '-NoExit', '-Command',
    "Set-Location '$frontend'; npm run dev"
)

Start-Sleep -Seconds 4
Write-Host "`nMedAssist AI is starting up." -ForegroundColor Green
Write-Host '  App      http://localhost:5173'
Write-Host '  API docs http://localhost:8000/docs'
Write-Host '  Stop     .\stop.cmd'
Start-Process 'http://localhost:5173'
