#!/usr/bin/env bash
# install_plugins.sh - Link custom model-provider plugins from HermesBot repo to ~/.hermes/plugins/model-providers/

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HERMES_PLUGINS_DIR="$HOME/.hermes/plugins/model-providers"

mkdir -p "$HERMES_PLUGINS_DIR"

echo "🔌 Installing model-provider plugins from $REPO_DIR/plugins/model-providers to $HERMES_PLUGINS_DIR..."

if [ -d "$REPO_DIR/plugins/model-providers" ]; then
  for plugin_path in "$REPO_DIR"/plugins/model-providers/*; do
    if [ -d "$plugin_path" ]; then
      plugin_name="$(basename "$plugin_path")"
      target="$HERMES_PLUGINS_DIR/$plugin_name"
      rm -rf "$target"
      ln -s "$plugin_path" "$target"
      echo "  ✓ Linked plugin: $plugin_name -> $target"
    fi
done
fi

echo "✅ All model-provider plugins installed and linked successfully!"
