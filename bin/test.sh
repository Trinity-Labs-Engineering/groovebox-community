#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cmake -S "$repo_root/native/groovebox_jack" -B "$repo_root/native/groovebox_jack/build-tests" -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build "$repo_root/native/groovebox_jack/build-tests" --parallel
ctest --test-dir "$repo_root/native/groovebox_jack/build-tests" --output-on-failure

cmake -S "$repo_root/plugins/recorder8" -B "$repo_root/plugins/recorder8/build-tests" -G Ninja -DRECORDER8_BUILD_PLUGIN=OFF
cmake --build "$repo_root/plugins/recorder8/build-tests" --parallel
ctest --test-dir "$repo_root/plugins/recorder8/build-tests" --output-on-failure

cmake -S "$repo_root/plugins/sequencer8" -B "$repo_root/plugins/sequencer8/build-tests" -G Ninja -DSEQUENCER8_BUILD_PLUGIN=OFF
cmake --build "$repo_root/plugins/sequencer8/build-tests" --parallel
ctest --test-dir "$repo_root/plugins/sequencer8/build-tests" --output-on-failure

python3 -m unittest discover -s "$repo_root/tests" -v
if [[ ! -d "$repo_root/ui/node_modules" ]]; then npm --prefix "$repo_root/ui" ci; fi
npm --prefix "$repo_root/ui" test
