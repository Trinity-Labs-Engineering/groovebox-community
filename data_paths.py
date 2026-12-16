"""Shared persistent storage and portable asset references for Groovebox."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parent
ARTEMIS_DATA_ROOT = Path("/data/artemis/houston/data/groovebox")
ARTEMIS_CONFIG = Path("/etc/artemis/kiosk.env")
CONTENT_DIRS = ("kits", "songs", "scenes", "samples", "recordings", "patches",
                "midi", "synth-midi", "song-tracks", "scene-tracks", "downloads")
ASSET_DIRS = frozenset(CONTENT_DIRS) | {"previews"}


def data_root(environment: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environment is None else environment
    for name in ("GROOVEBOX_DATA_DIR", "LAUNCHPAD_HOUSTON_DATA_DIR", "HOUSTON_DATA_DIR"):
        value = env.get(name, "").strip()
        if value:
            path = Path(value).expanduser()
            return path if name == "GROOVEBOX_DATA_DIR" else path / "groovebox"
    for name in ("LAUNCHPAD_HOUSTON_ROOT", "ARTEMIS_HOUSTON_ROOT", "HOUSTON_ROOT"):
        value = env.get(name, "").strip()
        if value:
            return Path(value).expanduser() / "data/groovebox"
    if ARTEMIS_CONFIG.is_file() or Path("/data/artemis").is_dir():
        return ARTEMIS_DATA_ROOT
    # Ordinary development machines can still run without an Artemis partition.
    return REPO_ROOT / "data"


def prepare_data_root(root: Path, source: Path | None = None) -> Path:
    root = root.expanduser().resolve()
    source = (source or REPO_ROOT / "data").resolve()
    if ARTEMIS_CONFIG.is_file() and root.is_relative_to("/data") and not os.path.ismount("/data"):
        raise RuntimeError("Artemis /data is not mounted; refusing to save Groovebox data on the root filesystem.")
    root.mkdir(parents=True, exist_ok=True)
    marker = root / "state/checkout-data-migrated.json"
    # Copy once, never replace existing user data, and keep the source intact.
    # An archived marker also prevents deleted content from reappearing on restore.
    if source != root and not marker.exists():
        for name in (*CONTENT_DIRS, "state"):
            folder = source / name
            if not folder.is_dir() or folder.is_symlink():
                continue
            for parent, directories, files in os.walk(folder, followlinks=False):
                directories[:] = [item for item in directories if not (Path(parent) / item).is_symlink()]
                for filename in files:
                    original = Path(parent) / filename
                    if original.is_symlink() or original.name in {"audio-stack.json", marker.name}:
                        continue
                    destination = root / original.relative_to(source)
                    if not destination.exists():
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        if name in {"kits", "songs", "scenes", "state"} and original.suffix == ".json":
                            try:
                                payload = json.loads(original.read_text(encoding="utf-8"))
                            except (OSError, ValueError):
                                shutil.copy2(original, destination)
                            else:
                                destination.write_text(json.dumps(AssetPaths(source).convert(payload, portable=True), indent=2) + "\n", encoding="utf-8")
                        else:
                            shutil.copy2(original, destination)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"source": str(source), "version": 1}) + "\n", encoding="utf-8")
    for name in (*CONTENT_DIRS, "state", "run", "logs", "previews"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def configure_browser_profile(root: Path, profile: Path) -> None:
    """Set download/save destinations before Chromium starts, preserving its settings."""
    downloads = root.expanduser().resolve() / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    preferences = profile.expanduser() / "Default/Preferences"
    preferences.parent.mkdir(parents=True, exist_ok=True)
    settings = json.loads(preferences.read_text(encoding="utf-8")) if preferences.exists() else {}
    settings.setdefault("download", {}).update({
        "default_directory": str(downloads),
        "directory_upgrade": True,
        "prompt_for_download": False,
    })
    settings.setdefault("savefile", {})["default_directory"] = str(downloads)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=preferences.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(settings, output)
            output.flush()
            os.fsync(output.fileno())
            temporary.replace(preferences)
        finally:
            temporary.unlink(missing_ok=True)


class AssetPaths:
    """Store paths relative to the archive; expose absolute paths to native clients."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.legacy_roots = (REPO_ROOT / "data", ARTEMIS_DATA_ROOT)

    def _relative(self, value: str) -> Path | None:
        path = Path(value)
        if path.is_absolute():
            for root in (self.root, *self.legacy_roots):
                try:
                    path = path.relative_to(root)
                    break
                except ValueError:
                    continue
            else:
                return None
        elif len(path.parts) == 1:
            # Factory kits and uploaded lane selections historically use filenames.
            path = Path("samples") / path
        if not path.parts or path.parts[0] not in ASSET_DIRS or ".." in path.parts:
            return None
        return path

    def convert(self, value: Any, *, portable: bool) -> Any:
        if isinstance(value, list):
            return [self.convert(item, portable=portable) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in {"path", "sequencePath", "patchPath"} and isinstance(item, str) and item:
                relative = self._relative(item)
                result[key] = (relative.as_posix() if portable else str(self.root / relative)) if relative else item
            else:
                result[key] = self.convert(item, portable=portable)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Create persistent folders and copy legacy checkout content once")
    parser.add_argument("--browser-profile", type=Path, help="Configure a stopped Chromium profile to download into persistent storage")
    args = parser.parse_args()
    root = data_root()
    root = prepare_data_root(root) if args.prepare else root.expanduser().resolve()
    if args.browser_profile is not None:
        configure_browser_profile(root, args.browser_profile)
    print(root)


if __name__ == "__main__":
    main()
