#!/usr/bin/env bash
# install_skills.sh - Link custom skills from HermesBot repo to ~/.hermes/skills/

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HERMES_SKILLS_DIR="$HOME/.hermes/skills"

mkdir -p "$HERMES_SKILLS_DIR"

echo "📦 Installing custom skills from $REPO_DIR/skills to $HERMES_SKILLS_DIR..."

for skill_path in "$REPO_DIR"/skills/*; do
  if [ -d "$skill_path" ]; then
    skill_name="$(basename "$skill_path")"
    target="$HERMES_SKILLS_DIR/$skill_name"
    rm -rf "$target"
    ln -s "$skill_path" "$target"
    echo "  ✓ Linked skill: $skill_name -> $target"
  fi
done

echo "✅ All custom skills installed and linked successfully!"
