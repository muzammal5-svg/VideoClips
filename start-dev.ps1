#!/usr/bin/env pwsh
# start-dev.ps1 — Start all services for local development (Windows PowerShell)
# Run from the repo root: .\start-dev.ps1

Write-Host "=== VideoClips AI — Dev Start ===" -ForegroundColor Cyan

# Check Redis
$redis = Get-Process -Name "redis-server" -ErrorAction SilentlyContinue
if (-not $redis) {
    Write-Host "[Redis] Not running. Start Redis first:" -ForegroundColor Yellow
    Write-Host "  docker run -d -p 6379:6379 redis:7-alpine" -ForegroundColor Gray
    Write-Host "  -- OR install Redis for Windows" -ForegroundColor Gray
}

# Check .env
if (-not (Test-Path "backend\.env")) {
    Write-Host "[Backend] .env not found. Copying from .env.example..." -ForegroundColor Yellow
    Copy-Item "backend\.env.example" "backend\.env"
    Write-Host "  Edit backend\.env and add your OPENAI_API_KEY!" -ForegroundColor Red
}

if (-not (Test-Path "frontend\.env.local")) {
    Write-Host "[Frontend] .env.local not found. Copying from .env.example..." -ForegroundColor Yellow
    Copy-Item "frontend\.env.example" "frontend\.env.local"
}

Write-Host ""
Write-Host "Start these in separate terminals:" -ForegroundColor Green
Write-Host ""
Write-Host "  [1] API Server:" -ForegroundColor White
Write-Host "      cd backend" -ForegroundColor Gray
Write-Host "      .venv\Scripts\Activate.ps1" -ForegroundColor Gray
Write-Host "      uvicorn app.main:app --reload --port 8000" -ForegroundColor Gray
Write-Host ""
Write-Host "  [2] Celery Worker:" -ForegroundColor White
Write-Host "      cd backend" -ForegroundColor Gray
Write-Host "      .venv\Scripts\Activate.ps1" -ForegroundColor Gray
Write-Host "      celery -A app.workers.celery_app worker --loglevel=info -Q video,render -c 2" -ForegroundColor Gray
Write-Host ""
Write-Host "  [3] Frontend:" -ForegroundColor White
Write-Host "      cd frontend" -ForegroundColor Gray
Write-Host "      npm run dev" -ForegroundColor Gray
Write-Host ""
Write-Host "  API Docs: http://localhost:8000/api/docs" -ForegroundColor Cyan
Write-Host "  App:      http://localhost:3000" -ForegroundColor Cyan
