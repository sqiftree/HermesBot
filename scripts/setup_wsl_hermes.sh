#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_DIR="${HOME}/hermes-workspace"
HERMES_DIR="${HOME}/.hermes"
export PATH="${HOME}/.local/bin:${PATH}"

echo "=== [1/6] Menyiapkan ruang kerja isolasi WSL: ${WORKSPACE_DIR} ==="
mkdir -p "${WORKSPACE_DIR}"
if [ ! -f "${WORKSPACE_DIR}/README.md" ]; then
    cat > "${WORKSPACE_DIR}/README.md" <<'EOF'
# Hermes WSL2 Isolated Workspace

Ruang kerja default untuk **Hermes Agent**, **Hermes Desktop (via WSL Gateway)**, dan **Hermes-Tele Bot**.
Semua perintah `/sh`, proyek baru, dan eksekusi file default berjalan di folder Ubuntu WSL2 ini.
EOF
fi

echo "=== [2/6] Memastikan uv terpasang ==="
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="${HOME}/.local/bin:${PATH}"
fi

echo "=== [3/6] Memasang Hermes Agent, agy CLI & Plugin Antigravity di WSL Ubuntu ==="
if ! command -v hermes >/dev/null 2>&1 && [ ! -x "${HOME}/.local/bin/hermes" ]; then
    curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash -s -- --skip-setup
    export PATH="${HOME}/.local/bin:${PATH}"
else
    echo "Hermes Agent sudah terpasang."
fi

if ! command -v agy >/dev/null 2>&1 && [ ! -x "${HOME}/.local/bin/agy" ]; then
    curl -fsSL https://antigravity.google/cli/install.sh | bash
    export PATH="${HOME}/.local/bin:${PATH}"
else
    echo "Antigravity CLI (agy) sudah terpasang."
fi

if [ ! -d "${HERMES_DIR}/plugins/antigravity-subscription-directsdk" ]; then
    printf "y\n" | "${HOME}/.local/bin/hermes" plugins install antigravity-subscription-directsdk || true
fi
"${HOME}/.local/bin/hermes" plugins enable antigravity-subscription-directsdk >/dev/null 2>&1 || true

echo "=== [4/6] Menyiapkan ~/.hermes/config.yaml & ~/.hermes/.env ==="
mkdir -p "${HERMES_DIR}"
chmod 700 "${HERMES_DIR}"

HERMES_ENV="${HERMES_DIR}/.env"
touch "${HERMES_ENV}"
chmod 600 "${HERMES_ENV}"

set_env_if_missing() {
    local file="$1"
    local key="$2"
    local val="$3"
    if ! grep -qE "^${key}=" "$file"; then
        echo "${key}=${val}" >> "$file"
    fi
}

API_KEY_GENERATED="$(python3 -c 'import secrets; print("hermes-wsl-" + secrets.token_hex(16))')"
set_env_if_missing "${HERMES_ENV}" "API_SERVER_ENABLED" "true"
set_env_if_missing "${HERMES_ENV}" "API_SERVER_HOST" "0.0.0.0"
set_env_if_missing "${HERMES_ENV}" "API_SERVER_PORT" "8642"
set_env_if_missing "${HERMES_ENV}" "API_SERVER_KEY" "${API_KEY_GENERATED}"
set_env_if_missing "${HERMES_ENV}" "OPENROUTER_API_KEY" ""
set_env_if_missing "${HERMES_ENV}" "NVIDIA_API_KEY" ""

# Merge ~/.hermes/config.yaml safely without wiping user keys
python3 - <<'PYEOF'
import os
from pathlib import Path

hermes_dir = Path.home() / ".hermes"
cfg_path = hermes_dir / "config.yaml"
workspace = str(Path.home() / "hermes-workspace")

try:
    import yaml
except ImportError:
    yaml = None

if yaml is not None:
    data = {}
    if cfg_path.exists():
        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    model = data.setdefault("model", {})
    if isinstance(model, dict):
        if model.get("provider") in (None, "", "auto", "antigravity"):
            # Disamakan dengan profil live: custom router (ariaseta) + deepseek-v4-flash
            model["provider"] = "custom"
            model["base_url"] = "https://router.ariaseta.com/v1"
            model["api_mode"] = "chat_completions"
            model["default"] = "deepseek-v4-flash"
        if model.get("provider") != "openrouter" and model.get("provider") != "custom":
            model.pop("base_url", None)
    term = data.setdefault("terminal", {})
    if isinstance(term, dict):
        term.setdefault("backend", "local")
        term["cwd"] = workspace
    providers = data.setdefault("providers", {})
    if isinstance(providers, dict):
        ariaseta = providers.setdefault("ariaseta", {})
        if isinstance(ariaseta, dict):
            ariaseta.setdefault("base_url", "https://router.ariaseta.com/v1")
            ariaseta.setdefault("api_mode", "chat_completions")
            ariaseta.setdefault("api_key_env", "ARIASETA_API_KEY")
        nvidia = providers.setdefault("nvidia", {})
        if isinstance(nvidia, dict):
            nvidia.setdefault("base_url", "https://integrate.api.nvidia.com/v1")
            nvidia.setdefault("api_mode", "chat_completions")
            nvidia.setdefault("api_key_env", "NVIDIA_API_KEY")
    gateway = data.setdefault("gateway", {})
    if isinstance(gateway, dict):
        gateway.setdefault("enabled", True)
    api_server = data.setdefault("api_server", {})
    if isinstance(api_server, dict):
        api_server["enabled"] = True
        api_server["host"] = "0.0.0.0"
        api_server["port"] = 8642
    cfg_path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
elif not cfg_path.exists():
    template = Path(os.environ.get("PROJECT_DIR", ".")) / "templates" / "hermes-config.yaml.example"
    if template.exists():
        cfg_path.write_text(template.read_text(encoding="utf-8").replace("~/hermes-workspace", workspace), encoding="utf-8")
PYEOF

echo "=== [5/6] Menyiapkan .env Hermes-Tele ==="
TELE_ENV="${PROJECT_DIR}/.env"
if [ ! -f "${TELE_ENV}" ]; then
    cp "${PROJECT_DIR}/.env.example" "${TELE_ENV}"
fi

EXISTING_SERVER_KEY="$(grep -E '^API_SERVER_KEY=' "${HERMES_ENV}" | head -n1 | cut -d'=' -f2- | tr -d '"' | tr -d "'")"
if [ -n "${EXISTING_SERVER_KEY}" ]; then
    python3 - "${TELE_ENV}" "${EXISTING_SERVER_KEY}" <<'PYEOF'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
key_val = sys.argv[2]
lines = env_path.read_text(encoding="utf-8").splitlines()
out = []
replaced = False
for line in lines:
    if line.startswith("HERMES_API_KEY="):
        cur = line.split("=", 1)[1].strip().strip('"').strip("'")
        if not cur:
            out.append(f'HERMES_API_KEY="{key_val}"')
        else:
            out.append(line)
        replaced = True
    else:
        out.append(line)
if not replaced:
    out.append(f'HERMES_API_KEY="{key_val}"')
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF
fi

echo "=== [6/6] Selesai! Langkah lanjutan ==="
cat <<EOF
1. Hubungkan Google AI Pro (Jio) via Antigravity CLI di WSL:
   agy
   (Login lewat URL browser dengan akun Google AI Pro Jio kamu, lalu cek dengan 'hermes model' -> pilih Antigravity Subscription DirectSDK)
2. Opsional - isi key gratis DeepSeek & Kimi di ${HERMES_ENV}:
   - OPENROUTER_API_KEY=...  (openrouter.ai)
   - NVIDIA_API_KEY=...      (build.nvidia.com)
3. Isi TELEGRAM_BOT_TOKEN dan ALLOWED_TELEGRAM_USERS di ${TELE_ENV}
4. Jalankan Hermes Gateway di WSL:
   hermes gateway run
5. Jalankan Telegram Bot:
   cd ${PROJECT_DIR} && ./run.sh
6. Hubungkan Hermes Desktop Windows ke WSL:
   Jalankan: ./scripts/start_wsl_dashboard.sh
   Lalu di Hermes Desktop -> Settings -> Gateways -> Remote URL: http://localhost:9120
   (Isi Session token dengan HERMES_API_KEY dari .env, atau jalankan scripts/launch_hermes_desktop_wsl.ps1)
EOF
