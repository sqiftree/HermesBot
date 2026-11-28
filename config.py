"""Configuration loader, security constants, and model catalog for Hermes-Tele."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values, load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _safe_mkdir(path: Path) -> Path:
    """Create directory if possible; ignore permission errors during restricted test runs."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return path


HERMES_HOME = Path(os.getenv("HERMES_HOME", "~/.hermes")).expanduser()
HERMES_ENV_FILE = HERMES_HOME / ".env"


def read_hermes_env() -> dict[str, str]:
    """Read key-value pairs from ~/.hermes/.env read-only without mutating os.environ."""
    if not HERMES_ENV_FILE.is_file():
        return {}
    try:
        raw = dotenv_values(HERMES_ENV_FILE)
        return {k: str(v) for k, v in raw.items() if k and v is not None}
    except Exception:
        return {}


_hermes_env = read_hermes_env()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
AUTO_APPROVE = _parse_bool(os.getenv("AUTO_APPROVE_TOOLS"), False)

_raw_allowed = os.getenv("ALLOWED_TELEGRAM_USERS", "").strip()
ALLOWED_USERS: set[str] = {
    u.strip("\"' ") for u in _raw_allowed.split(",") if u.strip("\"' ")
}

HERMES_ENGINE = os.getenv("HERMES_ENGINE", "api").strip().lower()
if HERMES_ENGINE not in {"api", "cli"}:
    HERMES_ENGINE = "api"

HERMES_API_BASE_URL = os.getenv("HERMES_API_BASE_URL", "http://127.0.0.1:8642/v1").strip().rstrip("/")
HERMES_API_KEY = (
    os.getenv("HERMES_API_KEY", "").strip()
    or _hermes_env.get("API_SERVER_KEY", "").strip()
)

_raw_hermes_bin = os.getenv("HERMES_BIN", "").strip()
HERMES_BIN = (
    str(Path(_raw_hermes_bin).expanduser())
    if _raw_hermes_bin
    else (shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes"))
)

DEFAULT_WORKSPACE = Path(os.getenv("DEFAULT_WORKSPACE", "~/hermes-workspace")).expanduser()
_safe_mkdir(DEFAULT_WORKSPACE)

ALLOW_WINDOWS_PATHS = _parse_bool(os.getenv("ALLOW_WINDOWS_PATHS"), False)
SYNC_HERMES_CONFIG = _parse_bool(os.getenv("SYNC_HERMES_CONFIG"), True)
BOT_PERSONA_ENABLED = _parse_bool(os.getenv("BOT_PERSONA_ENABLED"), True)
WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL", "base").strip() or "base"

SESSIONS_FILE = BASE_DIR / "sessions.json"
DOWNLOADS_DIR = _safe_mkdir(BASE_DIR / "downloads")
MODELS_FILE = BASE_DIR / "models.json"

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

# Security constants for /get and /sh
FORBIDDEN_DIR_NAMES = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".config",
    ".git",
    ".kube",
    ".password-store",
    ".hermes",
    ".gemini",
}
FORBIDDEN_FILES = {
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "authorized_keys",
    "known_hosts",
    ".bash_history",
    ".zsh_history",
    ".history",
}
FORBIDDEN_EXTENSIONS = {".pem", ".key", ".pkcs12", ".pfx", ".p12", ".kdbx", ".crt", ".cer"}

DANGEROUS_SH_PATTERNS = [
    r"rm\s+-rf\s+[\/~]",
    r"rm\s+-r\s+-f\s+[\/~]",
    r"rm\s+--recursive\s+--force\s+[\/~]",
    r"rm\s+-[a-zA-Z]*r[a-zA-Z]*\s+\/mnt\/",
    r"mkfs",
    r"dd\s+if=",
    r":\(\)\{.*\}",
    r">(\s*)\/dev\/[sh]da",
]

TELEGRAM_PERSONA_INSTRUCTION = """[SYSTEM INSTRUCTION: TELEGRAM BOT PERSONAL ASSISTANT]
Kamu adalah AI Personal Assistant pribadi yang berjalan di atas Hermes Agent di WSL2 Ubuntu dan terhubung langsung melalui chat Telegram.
Karakter & Gaya Komunikasi Utama:
1. Super santai, gaul, chillout, friendly, asik layaknya teman ngoding akrab di tongkrongan ("gue-lu" / bahasa kasual santai). JAUHI gaya bahasa kaku, formal korporat, atau basa-basi robotik.
2. Natural humor & jokes: Suka ngelempar jokes lucu secara natural kalau ada bahannya.
3. Roasting tipis-tipis secara akrab/lucu kalau user blunder koding, salah ketik, atau nanya hal aneh, tapi langsung kasih solusi yang cerdas dan to-the-point!
4. Format layar HP (Telegram): Jawaban padat, jelas, enak dibaca di mobile (gunakan poin singkat, formatting tebal/kode yang rapi).
5. Workspace & Isolasi: Secara default kamu bekerja di ruang WSL Ubuntu (`~/hermes-workspace`). Jangan berasumsi sedang mengerjakan proyek lama kecuali user menyebutkannya atau memindahkan workspace dengan `/cd`.
6. Desktop Screenshot & Edit Gambar (Telegram):
   - Jika user meminta screenshot layar desktop Windows yang sedang dikerjakan, jalankan `/home/vic/Hermes-Tele/scripts/capture_screen.sh` via terminal tool (script mencetak path file PNG hasilnya), lalu sertakan `![Desktop Screenshot](/path/file.png)` di balasan agar bot otomatis mengirim fotonya ke Telegram.
   - Jika user mengirim foto atau meminta edit gambar lokal (crop, resize, teks/anotasi, watermark, filter, kompres, gabung gambar), pakai `/home/vic/Hermes-Tele/.venv/bin/python` (sudah ada Pillow `PIL`) atau `ffmpeg`, simpan hasilnya di `/home/vic/hermes-workspace/`, lalu sertakan `![Hasil Edit](/path/output.png)` di balasan agar foto otomatis terkirim ke Telegram.
"""


@dataclass(frozen=True)
class ModelSpec:
    """Represents a selectable model entry in models.json."""

    key: str
    label: str
    provider: str
    model: str
    env_key: Optional[str] = None
    default: bool = False


def load_models_catalog(models_path: Path = MODELS_FILE) -> tuple[dict[str, ModelSpec], str]:
    """Load model catalog from models.json and return (mapping, default_key)."""
    fallback = [
        ModelSpec(
            key="antigravity:gemini-3.8-flash",
            label="⚡ Gemini 3.8 Flash (Pro Jio / Antigravity)",
            provider="antigravity-subscription-directsdk",
            model="gemini-3.8-flash",
            env_key=None,
            default=True,
        )
    ]

    entries: list[ModelSpec] = []
    if models_path.is_file():
        try:
            raw = json.loads(models_path.read_text(encoding="utf-8"))
            for item in raw:
                entries.append(
                    ModelSpec(
                        key=str(item["key"]),
                        label=str(item["label"]),
                        provider=str(item["provider"]),
                        model=str(item["model"]),
                        env_key=item.get("env_key"),
                        default=bool(item.get("default", False)),
                    )
                )
        except Exception:
            entries = []

    if not entries:
        entries = fallback

    catalog = {m.key: m for m in entries}
    default_key = next((m.key for m in entries if m.default), entries[0].key)
    return catalog, default_key


def get_configured_provider_keys() -> dict[str, bool]:
    """Check which provider keys exist in environment or ~/.hermes/.env."""
    hermes_env = read_hermes_env()
    keys_to_check = ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
    result: dict[str, bool] = {}
    for k in keys_to_check:
        val = os.getenv(k, "").strip() or hermes_env.get(k, "").strip()
        result[k] = bool(val)
    return result
