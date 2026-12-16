#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
surge_root="$repo_root/third_party/surge-xt"

git -C "$repo_root" submodule update --init --recursive third_party/surge-xt
cmake -S "$surge_root" -B "$surge_root/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
  -DSURGE_BUILD_TESTRUNNER=OFF \
  -DSURGE_SKIP_WERROR=ON
cmake --build "$surge_root/build" --parallel --target surge-xt_Standalone
