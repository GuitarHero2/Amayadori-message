#!/usr/bin/env bash
# Install isolated local LibreTranslate + CTranslate2 (NLLB-200) runtime (.venv-libretranslate) on Linux
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv is required. Install it from https://docs.astral.sh/uv/"
  exit 1
fi

if [ ! -x ".venv-libretranslate/bin/python" ]; then
  echo "Creating isolated .venv-libretranslate (Python 3.12)..."
  uv venv .venv-libretranslate --python 3.12
fi

echo "Installing LibreTranslate + CTranslate2 + SentencePiece..."
uv pip install --python ".venv-libretranslate/bin/python" \
  "libretranslate==1.11.0" \
  "ctranslate2>=4.5" \
  "sentencepiece>=0.2"

echo "Done! Select NLLB-200 (Local) or LibreTranslate in Settings -> General -> Language."
