# 🤖 HermesBot (Telegram & Desktop WSL2 Bridge)

Integrasi sinkron dan real-time antara **Telegram** dengan **Hermes Agent** di WSL2 Ubuntu, terhubung langsung ke **Hermes Desktop Windows**.

---

## 📐 Arsitektur Sistem Real-Time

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

## 📁 Struktur Direktori Repositori

```text
HermesBot/
├── README.md                     # Panduan komprehensif setup & operasional
├── scripts/
│   ├── hermes-gateway.service       # Service systemd untuk Telegram Gateway
│   ├── hermes-dashboard.service     # Service systemd untuk Dashboard Backend (:9120)
│   ├── install_systemd_services.sh  # Script instalasi & aktivasi autostart service
│   ├── start_wsl_dashboard.sh       # Runner manual dashboard backend
│   ├── launch_hermes_desktop_wsl.ps1# Launcher helper untuk Windows PowerShell
│   ├── setup_wsl_hermes.sh          # Setup otomatis environment WSL2
│   └── capture_screen.sh           # Helper screenshot desktop Windows dari WSL
└── legacy/                      # Arsip riset custom Python bot bridge (bot.py, tests, dll)
```

> **Catatan Riset:** Seluruh riset script custom bridge (`bot.py`, `models.json`, `run.sh`, `tests/`) tersimpan aman di folder **`legacy/`** dan di riwayat Git. Repositori utama kini difokuskan pada mode real-time native yang terbukti jauh lebih rapi, stabil, dan tersinkronisasi langsung ke Desktop.

---

## 🔌 Pembagian Port Penting (WSL2 ↔ Windows)

| Port | Komponen | Fungsi |
|---|---|---|
| **`9120`** | **Dashboard Backend (WSL2)** | Endpoint yang dimasukkan ke **Hermes Desktop Windows** (*Settings → Gateways → Remote gateway*). Diset `9120` agar tidak bentrok dengan port default `9119` lokal Windows. |
| **`8642`** | **Hermes API Server (WSL2)** | Port REST API Server internal Hermes. |

---

## 🧠 Pilihan Model AI Tanpa OpenRouter (Direct SDK & Free Tiers)

Kamu tidak wajib memakai OpenRouter jika ingin model yang cepat, gratis, atau tanpa perantara:

1. **Antigravity Subscription DirectSDK (Google AI Pro Jio)**
   - Langsung terhubung ke model unggulan Google tanpa batasan router pihak ketiga.
   - Pilihan model: `gemini-3.8-flash` (cepat, hemat token, reasoning cerdas), `gemini-4-hydrogen` (kapasitas logika berat & coding mendalam).
   - Setup: Cukup jalankan `agy` di terminal WSL2 dan login sekali dengan browser.

2. **Groq / Cerebras (Kecepatan Ekstrem)**
   - Memberikan inferensi kilat (ratusan token/detik) dengan API key gratis.
   - Setup: `hermes model set groq/<model-name>` atau `cerebras/<model-name>`.

3. **NVIDIA NIM (Free Developer Tier)**
   - Akses gratis ke model open-weights kelas atas (DeepSeek V3.2, Kimi K2) langsung dari infrastruktur NVIDIA.
   - Setup: Daftarkan API key di `~/.hermes/.env` (`NVIDIA_API_KEY=...`).

4. **Ollama Lokal**
   - 100% offline di mesin lokal tanpa koneksi internet luar.
   - Setup: `hermes model set ollama/<model-name>`.

---

## 🎮 Manajemen Sesi & Ganti Model di Telegram

### 1. Manajemen Sesi
- **`/new`** (atau **`/reset`**): Memulai sesi obrolan baru yang bersih (*fresh context window*). File memori dan skills tetap tersimpan utuh.
- **`/status`**: Cek model aktif, penggunaan token, dan status agent.

### 2. Mengganti Model AI
- **`/model`**: Membuka menu pemilihan model interaktif dengan tombol Telegram.
- **`/model <nama-model>`**: Mengganti model aktif untuk sesi saat ini.
- **`/model <nama-model> --global`**: Mengganti model sekaligus menyimpannya sebagai default di `config.yaml`.

> **Tips Saat Agent Sedang Berjalan:** Jika agent sedang aktif mengeksekusi tools / coding, kirim **`/stop`** terlebih dahulu sebelum mengganti model untuk mencegah konflik proses.

---

## 🚀 Panduan Setup Cepat

### Langkah 1: Setup Telegram Gateway di WSL2
```bash
hermes gateway setup telegram
```
Masukkan token dari [@BotFather](https://t.me/BotFather).

### Langkah 2: Hubungkan Hermes Desktop di Windows
1. Jalankan dashboard di WSL2: `./scripts/start_wsl_dashboard.sh`.
2. Buka aplikasi **Hermes Desktop** di Windows.
3. Di **Settings** ⚙️ → **Gateways** → **Remote gateway**, isi URL `http://localhost:9120` dan masukkan Session token.

### Langkah 3: Aktifkan Service Otomatis (Background)
```bash
chmod +x scripts/install_systemd_services.sh
./scripts/install_systemd_services.sh
```

---

## 🔮 Ide & Roadmap Pengembangan Baru untuk Repositori Ini

Karena mode chat sudah rapi dan native, repositori ini bisa dikembangkan lebih jauh ke arah automasi tingkat tinggi:

1. **Custom Skills & Workflow Presets:**
   - Menambahkan skill khusus seperti *auto-deploy git*, *live WSL health check*, dan *smart bug finder* yang dipicu langsung lewat bahasa natural di Telegram.
2. **Notifikasi Otomatis (Proactive Webhooks/Alerts):**
   - Mengirim notifikasi otomatis ke chat Telegram ketika background tasks (seperti build panjang, download model, atau test suite) selesai.
3. **Delegasi Otomatis (Subagents):**
   - Memanfaatkan kemampuan `delegate_task` Hermes: memecah tugas coding berat ke subagent dengan model penalaran tinggi tanpa memutus percakapan utama di Telegram.

---

## 📄 Lisensi
MIT License. Dibuat untuk ekosistem open-source Nous Research Hermes Agent.