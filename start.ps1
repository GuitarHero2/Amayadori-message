# Amayadori-messages local startup script
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment..."
    uv venv .venv --python 3.12
    uv pip install --python ".venv\Scripts\python.exe" -e ".[dev]"
}

if (-not (Test-Path "web\dist\index.html") -and (Test-Path "web\package.json")) {
    Write-Host "Building web interface..."
    Push-Location web
    if (-not (Test-Path "node_modules")) {
        npm.cmd install
    }
    npm.cmd run build
    Pop-Location
}

Write-Host "Starting Amayadori-messages on http://127.0.0.1:8770 ..."
& ".venv\Scripts\python.exe" -m amayadori_messages.main
