# Arsip Riset: Custom Telegram Bot Bridge (Legacy)

Folder ini berisi kode dan riset integrasi custom Python bridge (`bot.py`) sebelum migrasi penuh ke **Hermes Native Gateway**.

## 📁 Berkas di Folder Ini
- **`bot.py`**: Custom Telegram Bot script yang berkomunikasi via REST API Server (`127.0.0.1:8642`). Dilengkapi dengan penanganan command custom (`/sys`, `/ping`, `/screen`, `/projects`, `/pwd`, `/menu`).
- **`models.json` & `config.json`**: Konfigurasi daftar model custom dan parameter koneksi.
- **`requirements.txt` & `run.sh`**: Dependensi `python-telegram-bot`, `aiohttp`, dan script peluncur bot.
- **`hermes-tele-bot.service`**: Unit file systemd untuk menjalankan custom bot di background.
- **`tests/`**: Unit test untuk validasi endpoint dan command handling.

## 💡 Status Riset
Kode di dalam folder ini tidak dibuang atau hilang, melainkan diarsipkan agar root repositori bersih dan fokus pada integrasi native real-time Hermes Gateway + Hermes Desktop.

Fitur-fitur unggulan dari riset ini (seperti screenshot desktop, status sistem WSL, dan kontrol file) kini diadopsi langsung sebagai modul tools/skills bawaan Hermes Agent.
