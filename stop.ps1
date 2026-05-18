# Stop interview-prep containers. Data preserved.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "==> Stopping interview-prep..." -ForegroundColor Cyan
docker compose down
Write-Host "==> Stopped. Data preserved in Docker volumes." -ForegroundColor Green
