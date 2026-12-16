#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  cat <<'EOF'
Usage: ./main.sh <command> [args...]

Commands:
  init         Install Debian/Raspberry Pi OS build and runtime dependencies (bin/init.sh)
  build        Build the Vite app for deployment (bin/build.sh)
  audio-build  Build recorder8 and sequencer8; pass --with-surge to build Surge XT
  run          Start the audio stack and 1560x720 Chromium UI (bin/run.sh)
  kill         Stop processes launched by Groovebox (bin/kill.sh)
  test         Run C++, Python, and frontend tests (bin/test.sh)
EOF
}

if [[ $# -eq 0 ]]; then
  usage
  exit 1
fi

command_name="$1"
shift
case "$command_name" in
  init) exec "$repo_root/bin/init.sh" "$@" ;;
  build) exec "$repo_root/bin/build.sh" "$@" ;;
  audio-build) exec "$repo_root/bin/build-audio.sh" "$@" ;;
  run) exec "$repo_root/bin/run.sh" "$@" ;;
  kill) exec "$repo_root/bin/kill.sh" "$@" ;;
  test) exec "$repo_root/bin/test.sh" "$@" ;;
  help|-h|--help) usage ;;
  *)
    echo "Unknown command: $command_name" >&2
    usage >&2
    exit 2
    ;;
esac
