#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${HOME}/hermes-workspace/screenshots"
mkdir -p "${OUT_DIR}"

OUT_PATH="${1:-${OUT_DIR}/desktop_$(date +%Y%m%d_%H%M%S).png}"

"${PROJECT_DIR}/.venv/bin/python" - "${PROJECT_DIR}" "${OUT_PATH}" <<'PYEOF'
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / "custom_bridge"))
from wsl_utils import capture_windows_screenshot

out_path = Path(sys.argv[2]).expanduser().resolve()
out_path.parent.mkdir(parents=True, exist_ok=True)
ok, msg = asyncio.run(capture_windows_screenshot(out_path))
if not ok:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)
print(str(out_path))
PYEOF
