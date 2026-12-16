#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
with_surge=0
arch="native"

for argument in "$@"; do
  case "$argument" in
    --with-surge) with_surge=1 ;;
    native|x86_64|arm64|aarch64) arch="$argument" ;;
    *) echo "Usage: ./main.sh audio-build [native|arm64] [--with-surge]" >&2; exit 2 ;;
  esac
done

if [[ "$arch" == "arm64" || "$arch" == "aarch64" ]]; then
  # The host is Arch Linux while the appliance uses Debian.  The compiler
  # architecture alone is therefore insufficient: CMake must also use the
  # headers and libraries from the appliance, rather than Arch's ARM64 ones.
  arm64_sysroot="${GROOVEBOX_ARM64_SYSROOT:-${ARM_SYSROOT:-${PI_SYSROOT:-/opt/pi-sysroot}}}"
  if [[ ! -d "$arm64_sysroot" ]]; then
    echo "ARM64 sysroot not found at $arm64_sysroot." >&2
    echo "Set GROOVEBOX_ARM64_SYSROOT (or ARM_SYSROOT/PI_SYSROOT) to a Debian ARM64 device sysroot." >&2
    exit 1
  fi
  required_sysroot_files=(
    "usr/include/alsa/asoundlib.h"
    "usr/include/jack/jack.h"
    "usr/include/fontconfig/fontconfig.h"
    "usr/include/freetype2/freetype/freetype.h"
    "usr/include/X11/Xlib.h"
    "usr/include/X11/extensions/XShm.h"
    "usr/include/X11/extensions/Xrandr.h"
    "usr/include/X11/extensions/Xinerama.h"
    "usr/include/X11/Xcursor/Xcursor.h"
    "usr/include/X11/extensions/XInput2.h"
    "usr/include/aarch64-linux-gnu/bits/wordsize.h"
    "usr/lib/aarch64-linux-gnu/pkgconfig/jack.pc"
    "lib/aarch64-linux-gnu/libc.so.6"
    "lib/aarch64-linux-gnu/libm.so.6"
  )
  missing_sysroot_files=()
  for required_file in "${required_sysroot_files[@]}"; do
    [[ -f "$arm64_sysroot/$required_file" ]] || missing_sysroot_files+=("$required_file")
  done
  if ((${#missing_sysroot_files[@]})); then
    echo "ARM64 sysroot at $arm64_sysroot is missing JUCE/JACK development files:" >&2
    printf '  %s\n' "${missing_sysroot_files[@]}" >&2
    echo "Install the target packages libasound2-dev libjack-jackd2-dev libfontconfig1-dev libfreetype-dev libx11-dev libxext-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev, then re-sync its /usr and /lib directories." >&2
    exit 1
  fi
  if ! command -v aarch64-linux-gnu-gcc >/dev/null 2>&1 || ! command -v aarch64-linux-gnu-g++ >/dev/null 2>&1; then
    echo "ARM64 builds require aarch64-linux-gnu-gcc and aarch64-linux-gnu-g++." >&2
    exit 1
  fi
  export GROOVEBOX_ARM64_SYSROOT="$(cd "$arm64_sysroot" && pwd -P)"
fi

"$repo_root/native/groovebox_jack/build.sh" "$arch"
"$repo_root/plugins/recorder8/build.sh" "$arch"
"$repo_root/plugins/sequencer8/build.sh" "$arch"

if [[ "$arch" == "arm64" || "$arch" == "aarch64" ]]; then
  # Do not discover a glibc mismatch only after the binary reaches the
  # prototype. The target libraries in the synced sysroot define the maximum
  # GLIBC symbol version that can be requested at runtime.
  target_libc="$GROOVEBOX_ARM64_SYSROOT/lib/aarch64-linux-gnu/libc.so.6"
  target_libm="$GROOVEBOX_ARM64_SYSROOT/lib/aarch64-linux-gnu/libm.so.6"
  target_glibc_version="$({ readelf --version-info "$target_libc"; readelf --version-info "$target_libm"; } | grep -oE 'GLIBC_[0-9]+(\.[0-9]+)+' | sed 's/GLIBC_//' | sort -V | tail -n1)"
  configuration="${CMAKE_BUILD_TYPE:-Release}"
  for plugin_name in recorder8 sequencer8; do
    plugin_binary="$repo_root/plugins/$plugin_name/build-$arch/${plugin_name}_artefacts/$configuration/Standalone/$plugin_name"
    if [[ ! -x "$plugin_binary" ]]; then
      echo "Expected ARM64 standalone binary was not produced: $plugin_binary" >&2
      exit 1
    fi
    required_glibc_version="$(readelf --version-info "$plugin_binary" | grep -oE 'GLIBC_[0-9]+(\.[0-9]+)+' | sed 's/GLIBC_//' | sort -V | tail -n1)"
    if [[ -z "$required_glibc_version" || -z "$target_glibc_version" ]]; then
      echo "Could not determine GLIBC symbol versions for $plugin_binary." >&2
      exit 1
    fi
    if [[ "$(printf '%s\n%s\n' "$required_glibc_version" "$target_glibc_version" | sort -V | tail -n1)" != "$target_glibc_version" ]]; then
      echo "$plugin_binary requires GLIBC_$required_glibc_version, but the prototype sysroot provides GLIBC_$target_glibc_version." >&2
      exit 1
    fi
    echo "$plugin_name is compatible with sysroot GLIBC_$target_glibc_version (requires at most GLIBC_$required_glibc_version)."
  done
fi

if [[ "$with_surge" -eq 1 ]]; then
  if [[ "$arch" != "native" && "$arch" != "x86_64" ]]; then
    echo "Surge XT cross-compilation needs its platform-specific toolchain; build it separately for $arch." >&2
    exit 2
  fi
  "$repo_root/bin/build-surge.sh"
fi
