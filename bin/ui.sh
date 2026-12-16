#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ui_dir="$repo_root/ui"
dist_dir="$repo_root/ui/dist"
python_bin="${PYTHON_BIN:-python3}"
ui_host="${GROOVEBOX_UI_HOST:-127.0.0.1}"
ui_port="${GROOVEBOX_UI_PORT:-5173}"
ui_width="${GROOVEBOX_UI_WIDTH:-1560}"
ui_height="${GROOVEBOX_UI_HEIGHT:-720}"
ui_x="${GROOVEBOX_UI_X:-0}"
ui_y="${GROOVEBOX_UI_Y:-0}"
ui_url="${GROOVEBOX_UI_URL:-http://$ui_host:$ui_port}"
data_root="$("$python_bin" "$repo_root/data_paths.py" --prepare)"
profile_dir="${GROOVEBOX_CHROMIUM_PROFILE:-$data_root/chromium-profile}"
server_log="${GROOVEBOX_UI_SERVER_LOG:-$data_root/logs/ui-server.log}"
pid_file="${GROOVEBOX_UI_PID_FILE:-$data_root/run/ui.json}"

find_chromium() {
  local candidate
  if [[ -n "${CHROMIUM_BIN:-}" ]] && command -v "$CHROMIUM_BIN" >/dev/null 2>&1; then
    command -v "$CHROMIUM_BIN"
    return
  fi
  for candidate in chromium chromium-browser google-chrome google-chrome-stable; do
    if command -v "$candidate" >/dev/null 2>&1; then command -v "$candidate"; return; fi
  done
  return 1
}

wait_for_server() {
  local deadline=$((SECONDS + 10))
  while (( SECONDS < deadline )); do
    if (echo >"/dev/tcp/$ui_host/$ui_port") >/dev/null 2>&1; then return 0; fi
    sleep 0.1
  done
  return 1
}

chromium_bin="$(find_chromium || true)"
if [[ -z "$chromium_bin" ]]; then
  echo "No Chromium browser found. Set CHROMIUM_BIN to override." >&2
  exit 1
fi
if [[ ! -f "$dist_dir/index.html" ]] || find "$ui_dir/src" "$ui_dir/vite.config.ts" "$ui_dir/package.json" -type f -newer "$dist_dir/index.html" -print -quit | grep -q .; then
  "$repo_root/bin/build.sh"
fi

mkdir -p "$(dirname "$server_log")" "$profile_dir" "$(dirname "$pid_file")"

# A prior Ctrl-C or an interrupted launcher can leave Chromium or the static
# server alive.  Reusing either means a newly built dist directory may never be
# loaded into the visible window. Restrict cleanup to this repo's profile,
# server directory, host and port; unrelated browser windows are untouched.
"$python_bin" - "$ui_host" "$ui_port" "$dist_dir" "$profile_dir" "$ui_url" <<'PY'
from pathlib import Path
import os
import signal
import sys
import time

host, port, directory, profile, url = sys.argv[1:]
targets = []
for entry in Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    try:
        command = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except OSError:
        continue
    server = ("-m" in command and "http.server" in command and port in command
              and "--bind" in command and host in command and "--directory" in command
              and directory in command)
    browser = (f"--user-data-dir={profile}" in command
               and any(argument.startswith(f"--app={url}") for argument in command))
    if server or browser:
        targets.append(int(entry.name))
for pid in targets:
    try: os.kill(pid, signal.SIGTERM)
    except ProcessLookupError: pass
deadline = time.monotonic() + 2.0
while targets and time.monotonic() < deadline:
    targets = [pid for pid in targets if Path(f"/proc/{pid}").exists()]
    if targets: time.sleep(.05)
for pid in targets:
    try: os.kill(pid, signal.SIGKILL)
    except ProcessLookupError: pass
PY

"$python_bin" "$repo_root/data_paths.py" --browser-profile "$profile_dir" >/dev/null

"$python_bin" -m http.server "$ui_port" --bind "$ui_host" --directory "$dist_dir" >"$server_log" 2>&1 &
server_pid="$!"

cleanup() {
  if [[ -n "${browser_pid:-}" ]] && kill -0 "$browser_pid" 2>/dev/null; then kill "$browser_pid" 2>/dev/null || true; fi
  if kill -0 "$server_pid" 2>/dev/null; then kill "$server_pid" 2>/dev/null || true; fi
  rm -f "$pid_file"
}
trap cleanup EXIT INT TERM

if ! wait_for_server; then
  echo "Groovebox UI server failed to start; see $server_log" >&2
  exit 1
fi

if ! kill -0 "$server_pid" 2>/dev/null; then
  echo "Groovebox UI server could not claim $ui_host:$ui_port; see $server_log" >&2
  exit 1
fi

flags=(
  --no-first-run
  --disable-translate
  --disable-features=Translate,MediaRouter,OptimizationHints
  --force-device-scale-factor=1
  --high-dpi-support=1
  --overscroll-history-navigation=0
  --password-store=basic
  --user-data-dir="$profile_dir"
  --window-size="$ui_width,$ui_height"
  --window-position="$ui_x,$ui_y"
)
if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
  flags+=(--ozone-platform=wayland --enable-features=UseOzonePlatform)
fi
cache_separator='?'
[[ "$ui_url" == *'?'* ]] && cache_separator='&'
launch_url="${ui_url}${cache_separator}build=$(stat -c %Y "$dist_dir/index.html")"
if [[ "${GROOVEBOX_UI_KIOSK:-0}" == "1" ]]; then
  flags+=(--kiosk "$launch_url")
else
  flags+=(--app="$launch_url")
fi

"$chromium_bin" "${flags[@]}" "$@" &
browser_pid="$!"
"$python_bin" - "$pid_file" "$server_pid" "$browser_pid" <<'PY'
import json
import pathlib
import sys
target = pathlib.Path(sys.argv[1])
target.write_text(json.dumps({"processes": [
    {"name": "ui-server", "pid": int(sys.argv[2])},
    {"name": "chromium", "pid": int(sys.argv[3])},
]}, indent=2) + "\n", encoding="utf-8")
PY
wait "$browser_pid"
