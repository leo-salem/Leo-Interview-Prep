# One-command startup for interview-prep. Run with:    start.bat   (or .\start.ps1)
#
# Every run:
#   1. Builds + starts Postgres, Redis, the migrator, and the API
#   2. Seeds content from content/*.yaml (Turn 2 onwards; no-op until then)
#   3. Opens http://localhost:8001 in your browser

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> interview-prep starting..." -ForegroundColor Cyan

# 1. Docker reachable?
try {
    docker version --format '{{.Server.Version}}' | Out-Null
} catch {
    Write-Host "ERROR: Docker Desktop is not running. Start it and try again." -ForegroundColor Red
    exit 1
}

# 2. .env from template if missing
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "    Created .env from .env.example" -ForegroundColor Yellow
}

# 3. Build + start
Write-Host "==> Building & starting containers..." -ForegroundColor Cyan
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 4. Wait for API
Write-Host "==> Waiting for API to be ready..." -ForegroundColor Cyan
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:8001/health" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ready) {
    Write-Host "API didn't respond within 30s. Check 'docker compose logs api'." -ForegroundColor Red
    exit 1
}

# 5. Seed content (no-op until Turn 2 lands)
Write-Host "==> Seeding content (idempotent)..." -ForegroundColor Cyan
docker compose exec -T api python -m scripts.seed_content
if ($LASTEXITCODE -ne 0) {
    Write-Host "    (Seed returned non-zero, but dashboard will still open.)" -ForegroundColor Yellow
}

# 6. Open browser
Write-Host ""
Write-Host "==> Dashboard ready: http://localhost:8001" -ForegroundColor Green
Start-Process "http://localhost:8001"
