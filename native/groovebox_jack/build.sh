#!/usr/bin/env bash
set -euo pipefail

bridge_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$bridge_root/../.." && pwd)"
arch="${1:-native}"
build_dir="${GROOVEBOX_JACK_BUILD_DIR:-$bridge_root/build-$arch}"
cmake_args=(-S "$bridge_root" -B "$build_dir" -G Ninja -DCMAKE_BUILD_TYPE="${CMAKE_BUILD_TYPE:-Release}")

case "$arch" in
  native|x86_64) ;;
  arm64|aarch64)
    cmake_args+=("-DCMAKE_TOOLCHAIN_FILE=$repo_root/plugins/recorder8/cmake/linux-aarch64.cmake")
    ;;
  *) echo "Usage: ./build.sh [native|x86_64|arm64|aarch64]" >&2; exit 2 ;;
esac

cmake "${cmake_args[@]}"
cmake --build "$build_dir" --parallel
if [[ "$arch" == "arm64" || "$arch" == "aarch64" ]]; then
  echo "Skipping target test execution for $arch build."
else
  ctest --test-dir "$build_dir" --output-on-failure
fi
