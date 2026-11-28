#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"

mkdir -p "${SYSTEMD_USER_DIR}"

cp "${SCRIPT_DIR}/hermes-gateway.service" "${SYSTEMD_USER_DIR}/hermes-gateway.service"
cp "${SCRIPT_DIR}/hermes-dashboard.service" "${SYSTEMD_USER_DIR}/hermes-dashboard.service"
cp "${SCRIPT_DIR}/hermes-tele-bot.service" "${SYSTEMD_USER_DIR}/hermes-tele-bot.service"

systemctl --user daemon-reload
systemctl --user enable --now hermes-gateway.service hermes-dashboard.service hermes-tele-bot.service

echo "Service systemd --user berhasil dipasang dan dijalankan."
systemctl --user --no-pager status hermes-gateway.service hermes-dashboard.service hermes-tele-bot.service || true
