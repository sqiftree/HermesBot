#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

export PATH="$HOME/.local/bin:$PATH"

if [ ! -d ".venv" ]; then
    echo "Membuat virtual environment Python 3.12..."
    if command -v uv >/dev/null 2>&1; then
        uv venv --python 3.12 .venv || uv venv .venv
        uv pip install --python .venv/bin/python \
            "python-telegram-bot[job-queue]>=21.0" \
            "python-dotenv>=1.0" \
            "httpx[http2]>=0.27" \
            "pyyaml>=6.0" \
            "pillow>=10.0" \
            "faster-whisper>=1.0" \
            "av<14" \
            "pytest>=8.0"
    else
        PY_BIN="$(command -v python3.12 || command -v python3)"
        "$PY_BIN" -m venv .venv
        .venv/bin/pip install --upgrade pip
        .venv/bin/pip install \
            "python-telegram-bot[job-queue]>=21.0" \
            "python-dotenv>=1.0" \
            "httpx[http2]>=0.27" \
            "pyyaml>=6.0" \
            "pillow>=10.0" \
            "faster-whisper>=1.0" \
            "av<14" \
            "pytest>=8.0"
    fi
fi

echo "Menjalankan Hermes-Tele Bot di WSL2 Ubuntu..."
exec .venv/bin/python bot.py
