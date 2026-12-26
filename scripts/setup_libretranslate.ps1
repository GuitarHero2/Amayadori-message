# Install isolated LibreTranslate sidecar into .venv-libretranslate (keeps main FastAPI venv clean)
param(
    [string]$LoadOnly = "en,es,sv,ja"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv-libretranslate\Scripts\python.exe")) {
    Write-Host "Creating isolated .venv-libretranslate (Python 3.12)..."
    uv venv .venv-libretranslate --python 3.12
}

Write-Host "Installing LibreTranslate into .venv-libretranslate..."
uv pip install --python ".venv-libretranslate\Scripts\python.exe" libretranslate

Write-Host "Done! Start Amayadori-messages and click 'Start local LibreTranslate' under Settings -> General -> Language."
Write-Host "Recommended languages on first boot: $LoadOnly"
