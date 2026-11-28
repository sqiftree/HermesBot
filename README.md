# Hermes-Tele — Hermes Agent + Telegram Bot Bridge (WSL2 Ubuntu)

Bridge Telegram dua arah untuk **Nous Research Hermes Agent** di **Ubuntu WSL2**, terinspirasi dari [`fritzuu/agy-telegrambot`](https://github.com/fritzuu/agy-telegrambot) dan dirancang agar **Hermes Desktop Windows** maupun **Telegram Bot** bekerja pada ruang isolasi WSL2 yang sama (`~/hermes-workspace`).

## Arsitektur Singkat

```text
Telegram (HP/Desktop) ──▶ Hermes-Tele (bot.py di WSL2)
                               │  HTTP SSE (/v1/chat/completions)
                               ▼
Hermes Desktop (Win)  ──▶ Hermes Gateway (127.0.0.1:8642 di WSL2)
                               │
                               ├── Workspace Terisolasi: ~/hermes-workspace
                               └── Providers:
                                   • Antigravity OAuth (Google AI Pro Jio: gemini-3.8-flash, gemini-4-hydrogen)
                                   • OpenRouter Free (DeepSeek V4 Flash, DeepSeek R1, Kimi K3)
                                   • NVIDIA NIM Free (DeepSeek V3.2, Kimi K2)
```

## 1. Setup Otomatis di Ubuntu WSL2

Jalankan dari direktori proyek:

```bash
chmod +x run.sh scripts/setup_wsl_hermes.sh
./scripts/setup_wsl_hermes.sh
```

Script ini akan:
- Membuat ruang kerja isolasi `~/hermes-workspace`.
- Memasang `uv` dan **Hermes Agent** di WSL Ubuntu (jika belum ada).
- Mengonfigurasi `~/.hermes/config.yaml` (`terminal.cwd: ~/hermes-workspace`, `api_server.enabled: true`, provider `nvidia`).
- Menyiapkan `~/.hermes/.env` dan mengisi `HERMES_API_KEY` ke `.env` bot secara otomatis.

## 2. Hubungkan Model AI

### A. Gemini Flash 3.8 & Hydrogen 4 (Akun Google AI Pro Jio via Antigravity)
Script setup otomatis memasang `agy` CLI dan plugin `antigravity-subscription-directsdk`.
Di terminal WSL Ubuntu, login sekali ke `agy`:
```bash
agy
```
Ikuti link login browser dengan akun Google AI Pro Jio kamu, lalu cek di `hermes model` dan pilih **Antigravity Subscription DirectSDK** (`gemini-3.8-flash` / `gemini-4-hydrogen`).

### B. Model Gratis China (DeepSeek & Kimi)
Tambahkan salah satu atau kedua API key gratis ini di `~/.hermes/.env`:
- **OpenRouter (gratis dengan suffix `:free`):** daftar di [openrouter.ai](https://openrouter.ai) lalu isi `OPENROUTER_API_KEY=...`
- **NVIDIA NIM (kredit developer gratis tanpa kartu kredit):** daftar di [build.nvidia.com](https://build.nvidia.com) lalu isi `NVIDIA_API_KEY=...`

Daftar model bisa disesuaikan kapan saja di [models.json](file:///home/vic/Hermes-Tele/models.json) atau diganti lewat Telegram dengan `/model`.

## 3. Hubungkan Telegram Bot & Hermes Desktop Windows

1. Buat bot di [@BotFather](https://t.me/BotFather) dan isi `TELEGRAM_BOT_TOKEN` serta `ALLOWED_TELEGRAM_USERS` di `.env`.
2. Jalankan Hermes Gateway di WSL2:
   ```bash
   hermes gateway run
   ```
3. Jalankan Telegram Bot di terminal WSL2 lain:
   ```bash
   ./run.sh
   ```
4. Buka **Hermes Desktop** di Windows supaya menyambung ke ruang WSL2 ini:
   - Jalankan Dashboard Backend di WSL2 (port `9120` agar tidak bentrok dengan port lokal `9119` milik Hermes Desktop Windows):
     ```bash
     ./scripts/start_wsl_dashboard.sh
     ```
   - Di Hermes Desktop Windows, buka **Settings → Gateways → Remote gateway**, isi **Remote URL** `http://localhost:9120` (atau IP WSL jika perlu), klik **Test remote**, lalu masukkan **Session token** dari `HERMES_API_KEY` di `.env` (atau jalankan [launch_hermes_desktop_wsl.ps1](file:///home/vic/Hermes-Tele/scripts/launch_hermes_desktop_wsl.ps1) dari PowerShell Windows).

## 4. Background Service (`systemd --user`) di WSL2

Supaya **Hermes Gateway (:8642)**, **Dashboard (:9120)**, dan **Telegram Bot** jalan otomatis di background tanpa membuka terminal manual:

```bash
chmod +x scripts/install_systemd_services.sh
./scripts/install_systemd_services.sh
```

Perintah manajemen:
- Cek status: `systemctl --user status hermes-gateway hermes-dashboard hermes-tele-bot`
- Restart setelah ubah `.env`: `systemctl --user restart hermes-gateway hermes-dashboard hermes-tele-bot`
- Lihat log bot: `journalctl --user -u hermes-tele-bot -f`

## 5. Perintah Telegram Utama

| Perintah | Fungsi |
| :--- | :--- |
| `/model` | Ganti model AI (Gemini 3.8 Flash, Hydrogen 4, DeepSeek, Kimi) |
| `/gateway` | Cek status Hermes WSL Gateway & provider keys |
| `/menu` | Dashboard quick actions (Git status, Telemetry, Screenshot, Projects) |
| `/projects` | Switcher folder proyek WSL dengan tombol inline |
| `/pwd` / `/cd` | Cek atau pindah workspace (dibatasi di dalam home WSL) |
| `/sys` | Pantau RAM, disk, CPU load WSL2 & baterai host |
| `/awake [on/off]` | Anti-sleep Windows dari WSL |
| `/screen` | Screenshot desktop Windows & kirim ke Telegram |
| `/get <file>` | Unduh file dari WSL (file sensitif & `.env` diblokir) |
| `/sh <cmd>` / `$ <cmd>` | Jalankan bash WSL instan |
| `/new` / `/stop` | Reset sesi atau batalkan tugas berjalan |
