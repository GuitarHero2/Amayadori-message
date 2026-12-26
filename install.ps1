# Amayadori-messages Windows Installer
# Run in PowerShell: .\install.ps1 [-WithLibreTranslate]
param(
    [switch]$WithLibreTranslate
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "=== Amayadori-messages (Windows Installer) ==="

# 1. Ensure uv is installed
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv package manager..."
    irm https://astral.sh/uv/install.ps1 | iex
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

# 2. Create Python 3.12 virtualenv & install package
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python 3.12 virtual environment..."
    uv venv .venv --python 3.12
}
Write-Host "Installing Amayadori-messages backend dependencies..."
uv pip install --python ".venv\Scripts\python.exe" -e ".[dev]"

# 3. Generate .env with a random admin key if missing
if (-not (Test-Path ".env")) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $key = "am_" + ([Convert]::ToBase64String($bytes) -replace "\+", "-" -replace "/", "_" -replace "=", "")
    @"
AMAYADORI_MSG_HOST=127.0.0.1
AMAYADORI_MSG_PORT=8770
AMAYADORI_MSG_ADMIN_KEY=$key
AMAYADORI_MSG_USER_NAME=User
AMAYADORI_MSG_SECRETS_BACKEND=dpapi
AMAYADORI_MSG_ALLOW_SELF_REGISTRATION=false
"@ | Set-Content -Path ".env" -Encoding UTF8
    Write-Host "Generated .env with a random AMAYADORI_MSG_ADMIN_KEY (keep this file private)."
} else {
    Write-Host "Keeping existing .env file."
}

# 4. Build the web UI (requires Node.js / npm)
if ((Test-Path "web\package.json") -and (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Write-Host "Building web UI..."
    Push-Location web
    npm.cmd ci
    if ($LASTEXITCODE -ne 0) { npm.cmd install }
    npm.cmd run build
    Pop-Location
} else {
    Write-Warning "Node.js/npm not found — skipping web UI build. Install Node.js 20+ and run: cd web; npm.cmd install; npm.cmd run build"
}

# 5. Optional local LibreTranslate + NLLB-200 sidecar environment
if ($WithLibreTranslate) {
    Write-Host "Setting up isolated translation runtime (.venv-libretranslate)..."
    & "$PSScriptRoot\scripts\setup_libretranslate.ps1"
}

Write-Host ""
Write-Host "Installation complete!"
Write-Host "Next steps:"
Write-Host "  1. Run .\start.ps1"
Write-Host "  2. Open http://127.0.0.1:8770 and create your admin account"
Write-Host "  3. Add your Gmail OAuth credentials in Settings -> Accounts"
Write-Host "  (Docs: docs\INSTALL.md and docs\API.md)"
