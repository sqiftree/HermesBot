# 🤖 Hermes-Tele (Telegram Bot & Desktop Bridge)

Panduan lengkap integrasi **Telegram** dengan **Hermes Agent** di WSL2 Ubuntu, terhubung secara sinkron dan real-time ke **Hermes Desktop Windows**.

---

## 📐 Arsitektur Sistem

```text
┌────────────────────────────────────────────────────────┐
│                   TELEGRAM USER                        │
│               (HP / Tablet / Web / PC)                 │
└──────────────────────────┬─────────────────────────────┘
                           │ Pesan Chat / Slash Commands
                           ▼
┌────────────────────────────────────────────────────────┐
│                     WSL2 (UBUNTU)                      │
│                                                        │
│  [1] Hermes Native Gateway (:8642 / Telegram Service) │
│      ├── Sesi Telegram kontinu & real-time            │
│      ├── Tools Execution, Persistent Memory & Skills   │
│      └── Slash Commands: /new, /model, /status, /stop │
│                                                        │
│  [2] Hermes Dashboard Backend (Port :9120)            │
│      └── API & WebSocket Dashboard untuk UI Desktop   │
└──────────────────────────┬─────────────────────────────┘
                           │ WebSocket / HTTP (:9120)
                           ▼
┌────────────────────────────────────────────────────────┐
│                HERMES DESKTOP (WINDOWS)                │
│                                                        │
│  • Sidebar SESSIONS -> Tab TELEGRAM (Real-time sync)   │
│  • Monitoring tool calls, file edits, & chat status    │
└────────────────────────────────────────────────────────┘
```

---

## 🌟 Dua Mode Menghubungkan Telegram ke Hermes

Repo ini mendukung dua pendekatan integrasi Telegram:

### 1. Mode Native Gateway (`hermes gateway`) — *Direkomendasikan*
- Menggunakan integrasi platform resmi Hermes.
- **Keunggulan:** Seluruh chat Telegram masuk ke satu sesi kontinu di Hermes Desktop di bawah section **`TELEGRAM`** (lengkap dengan icon Telegram, bukan terpisah-pisah di `API`).
- **Fitur:** Dukungan penuh tool-calling, inline media, persistent memory, dan auto-sync ke Desktop.

### 2. Mode Custom Python Bridge (`bot.py`)
- Menggunakan script Python mandiri yang berkomunikasi via REST API Server (`127.0.0.1:8642`).
- **Keunggulan:** Cocok jika membutuhkan custom logic, custom command handler (`/ping`, `/gateway`), atau pesan fallback interaktif.

---

## 🔌 Pembagian Port Penting (WSL2 ↔ Windows)

Supaya koneksi tidak bentrok dan berjalan mulus:

| Port | Komponen | Fungsi |
|---|---|---|
| **`9120`** | **Dashboard Backend (WSL2)** | Endpoint yang dimasukkan ke **Hermes Desktop Windows** (*Settings → Gateways → Remote gateway*). Diset `9120` agar tidak bentrok dengan port default `9119` lokal Windows. |
| **`8642`** | **Hermes API Server (WSL2)** | Port REST API (OpenAI-compatible) untuk script bridge atau integrasi aplikasi pihak ketiga. |

---

## 🎮 Panduan Perintah Chat & Manajemen Sesi

Saat mengobrol dengan Hermes di Telegram, kamu bisa menggunakan perintah-perintah berikut:

### 1. Manajemen Sesi
- **`/new`** (atau **`/reset`**): Memulai sesi percakapan baru yang fresh dan bersih (context history di-reset, tapi persistent memory/skills tetap tersimpan).
- **`/status`**: Melihat model aktif, token usage, sisa context window, dan direktori kerja agent.

### 2. Mengganti Model AI
- **`/model`**: Memunculkan daftar model yang terkonfigurasi dengan tombol interaktif untuk memilih.
- **`/model <nama-model>`**: Mengganti model aktif untuk sesi saat ini (contoh: `/model gemini-2.5-flash`, `/model gpt-4o`, `/model claude-3-5-sonnet`).
- **`/model <nama-model> --global`**: Mengganti model aktif sekaligus menyimpannya sebagai default permanen di `config.yaml`.

> **Catatan Penting:** Perintah `/model` memiliki proteksi `busy_policy: reject`. Jika agent **sedang aktif memproses pesan atau menjalankan tools**, kirim **`/stop`** terlebih dahulu untuk membatalkan proses, baru kemudian ganti model.

### 3. Kontrol Eksekusi
- **`/stop`**: Membatalkan perintah, tool call, atau loop eksekusi yang sedang berjalan di background.
- **`/ping`**: Cek latensi dan respon bot.
- **`/gateway`**: Cek status konektivitas Hermes Gateway di WSL2.

---

## 🚀 Panduan Setup Cepat

### Langkah 1: Jalankan Hermes Dashboard di WSL2
Agar Hermes Desktop di Windows bisa memantau sesi WSL2:
```bash
hermes dashboard --port 9120 --host 0.0.0.0 --no-open --skip-build
```

### Langkah 2: Hubungkan Hermes Desktop di Windows
1. Buka aplikasi **Hermes Desktop** di Windows.
2. Buka menu **Settings** ⚙️ → **Gateways** → **Remote gateway**.
3. Masukkan **Remote URL**: `http://localhost:9120`.
4. Masukkan **Session token** (ambil dari `API_SERVER_KEY` di `~/.hermes/.env`).
5. Klik **Test remote** / **Connect**.

### Langkah 3: Setup Telegram Gateway
Jalankan konfigurasi gateway Telegram bawaan Hermes di WSL2:
```bash
hermes gateway setup telegram
```
Masukkan Bot Token yang kamu dapatkan dari [@BotFather](https://t.me/BotFather), lalu jalankan gateway:
```bash
hermes gateway run
```

### Langkah 4: Jalankan Otomatis di Background (Systemd)
Agar service otomatis berjalan tanpa perlu membuka jendela terminal WSL setiap saat:
```bash
# Setup service untuk Custom Bot / Gateway
mkdir -p ~/.config/systemd/user
cp scripts/hermes-tele-bot.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now hermes-tele-bot.service

# Cek status & logs
systemctl --user status hermes-tele-bot.service
journalctl --user -u hermes-tele-bot.service -f
```

---

## 💡 Tips & Trik Tracking di Desktop

- Buka tab **`SESSIONS`** di sidebar kiri Hermes Desktop.
- Chat Telegram kamu akan otomatis berkumpul di bawah kategori **`TELEGRAM`**.
- Kamu bisa melihat langsung proses eksekusi terminal, perubahan file, dan riwayat tools yang dijalankan Hermes saat kamu memerintahkannya lewat HP di Telegram!

---

## 📄 Lisensi
MIT License. Dibuat untuk ekosistem open-source Nous Research Hermes Agent.