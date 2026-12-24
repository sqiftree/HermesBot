# HermesBot

**Telegram & Desktop bridge untuk Hermes Agent di WSL2.**

Menghubungkan satu instance Hermes Agent di WSL2 Ubuntu ke Telegram dan Hermes Desktop Windows secara real-time: satu sesi, satu memori, satu set skill, diakses dari HP maupun desktop.

![Shell](https://img.shields.io/badge/shell-bash-4EAA25?logo=gnubash&logoColor=white)
![Platform](https://img.shields.io/badge/platform-WSL2%20Ubuntu-E95420?logo=ubuntu&logoColor=white)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue)

**Isi cepat:** [Arsitektur](#arsitektur-sistem) · [Struktur repo](#struktur-direktori) · [Port](#pembagian-port) · [Setup](#panduan-setup) · [Skills](#4-custom-skills) · [Troubleshooting](#troubleshooting)

---

## Arsitektur Sistem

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

## Struktur Direktori

```text
HermesBot/
├── README.md                     # Dokumentasi setup dan operasional
├── SOUL.md                       # Persona agent
├── templates/
│   └── hermes-config.yaml        # Snapshot config (secret diredaksi)
├── skills/                       # Custom skills (ditautkan ke ~/.hermes/skills)
│   ├── hermes-gateway-ops/
│   ├── hermes-profile-repo-sync/
│   ├── hermes-wsl2-runtime-ops/
│   └── wsl-desktop-media/
├── plugins/model-providers/groq/ # Provider plugin Groq
├── scripts/
│   ├── hermes-gateway.service       # Service systemd untuk Telegram Gateway
│   ├── hermes-dashboard.service     # Service systemd untuk Dashboard Backend (:9120)
│   ├── hermes-tele-bot.service      # Service systemd bot Python lama (jalur legacy)
│   ├── install_systemd_services.sh  # Script instalasi & aktivasi autostart service
│   ├── install_skills.sh            # Tautkan custom skills ke ~/.hermes/skills/
│   ├── install_plugins.sh           # Tautkan plugin provider ke ~/.hermes/plugins/
│   ├── notify_telegram.sh           # Kirim notifikasi proaktif ke Telegram
│   ├── start_wsl_dashboard.sh       # Runner manual dashboard backend
│   ├── launch_hermes_desktop_wsl.ps1# Launcher helper untuk Windows PowerShell
│   ├── windows_workspace_bridge.ps1 # Buka VS Code Windows ke workspace WSL2
│   ├── wsl_workspace_manager.sh     # Inspeksi repo git dan kesehatan RAM/disk WSL2
│   ├── setup_wsl_hermes.sh          # Setup otomatis environment WSL2
│   └── capture_screen.sh           # Helper screenshot desktop Windows dari WSL
├── custom_bridge/                # Bridge Python mandiri (bot.py, run.sh, sessions, formatting)
├── tests/                        # Unit test modul bridge (pytest)
├── models.json                   # Katalog model untuk bridge Python
└── legacy/                       # Catatan arsip riset saat migrasi ke gateway native
```

> **Catatan:** Kode custom Python bridge ada di `custom_bridge/` (dijalankan lewat `custom_bridge/run.sh`) dengan unit test di `tests/` dan katalog model di `models.json`. Folder `legacy/` hanya menyimpan catatan riset saat migrasi. Jalur utama sekarang memakai mode native Hermes yang tersinkron langsung ke Hermes Desktop.

---

## Pembagian Port

| Port | Komponen | Fungsi |
|---|---|---|
| **`9120`** | **Dashboard Backend (WSL2)** | Endpoint yang dimasukkan ke **Hermes Desktop Windows** (*Settings → Gateways → Remote gateway*). Diset `9120` agar tidak bentrok dengan port default `9119` lokal Windows. |
| **`8642`** | **Hermes API Server (WSL2)** | Port REST API Server internal Hermes. |

---

## Sub-Agent dan Multi-Model

### 1. Bagaimana Sub-Agent Bekerja?
Hermes memiliki native tool `delegate_task` yang mampu melahirkan subagent mandiri:
- **Pembagian Peran:** Agent utama menangani sesi obrolan dan pemanggilan tool, sedangkan tugas turunan (riset paralel, review, atau audit) didelegasikan ke subagent lewat tool `delegate_task`.
- **Provider:** Seluruh stack berjalan di satu provider `custom` (router OpenAI-compatible), jadi tidak ada biaya langganan tambahan dan tidak ada perantara berbayar.
- **Konfigurasi Aktif (`~/.hermes/config.yaml`):**
  ```yaml
  model:
    provider: custom
    default: deepseek-v4.1-flash-1017
  delegation:
    provider: custom
    model: deepseek-v4.1-flash-1017
  ```

### 2. Multi-Model Fallback Chain
Jika model utama gagal (rate limit, error 5xx, atau koneksi putus), Hermes otomatis pindah ke entri berikutnya tanpa memutus sesi obrolan.

```bash
hermes fallback list          # lihat urutan rantai
hermes fallback check --live  # verifikasi auth dan latensi tiap entri
```

**Urutan rantai fallback aktif:**

| # | Model | Provider | Peran |
|---|---|---|---|
| 1 | `deepseek-v4-flash` | custom | cadangan utama, kualitas setara |
| 2 | `deepseek-v4.1-flash:fast` | custom | jalur cepat (~0.3s) |

Tugas latar belakang (kompresi konteks, judul sesi, curator, triage) memakai `auxiliary.<task>.model` yang diarahkan ke varian `:fast` agar hemat kuota.

### 3. Utilitas di Folder `scripts/`
- **`notify_telegram.sh`**: Mengirim notifikasi proaktif/alert beserta lampiran file/log langsung ke Telegram ketika build, test, atau cron task selesai.
- **`wsl_workspace_manager.sh`**: Inspeksi cepat daftar repo git di WSL, status git, dan kesehatan RAM/disk WSL2.
- **`windows_workspace_bridge.ps1`**: Launcher otomatis untuk membuka VS Code di Windows langsung ke workspace proyek WSL2.
- **`install_skills.sh`**: Menginstal dan menautkan (symlink) custom skills dari repositori langsung ke `~/.hermes/skills/`.
- **`install_plugins.sh`**: Menginstal dan menautkan (symlink) custom model-provider plugins dari repositori ke `~/.hermes/plugins/model-providers/`.

### 4. Custom Skills
Repositori ini dilengkapi custom skills open-source yang terintegrasi secara *real-time* dengan Hermes Agent:
- **`hermes-gateway-ops`**: Prosedural manajemen native Telegram gateway, resolusi port (9120 dashboard vs 8642 API), audit service systemd, dan pengecekan fallback multi-model.
- **`hermes-wsl2-runtime-ops`**: Diagnosis gateway mati setelah jendela Windows ditutup, termasuk keepalive `wsl.exe` di Startup, pemeriksaan `Linger`, dan batas `vmIdleTimeout` di `.wslconfig`.
- **`wsl-desktop-media`**: Otomasi pengambilan screenshot layar Windows dari WSL2 serta pengolahan gambar otomatis untuk pengiriman media ke Telegram.
- **`hermes-profile-repo-sync`**: Audit dan sinkronisasi profil `~/.hermes` dengan repo ini. Meliputi klasifikasi skill bundled vs custom, scan secret di working tree dan seluruh history git, serta keputusan apa yang aman di-commit ke repo publik.

> **Backup konfigurasi:** `templates/hermes-config.yaml` adalah snapshot `~/.hermes/config.yaml` dengan field `dashboard.basic_auth.secret` dan `password_hash` sengaja **diredaksi** (repo ini publik). API key tidak pernah ikut karena config hanya menyimpan nama env (`*_api_key_env`). `SOUL.md` disimpan di root repo.

### 5. Custom Model Provider Plugins
- **`groq`**: Plugin provider native untuk Groq Cloud inference engine (LPU ultra-low latency). Mengaktifkan dukungan langsung `hermes auth add groq` dan model Qwen/GPT/Llama dengan respons di bawah 800ms.

Semua skills dan plugins di repositori ini langsung aktif di instalasi Hermes lokal via symbolic link (`symlink`).

---

## Manajemen Sesi dan Ganti Model

### 1. Manajemen Sesi
- **`/new`** (atau **`/reset`**): Memulai sesi obrolan baru yang bersih (*fresh context window*). File memori dan skills tetap tersimpan utuh.
- **`/status`**: Cek model aktif, penggunaan token, dan status agent.

### 2. Mengganti Model AI
- **`/model`**: Membuka menu pemilihan model interaktif dengan tombol Telegram.
- **`/model <nama-model>`**: Mengganti model aktif untuk sesi saat ini.
- **`/model <nama-model> --global`**: Mengganti model sekaligus menyimpannya sebagai default di `config.yaml`.

> **Tips Saat Agent Sedang Berjalan:** Jika agent sedang aktif mengeksekusi tools / coding, kirim **`/stop`** terlebih dahulu sebelum mengganti model untuk mencegah konflik proses.

---

## Panduan Setup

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

## Roadmap

Karena mode chat sudah rapi dan native, repositori ini bisa dikembangkan lebih jauh ke arah automasi tingkat tinggi:

1. **Custom Skills & Workflow Presets:**
   - Menambahkan skill khusus seperti *auto-deploy git*, *live WSL health check*, dan *smart bug finder* yang dipicu langsung lewat bahasa natural di Telegram.
2. **Notifikasi Otomatis (Proactive Webhooks/Alerts):**
   - Mengirim notifikasi otomatis ke chat Telegram ketika background tasks (seperti build panjang, download model, atau test suite) selesai.
3. **Delegasi Otomatis (Subagents):**
   - Memanfaatkan kemampuan `delegate_task` Hermes: memecah tugas coding berat ke subagent dengan model penalaran tinggi tanpa memutus percakapan utama di Telegram.

---

## Troubleshooting

**Gateway mati setelah terminal ditutup.**
Aktifkan linger supaya service bertahan tanpa sesi login:

```bash
sudo loginctl enable-linger $USER
loginctl show-user $USER -p Linger   # harus Linger=yes
```

Kalau WSL masih ikut shutdown, tambahkan `[wsl2]` dan `vmIdleTimeout` di `C:\Users\<user>\.wslconfig`, lalu jalankan `wsl --shutdown`.

**Voice note salah bahasa.**
Set `stt.language` sesuai bahasa yang dipakai. Untuk istilah teknis, isi `stt.prompt` dengan daftar kata kunci agar transkrip lebih akurat.

**Restart gateway.**
Kirim `/restart` dari sesi chat. Menjalankan lifecycle command gateway dari dalam proses gateway itu sendiri akan diblokir oleh guard.

---

## Lisensi
MIT License. Dibuat untuk ekosistem open-source Nous Research Hermes Agent.