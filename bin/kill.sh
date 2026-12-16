#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON_BIN:-python3}"
data_root="$("$python_bin" "$repo_root/data_paths.py")"
manifests=(
  "${GROOVEBOX_UI_PID_FILE:-$data_root/run/ui.json}"
  "${GROOVEBOX_BACKEND_PID_FILE:-$data_root/run/backend.json}"
  "${GROOVEBOX_AUDIO_PID_FILE:-$data_root/run/audio-stack.json}"
)
pids=()

for manifest in "${manifests[@]}"; do
  [[ -f "$manifest" ]] || continue
  while IFS= read -r pid; do
    [[ "$pid" =~ ^[0-9]+$ ]] && (( pid > 1 )) && pids+=("$pid")
  done < <("$python_bin" - "$manifest" <<'PY'
import json
import sys
try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError):
    payload = {}
for process in payload.get("processes", []):
    print(process.get("pid", ""))
PY
  )
done

if [[ "${GROOVEBOX_KILL_DRY_RUN:-0}" == "1" ]]; then
  printf '%s\n' "${pids[@]}"
  exit 0
fi

# audio_stack.py starts each audio client in its own session, with the manifest
# PID as session/process-group leader. Terminate that entire group so xvfb-run
# cannot leave its JUCE child behind. UI/backend processes are ordinary child
# processes and continue to receive a targeted signal.
signal_process() {
  local signal_name="$1" pid="$2" group
  [[ -d "/proc/$pid" ]] || return 0
  group="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')"
  if [[ "$group" == "$pid" ]]; then
    kill "-$signal_name" -- "-$pid" 2>/dev/null || true
  else
    kill "-$signal_name" "$pid" 2>/dev/null || true
  fi
}

for pid in "${pids[@]}"; do signal_process TERM "$pid"; done
for _ in {1..20}; do
  any_alive=0
  for pid in "${pids[@]}"; do if kill -0 "$pid" 2>/dev/null; then any_alive=1; fi; done
  [[ "$any_alive" -eq 0 ]] && break
  sleep 0.1
done
for pid in "${pids[@]}"; do signal_process KILL "$pid"; done

for manifest in "${manifests[@]}"; do
  if [[ -f "$manifest" ]]; then mv "$manifest" "$manifest.stopped.$(date +%s)"; fi
done
echo "Groovebox processes terminated."
