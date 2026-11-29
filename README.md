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

## 🧠 Mekanisme Sub-Agent & Multi-Model Tanpa OpenRouter

### 1. Bagaimana Sub-Agent Bekerja?
Hermes memiliki native tool `delegate_task` yang mampu melahirkan subagent mandiri:
- **Pembagian Peran:** Agent utama di Telegram menangani interaksi harian menggunakan model cepat (`gemini-3.8-flash`), sedangkan tugas coding rumit didelegasikan ke subagent menggunakan model reasoning mendalam (`gemini-4-hydrogen`).
- **Direct Provider:** Keduanya berjalan langsung via **Google AI Pro DirectSDK (`antigravity-subscription-directsdk`)**, tanpa OpenRouter, tanpa latensi perantara, dan tanpa biaya per token.
- **Konfigurasi Aktif (`~/.hermes/config.yaml`):**
  ```yaml
  delegation:
    provider: antigravity-subscription-directsdk
    model: gemini-4-hydrogen
    child_timeout_seconds: 300
    max_concurrent_children: 3
  ```

### 2. Multi-Model Fallback Chain (Free Tiers Active)
Jika Gemini utama mengalami rate-limiting atau kendala koneksi, Hermes secara otomatis beralih ke rantai model cadangan free-tier tanpa menghentikan sesi obrolan:
```bash
# Cek status kesiapan rantai fallback
hermes fallback list
hermes fallback check
```
**Urutan rantai fallback aktif saat ini (Verified Free Tiers):**
1. `gemini-3.8-flash` (Primary - Google DirectSDK)
2. `groq / qwen/qwen3.8-27b` (Fallback #1 - Groq Ultra-Fast LPU ~530ms)
3. `groq / openai/gpt-oss-20b` (Fallback #2 - Groq LPU ~750ms)
4. `gemini / gemini-3.8-flash` (Fallback #3 - Google AI Studio Direct Key)
5. `openrouter / nvidia/nemotron-3.5-lightning:free` (Fallback #4 - Fast Lightning Model ~1.4s)
6. `openrouter / baidu/ernie-5.5-flash-preview:free` (Fallback #5 - Ernie 5.5 Flash ~1.6s)

### 3. Utilitas Ekosistem Baru di Folder `scripts/`
- **`notify_telegram.sh`**: Mengirim notifikasi proaktif/alert beserta lampiran file/log langsung ke Telegram ketika build, test, atau cron task selesai.
- **`wsl_workspace_manager.sh`**: Inspeksi cepat daftar repo git di WSL, status git, dan kesehatan RAM/disk WSL2.
- **`windows_workspace_bridge.ps1`**: Launcher otomatis untuk membuka VS Code di Windows langsung ke workspace proyek WSL2.
- **`install_skills.sh`**: Menginstal dan menautkan (symlink) custom skills dari repositori langsung ke `~/.hermes/skills/`.
- **`install_plugins.sh`**: Menginstal dan menautkan (symlink) custom model-provider plugins dari repositori ke `~/.hermes/plugins/model-providers/`.

### 4. Ekosistem Custom Skills (`skills/`)
Repositori ini dilengkapi custom skills open-source yang terintegrasi secara *real-time* dengan Hermes Agent:
- **`hermes-gateway-ops`**: Prosedural manajemen native Telegram gateway, resolusi port (9120 dashboard vs 8642 API), audit service systemd, dan pengecekan fallback multi-model.
- **`wsl-desktop-media`**: Otomasi pengambilan screenshot layar Windows dari WSL2 serta pengolahan gambar otomatis untuk pengiriman media ke Telegram.
- **`hermes-profile-repo-sync`**: Audit dan sinkronisasi profil `~/.hermes` dengan repo ini — klasifikasi skill bundled vs custom, scan secret di working tree *dan* seluruh history git, serta keputusan apa yang aman di-commit ke repo publik.

> **Backup konfigurasi:** `templates/hermes-config.yaml` adalah snapshot `~/.hermes/config.yaml` dengan field `dashboard.basic_auth.secret` dan `password_hash` sengaja **diredaksi** (repo ini publik). API key tidak pernah ikut karena config hanya menyimpan nama env (`*_api_key_env`). `SOUL.md` disimpan di root repo.

### 5. Custom Model Provider Plugins (`plugins/model-providers/`)
- **`groq`**: Plugin provider native untuk Groq Cloud inference engine (LPU ultra-low latency). Mengaktifkan dukungan langsung `hermes auth add groq` dan model Qwen/GPT/Llama dengan respons di bawah 800ms.

Semua skills dan plugins di repositori ini langsung aktif di instalasi Hermes lokal via symbolic link (`symlink`).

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