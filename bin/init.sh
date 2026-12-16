#!/usr/bin/env bash
# Install the Linux dependencies needed to build and run Groovebox once.
set -euo pipefail

dry_run=0
if [[ "${1:-}" == "--dry-run" ]]; then
  dry_run=1
  shift
fi
if [[ $# -ne 0 ]]; then
  echo "Usage: ./main.sh init [--dry-run]" >&2
  exit 2
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

apt_nodejs_conflicts_with_npm() {
  local candidate

  candidate="$(
    apt-cache policy nodejs 2>/dev/null |
      awk '$1 == "Candidate:" { print $2; exit }'
  )"
  [[ -n "$candidate" && "$candidate" != "(none)" ]] || return 1

  apt-cache show "nodejs=$candidate" 2>/dev/null |
    awk '
      $1 == "Conflicts:" || $1 == "Breaks:" {
        for (field = 2; field <= NF; field++) {
          gsub(/,/, "", $field)
          if ($field == "npm") found = 1
        }
      }
      END { exit !found }
    '
}

select_apt_node_packages() {
  if apt_nodejs_conflicts_with_npm; then
    echo "The selected nodejs package includes npm; omitting the conflicting separate npm package."
  else
    packages+=(npm)
  fi
}

os_release_file="${ARTEMIS_OS_RELEASE_FILE:-/etc/os-release}"
if [[ ! -r "$os_release_file" ]]; then
  echo "Groovebox initialisation requires a recognised Linux distribution." >&2
  exit 1
fi
# Allow build and CI environments to provide their target distribution's
# metadata without changing the host's /etc/os-release.
# shellcheck disable=SC1090
source "$os_release_file"

machine_arch="$(uname -m)"
case "$machine_arch" in
  x86_64|amd64) platform="x86_64 development machine" ;;
  aarch64|arm64) platform="ARM64 Raspberry Pi OS target" ;;
  armv7l|armhf) platform="ARMv7 Raspberry Pi OS target" ;;
  *) platform="$machine_arch Debian-family machine" ;;
esac

# These cover the Python backend, React UI, JACK clients, JUCE standalone
# builds, Surge XT, and xvfb-run used by HEADLESS_SUBPROGRAMS.
package_manager=""
case "${ID:-}:${ID_LIKE:-}" in
  arch:*|cachyos:*|*:*arch*)
    package_manager="pacman"
    packages=(
      base-devel ca-certificates cmake git ninja pkgconf
      python python-pyserial nodejs npm chromium jack2 alsa-lib alsa-utils
      freetype2 fontconfig mesa libx11 libxcomposite libxcursor libxext libxi
      libxinerama libxrandr cairo libxkbcommon libxcb webkit2gtk-4.1
      xorg-server-xvfb xorg-xauth lame
    )
    ;;
  debian:*|raspbian:*|*:*debian*)
    package_manager="apt"
    packages=(
      build-essential ca-certificates cmake git ninja-build pkg-config
      python3 python3-serial nodejs chromium jackd2 alsa-utils libasound2-dev libjack-jackd2-dev
      libfreetype-dev libfontconfig1-dev libgl1-mesa-dev
      libx11-dev libxcomposite-dev libxcursor-dev libxext-dev libxi-dev
      libxinerama-dev libxrandr-dev libwebkit2gtk-4.1-dev
      libcairo-dev libxkbcommon-dev libxkbcommon-x11-dev
      libxcb-cursor-dev libxcb-keysyms1-dev libxcb-util-dev
      xvfb xauth lame
    )
    ;;
  *)
    echo "Groovebox initialisation supports Arch-family x86 development machines and Debian/Raspberry Pi OS targets; detected ${PRETTY_NAME:-unknown OS}." >&2
    exit 1
    ;;
esac

echo "Initialising Groovebox for $platform (${PRETTY_NAME:-Debian-family Linux})."

if (( dry_run )); then
  if [[ "$package_manager" == "apt" ]]; then
    select_apt_node_packages
  fi
  echo "Installing: ${packages[*]}"
  echo "Dry run: would install the packages above with $package_manager."
  exit 0
fi

sudo_command=()
if [[ "${EUID}" -ne 0 ]]; then
  if ! command -v sudo >/dev/null 2>&1; then
    echo "Run this script as root, or install sudo first." >&2
    exit 1
  fi
  sudo_command=(sudo)
fi

if [[ "$package_manager" == "apt" ]]; then
  "${sudo_command[@]}" env DEBIAN_FRONTEND=noninteractive apt-get update
  select_apt_node_packages
  echo "Installing: ${packages[*]}"
  "${sudo_command[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install --yes "${packages[@]}"
else
  echo "Installing: ${packages[*]}"
  "${sudo_command[@]}" pacman --sync --needed "${packages[@]}"
fi

git -C "$repo_root" submodule update --init --recursive

for required_command in node npm xvfb-run; do
  if ! command -v "$required_command" >/dev/null 2>&1; then
    echo "$required_command was not installed successfully; Groovebox cannot build or run yet." >&2
    exit 1
  fi
done

echo "Groovebox dependencies are ready. Next: ./main.sh run"
