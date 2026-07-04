
Write-Host "🚀 Starting Integrated Telegram Academic Assistant..." -ForegroundColor Green

# 1. Start the FastAPI Backend Server in a new window
Write-Host "Launching Backend API (uvicorn)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "python -m uvicorn app.main:app --reload"

# Wait 5 seconds for the API to boot up
Write-Host "Waiting for API to initialize..." -ForegroundColor Yellow
Start-Sleep -Seconds 5

# 2. Start the Telegram Bot in a new window
Write-Host "Launching Telegram Bot..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "python -m app.bot_runner"

Write-Host "✅ System is running!" -ForegroundColor Green
Write-Host "You should see two new PowerShell windows."
Write-Host "1. Backend Server (API)"
Write-Host "2. Telegram Bot"
