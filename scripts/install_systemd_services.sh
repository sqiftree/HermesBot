#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"

echo "[1/4] Menyiapkan direktori systemd user..."
mkdir -p "$SYSTEMD_USER_DIR"

echo "[2/4] Menyalin unit files (Gateway & Dashboard)..."
cp "$SCRIPT_DIR/hermes-dashboard.service" "$SYSTEMD_USER_DIR/"
cp "$SCRIPT_DIR/hermes-gateway.service" "$SYSTEMD_USER_DIR/"

echo "[3/4] Reload daemon systemd user..."
systemctl --user daemon-reload

echo "[4/4] Mengaktifkan dan menyalakan services..."
systemctl --user enable --now hermes-dashboard.service hermes-gateway.service

echo "Selesai! Status service Hermes:"
systemctl --user --no-pager status hermes-dashboard.service hermes-gateway.service || true
