#!/usr/bin/env bash
set -euo pipefail

HERMES_ENV="${HOME}/.hermes/.env"
HERMES_CFG="${HOME}/.hermes/config.yaml"
HERMES_BIN="${HOME}/.local/bin/hermes"
PORT="${HERMES_DASHBOARD_PORT:-9120}"
HOST="${HERMES_DASHBOARD_HOST:-0.0.0.0}"

if grep -q "basic_auth:" "${HERMES_CFG}" 2>/dev/null; then
    unset HERMES_DASHBOARD_SESSION_TOKEN
elif [ -f "${HERMES_ENV}" ]; then
    TOKEN="$(grep -E '^API_SERVER_KEY=' "${HERMES_ENV}" | head -n1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" | tr -d '\r')"
    if [ -n "${TOKEN}" ]; then
        export HERMES_DASHBOARD_SESSION_TOKEN="${TOKEN}"
    fi
fi

exec "${HERMES_BIN}" dashboard --port "${PORT}" --host "${HOST}" --no-open --skip-build
