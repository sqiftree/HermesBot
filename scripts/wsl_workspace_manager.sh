#!/usr/bin/env bash
# =============================================================================
# wsl_workspace_manager.sh - Utilitas manajemen proyek remote dari Telegram
# Digunakan oleh agent untuk inspeksi cepat, git auto-commit, & switch proyek
# =============================================================================
set -euo pipefail

WORKSPACE_DIR="${HOME}/hermes-workspace"
ACTION="${1:-list}"

case "$ACTION" in
  list)
    echo "=== Daftar Proyek Aktif di WSL ==="
    find "$HOME" -maxdepth 2 -name .git -type d -exec dirname {} \; 2>/dev/null | grep -v "/.hermes" | sort
    ;;
  status)
    TARGET="${2:-$WORKSPACE_DIR}"
    echo "=== Status Git Proyek: $TARGET ==="
    if [[ -d "$TARGET/.git" ]]; then
      cd "$TARGET"
      git status -s
      echo "Branch:" $(git branch --show-current)
      echo "Latest commit:" $(git log -1 --oneline)
    else
      echo "Bukan direktori Git: $TARGET"
    fi
    ;;
  health)
    echo "=== Status Sistem WSL2 ==="
    echo "Disk Usage:" $(df -h / | awk 'NR==2 {print $3 "/" $2 " (" $5 ")"}')
    echo "RAM Usage :" $(free -h | awk 'NR==2 {print $3 "/" $2}')
    echo "Uptime    :" $(uptime -p)
    ;;
  *)
    echo "Usage: $0 {list|status [path]|health}"
    exit 1
    ;;
esac
