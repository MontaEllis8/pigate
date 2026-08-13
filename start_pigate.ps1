param(
    [switch]$NoBuild,
    [switch]$Silent
)

$ErrorActionPreference = "SilentlyContinue"
$ProjectRoot = $PSScriptRoot

if (-not $Silent) {
    Write-Host "=" * 50 -ForegroundColor Cyan
    Write-Host "  PiGate v2 - Quick Start" -ForegroundColor Cyan
    Write-Host "=" * 50 -ForegroundColor Cyan
}

# 1. Build frontend if needed (skip if dist already exists)
$distFile = Join-Path $ProjectRoot "frontend\dist\index.html"
$frontendDir = Join-Path $ProjectRoot "frontend"

if (-not (Test-Path $distFile)) {
    if (-not $Silent) { Write-Host "[1/3] Building frontend..." -ForegroundColor Yellow }
    $buildResult = & npm run build 2>&1
    $buildCode = $LASTEXITCODE
    if ($buildCode -ne 0 -and -not (Test-Path $distFile)) {
        # npm might need the right working directory
        Push-Location $frontendDir
        $buildResult = cmd /c ("npm run build 2>&1")
        $buildCode = $LASTEXITCODE
        Pop-Location
        if ($buildCode -ne 0) {
            if (-not $Silent) { Write-Host "[FAIL] Frontend build failed" -ForegroundColor Red }
            exit 1
        }
    }
} else {
    if (-not $Silent) { Write-Host "[1/3] Frontend OK" -ForegroundColor Green }
}

# 2. Kill old process on port 8787
if (-not $Silent) { Write-Host "[2/3] Cleaning up port 8787..." -ForegroundColor Yellow }
try {
    $connection = netstat -ano | Select-String ":8787"
    if ($connection) {
        $pidLine = $connection.ToString().Trim() -split '\s+'
        $oldPid = $pidLine[$pidLine.Count - 1]
        if ($oldPid -match '^\d+$') {
            Stop-Process -Id $oldPid -Force -ErrorAction Stop
            Start-Sleep -Seconds 1
            if (-not $Silent) { Write-Host "       Killed PID $oldPid" -ForegroundColor Gray }
        }
    }
} catch {}

# 3. Start server - use .NET Process directly to avoid PowerShell env inheritance issues
if (-not $Silent) { Write-Host "[3/3] Starting PiGate..." -ForegroundColor Yellow }
$serverDir = Join-Path $ProjectRoot "server"

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "python"
$psi.Arguments = "web.py"
$psi.WorkingDirectory = $serverDir
$psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$process = [System.Diagnostics.Process]::Start($psi)

# 4. Wait and verify
Start-Sleep -Seconds 5

try {
    $response = Invoke-WebRequest -Uri "http://localhost:8787/health" -UseBasicParsing -TimeoutSec 3
    if (-not $Silent) {
        Write-Host ""
        Write-Host "=" * 50 -ForegroundColor Cyan
        Write-Host "  PiGate is running!" -ForegroundColor Green
        Write-Host "  Open http://localhost:8787" -ForegroundColor White
        Write-Host "=" * 50 -ForegroundColor Cyan
    }
    return $true
} catch {
    Write-Host "[WARN] Server may not have started" -ForegroundColor Yellow
    Write-Host "       Try manual: cd $serverDir && python web.py" -ForegroundColor Gray
    return $false
}

if (-not $Silent) {
    Read-Host "`nPress Enter to close this window (server stays running)"
}