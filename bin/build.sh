#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ui_dir="$repo_root/ui"

if ! command -v npm >/dev/null 2>&1; then
  echo "npm is required to build the Groovebox UI." >&2
  exit 1
fi
if [[ ! -f "$ui_dir/package-lock.json" ]]; then
  echo "Missing $ui_dir/package-lock.json" >&2
  exit 1
fi
if [[ ! -d "$ui_dir/node_modules" ]]; then
  npm --prefix "$ui_dir" ci
fi

# Remove generated output and Vite's local cache so every build reflects the
# current source tree and cannot retain stale assets from an earlier build.
rm -rf "$ui_dir/dist" "$ui_dir/node_modules/.vite"

npm --prefix "$ui_dir" run build
