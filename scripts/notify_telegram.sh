#!/usr/bin/env bash
# =============================================================================
# notify_telegram.sh - Kirim notifikasi proaktif langsung ke Telegram Yashif
# Penggunaan:
#   ./scripts/notify_telegram.sh "Build selesai! Hasil test 100% lolos."
#   ./scripts/notify_telegram.sh "Error pada server:" /path/to/log.txt
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

# Muat kredensial dari ~/.hermes/.env atau .env repo
ENV_FILE="${HOME}/.hermes/.env"
if [[ ! -f "$ENV_FILE" && -f "$REPO_DIR/.env" ]]; then
  ENV_FILE="$REPO_DIR/.env"
fi

if [[ -f "$ENV_FILE" ]]; then
  # Ambil token bot & chat ID tanpa mengekspos rahasia lain
  BOT_TOKEN="$(grep -E '^TELEGRAM_BOT_TOKEN=' "$ENV_FILE" | cut -d '=' -f2- | tr -d '"' | tr -d "'")"
  CHAT_ID="$(grep -E '^ALLOWED_TELEGRAM_USERS=' "$ENV_FILE" | cut -d '=' -f2- | cut -d ',' -f1 | tr -d '"' | tr -d "'")"
fi

BOT_TOKEN="${BOT_TOKEN:-}"
CHAT_ID="${CHAT_ID:-8095061547}"

if [[ -z "$BOT_TOKEN" ]]; then
  echo "[Error] TELEGRAM_BOT_TOKEN tidak ditemukan di $ENV_FILE" >&2
  exit 1
fi

MESSAGE="${1:-Halo dari WSL2 Hermes Agent!}"
ATTACHMENT="${2:-}"

# Jika ada file lampiran teks/log
if [[ -n "$ATTACHMENT" && -f "$ATTACHMENT" ]]; then
  echo "Mengirim dokumen: $ATTACHMENT..."
  curl -s -F chat_id="$CHAT_ID" \
       -F caption="$MESSAGE" \
       -F document=@"$ATTACHMENT" \
       "https://api.telegram.org/bot${BOT_TOKEN}/sendDocument" > /dev/null
  echo "Dokumen berhasil dikirim ke Telegram!"
  exit 0
fi

# Kirim pesan teks standar
echo "Mengirim pesan teks ke Telegram ($CHAT_ID)..."
curl -s -X POST "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
     -d chat_id="$CHAT_ID" \
     -d text="$MESSAGE" \
     -d parse_mode="Markdown" > /dev/null

echo "Notifikasi berhasil dikirim!"
