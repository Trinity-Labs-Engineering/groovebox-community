#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
python_bin="${PYTHON_BIN:-python3}"
api_host="${GROOVEBOX_API_HOST:-127.0.0.1}"
api_port="${GROOVEBOX_API_PORT:-8765}"
data_root="$("$python_bin" "$repo_root/data_paths.py" --prepare)"
backend_log="${GROOVEBOX_BACKEND_LOG:-$data_root/logs/backend.log}"
backend_pid_file="${GROOVEBOX_BACKEND_PID_FILE:-$data_root/run/backend.json}"
audio_args=(
  --status-file "${GROOVEBOX_AUDIO_STATUS_FILE:-$data_root/state/audio-stack.json}"
  --pid-file "${GROOVEBOX_AUDIO_PID_FILE:-$data_root/run/audio-stack.json}"
  --log-dir "${GROOVEBOX_AUDIO_LOG_DIR:-$data_root/logs/audio}"
  --route-timeout "${GROOVEBOX_ROUTE_TIMEOUT:-30}"
)

export GROOVEBOX_DATA_DIR="$data_root"
export GROOVEBOX_RUNTIME_DIR="${GROOVEBOX_RUNTIME_DIR:-$data_root/run}"
export GROOVEBOX_JACK_DEVICE_CONFIG="${GROOVEBOX_JACK_DEVICE_CONFIG:-$data_root/state/jack-devices.json}"
# The backend uses this exact parent PID for the in-app return-to-Launchpad
# request. It never searches for or signals unrelated shell processes.
export GROOVEBOX_LAUNCHER_PID="$$"

# Retire only processes recorded by an earlier Groovebox launch. This prevents
# duplicate JACK/OSC clients after a browser crash or interrupted handoff.
"$repo_root/bin/kill.sh" >/dev/null 2>&1 || true

cleanup() {
  "$repo_root/bin/kill.sh" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# A second launch used to trust any listener already on the API port. That could
# leave Chromium attached to an old backend while the replacement had crashed.
# Retire only backend.server processes for this exact repo/port before launching.
while IFS= read -r prior_backend_pid; do
  if [[ "$prior_backend_pid" =~ ^[0-9]+$ ]] && (( prior_backend_pid > 1 )); then
    kill -TERM "$prior_backend_pid" 2>/dev/null || true
  fi
done < <("$python_bin" - "$data_root" "$api_port" <<'PY'
from pathlib import Path
import sys

data_root = str(Path(sys.argv[1]).resolve())
api_port = str(int(sys.argv[2]))
for entry in Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    try:
        command = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
    except OSError:
        continue
    if "backend.server" not in command or "--port" not in command or "--data-root" not in command:
        continue
    try:
        port = command[command.index("--port") + 1]
        root = str(Path(command[command.index("--data-root") + 1]).resolve())
    except (IndexError, OSError):
        continue
    if port == api_port and root == data_root:
        print(entry.name)
PY
)
for _ in {1..20}; do
  if ! "$python_bin" - "$api_host" "$api_port" <<'PY'
import socket
import sys
with socket.socket() as transport:
    transport.settimeout(0.05)
    raise SystemExit(0 if transport.connect_ex((sys.argv[1], int(sys.argv[2]))) != 0 else 1)
PY
  then
    sleep 0.1
  else
    break
  fi
done

if [[ -z "${GROOVEBOX_JACK_BRIDGE_BIN:-}" ]] && command -v groovebox-jack >/dev/null 2>&1; then
  export GROOVEBOX_JACK_BRIDGE_BIN="$(command -v groovebox-jack)"
fi
if [[ -z "${GROOVEBOX_SURGE_XT_BIN:-}" ]] && command -v surge-xt >/dev/null 2>&1; then
  export GROOVEBOX_SURGE_XT_BIN="$(command -v surge-xt)"
  export GROOVEBOX_AUTO_BUILD_SURGE=0
fi

bridge_bin="${GROOVEBOX_JACK_BRIDGE_BIN:-$repo_root/native/groovebox_jack/build-native/groovebox-jack}"
if [[ "${GROOVEBOX_SKIP_AUDIO_STACK:-0}" != "1" && ! -x "$bridge_bin" ]]; then
  "$repo_root/native/groovebox_jack/build.sh" native
fi

if [[ "${GROOVEBOX_SKIP_AUDIO_STACK:-0}" != "1" && "${GROOVEBOX_SKIP_SURGE:-0}" != "1" && "${GROOVEBOX_AUTO_BUILD_SURGE:-1}" == "1" && -z "${GROOVEBOX_SURGE_XT_BIN:-}" ]]; then
  bundled_surge="$repo_root/third_party/surge-xt/build/src/surge-xt/surge-xt_artefacts/Release/Standalone/Surge XT"
  if [[ ! -x "$bundled_surge" ]]; then
    echo "Building the Groovebox-enabled Surge XT standalone target once…"
    "$repo_root/bin/build-surge.sh"
  fi
fi

if [[ "${GROOVEBOX_AUDIO_STRICT:-0}" == "1" ]]; then audio_args+=(--strict); fi
if [[ "${GROOVEBOX_NO_LOADING_SCREEN:-0}" == "1" ]]; then audio_args+=(--no-loading-screen); fi
if [[ "${GROOVEBOX_SKIP_JACK:-0}" == "1" ]]; then audio_args+=(--skip-jack); fi
if [[ "${GROOVEBOX_SKIP_ROUTING:-0}" == "1" ]]; then audio_args+=(--skip-routing); fi

if [[ "${GROOVEBOX_SKIP_AUDIO_STACK:-0}" != "1" ]]; then
  "$python_bin" "$repo_root/audio_stack.py" "${audio_args[@]}"
fi

mkdir -p "$(dirname "$backend_log")" "$(dirname "$backend_pid_file")"
"$python_bin" -m backend.server --host "$api_host" --port "$api_port" --data-root "$data_root" >"$backend_log" 2>&1 &
backend_pid="$!"

deadline=$((SECONDS + 10))
backend_ready=0
while (( SECONDS < deadline )); do
  if ! kill -0 "$backend_pid" 2>/dev/null; then
    echo "Groovebox backend exited; see $backend_log" >&2
    exit 1
  fi
  if "$python_bin" - "$api_host" "$api_port" "$backend_pid" <<'PY'
import json
import sys
from urllib.request import urlopen
try:
    with urlopen(f"http://{sys.argv[1]}:{int(sys.argv[2])}/api/health", timeout=0.2) as response:
        payload = json.load(response)
except Exception:
    raise SystemExit(1)
valid = (payload.get("ok") is True and payload.get("service") == "groovebox"
         and payload.get("pid") == int(sys.argv[3])
         and "surge-control-v1" in payload.get("capabilities", []))
raise SystemExit(0 if valid else 1)
PY
  then
    backend_ready=1
    break
  fi
  sleep 0.1
done
if [[ "$backend_ready" -ne 1 ]]; then
  echo "Groovebox backend did not open $api_host:$api_port; see $backend_log" >&2
  exit 1
fi

"$python_bin" - "$backend_pid_file" "$backend_pid" <<'PY'
import json
import pathlib
import sys
pathlib.Path(sys.argv[1]).write_text(json.dumps({"processes": [
    {"name": "backend", "pid": int(sys.argv[2])},
]}, indent=2) + "\n", encoding="utf-8")
PY

"$repo_root/bin/ui.sh" "$@"
