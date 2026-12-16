"""Persistent Kit, Song and full Groovebox Scene objects."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .library import Library, safe_filename
from data_paths import AssetPaths


class ObjectError(ValueError):
    """Raised when a Kit or Song document is invalid."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _time_signature(value: Any) -> dict[str, int]:
    source = value if isinstance(value, dict) else {}
    numerator = max(2, min(255, int(source.get("numerator", 4))))
    denominator = int(source.get("denominator", 4))
    if denominator not in {2, 4, 8, 16, 32, 64, 128}:
        denominator = 4
    return {"numerator": numerator, "denominator": denominator}


class ObjectStore:
    def __init__(self, data_root: Path, library: Library) -> None:
        self.data_root = data_root.resolve()
        self.asset_paths = AssetPaths(self.data_root)
        self.library = library
        self.roots = {"kit": self.data_root / "kits", "song": self.data_root / "songs", "scene": self.data_root / "scenes"}
        self.song_audio_root = self.data_root / "song-tracks"
        self.scene_audio_root = self.data_root / "scene-tracks"
        for root in (*self.roots.values(), self.song_audio_root, self.scene_audio_root):
            root.mkdir(parents=True, exist_ok=True)

    def _root(self, kind: str) -> Path:
        if kind not in self.roots:
            raise ObjectError(f"Unknown object type: {kind}")
        return self.roots[kind]

    def _path(self, kind: str, object_id: str) -> Path:
        if safe_filename(object_id) != object_id or Path(object_id).suffix != ".json":
            raise ObjectError("Invalid object id")
        path = (self._root(kind) / object_id).resolve()
        if path.parent != self._root(kind).resolve():
            raise ObjectError("Object path escapes its data root")
        return path

    def _read(self, path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ObjectError("Object does not exist or is unreadable") from exc
        if not isinstance(payload, dict):
            raise ObjectError("Object document must contain a JSON object")
        return self.asset_paths.convert(payload, portable=False)

    def _write(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(self.asset_paths.convert(payload, portable=True), stream, indent=2)
                stream.write("\n")
            Path(temporary_name).replace(path)
        finally:
            Path(temporary_name).unlink(missing_ok=True)

    def list(self, kind: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for path in self._root(kind).glob("*.json"):
            try:
                payload = self._read(path)
            except ObjectError:
                continue
            payload["id"] = path.name
            result.append(payload)
        return sorted(result, key=lambda item: (int(item.get("midiIndex", 127)), str(item.get("createdAt", ""))))

    def get(self, kind: str, object_id: str) -> dict[str, Any]:
        payload = self._read(self._path(kind, object_id))
        payload["id"] = object_id
        return payload

    def _next_midi_index(self, kind: str) -> int:
        used = {int(item.get("midiIndex", -1)) for item in self.list(kind)}
        index = max(used, default=-1) + 1
        if index < 128:
            return index
        raise ObjectError(f"Groovebox supports at most 128 {kind}s")

    def _unique_id(self, kind: str, name: str) -> str:
        stem = safe_filename(name).lower().replace(" ", "-") or kind
        candidate = f"{stem}.json"
        index = 2
        while self._path(kind, candidate).exists():
            candidate = f"{stem}-{index}.json"
            index += 1
        return candidate

    def _sample_path(self, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        path = Path(text)
        if not path.is_absolute():
            path = self.library.resolve("sample", path.name)
        path = path.resolve()
        if path.parent != self.library.root("sample").resolve() or not path.is_file():
            raise ObjectError(f"Sample is not in the Groovebox library: {text}")
        return str(path)

    def create_kit(self, source: dict[str, Any]) -> dict[str, Any]:
        name = safe_filename(str(source.get("name", "New Kit")))
        samples = []
        raw_samples = source.get("samples", [])
        if not isinstance(raw_samples, list):
            raise ObjectError("Kit samples must be an array")
        for index, raw in enumerate(raw_samples[:8]):
            item = raw if isinstance(raw, dict) else {}
            samples.append({
                "slot": index,
                "label": safe_filename(str(item.get("label", f"Sample {index + 1}"))),
                "path": self._sample_path(item.get("path", "")),
                "note": max(0, min(127, int(item.get("note", 36 + index)))),
            })
        while len(samples) < 8:
            index = len(samples)
            samples.append({"slot": index, "label": f"Sample {index + 1}", "path": "", "note": 36 + index})
        now = _now()
        object_id = self._unique_id("kit", name)
        payload = {"type": "Kit", "name": name, "createdAt": now, "updatedAt": now,
                   "midiIndex": self._next_midi_index("kit"), "samples": samples}
        self._write(self._path("kit", object_id), payload)
        return {"id": object_id, **payload}

    def create_song(self, source: dict[str, Any], tracks: list[dict[str, Any]]) -> dict[str, Any]:
        name = safe_filename(str(source.get("name", "New Song")))
        normalised_tracks = []
        for index, raw in enumerate(tracks[:8]):
            item = raw if isinstance(raw, dict) else {}
            normalised_tracks.append({
                "slot": index,
                "label": safe_filename(str(item.get("label", f"Track {index + 1}"))),
                "path": str(item.get("path", "")),
            })
        while len(normalised_tracks) < 8:
            index = len(normalised_tracks)
            normalised_tracks.append({"slot": index, "label": f"Track {index + 1}", "path": ""})
        now = _now()
        object_id = self._unique_id("song", name)
        payload = {
            "type": "Song", "name": name, "tag": safe_filename(str(source.get("tag", "")), ""),
            "bpm": max(1.0, float(source.get("bpm", 120))),
            "timeSignature": _time_signature(source.get("timeSignature")),
            "bars": max(1, min(256, int(source.get("bars", 4)))),
            "createdAt": now, "updatedAt": now, "midiIndex": self._next_midi_index("song"),
            "tracks": normalised_tracks,
        }
        self._write(self._path("song", object_id), payload)
        return {"id": object_id, **payload}

    def create_scene(self, name: str, snapshot: dict[str, Any]) -> dict[str, Any]:
        name = safe_filename(name or "New Scene")
        now = _now()
        object_id = self._unique_id("scene", name)
        payload = {"type": "Scene", "name": name, "createdAt": now, "updatedAt": now,
                   "midiIndex": self._next_midi_index("scene"), "snapshot": deepcopy(snapshot)}
        self._write(self._path("scene", object_id), payload)
        return {"id": object_id, **payload}

    def rename(self, kind: str, object_id: str, name: str) -> dict[str, Any]:
        payload = self.get(kind, object_id)
        payload.pop("id", None)
        payload["name"] = safe_filename(name)
        payload["updatedAt"] = _now()
        self._write(self._path(kind, object_id), payload)
        return {"id": object_id, **payload}

    def duplicate(self, kind: str, object_id: str) -> dict[str, Any]:
        source = self.get(kind, object_id)
        if kind == "kit":
            return self.create_kit({**deepcopy(source), "name": f"{source['name']} copy"})
        if kind == "scene":
            return self.create_scene(f"{source['name']} copy", deepcopy(source.get("snapshot", {})))
        tracks = deepcopy(source.get("tracks", []))
        folder = self.song_audio_root / f"song-{datetime.now(timezone.utc).timestamp():.6f}".replace(".", "-")
        for track in tracks:
            original = Path(str(track.get("path", "")))
            if original.is_file():
                folder.mkdir(parents=True, exist_ok=True)
                destination = folder / original.name
                shutil.copy2(original, destination)
                track["path"] = str(destination)
        return self.create_song({**source, "name": f"{source['name']} copy"}, tracks)

    def delete(self, kind: str, object_id: str) -> None:
        path = self._path(kind, object_id)
        if not path.is_file():
            raise ObjectError("Object does not exist")
        payload = self._read(path)
        path.unlink()
        if kind in {"song", "scene"}:
            for track in payload.get("tracks", []):
                if not isinstance(track, dict) or not track.get("path"):
                    continue
                parent = Path(str(track["path"])).resolve().parent
                if parent.parent == self.song_audio_root.resolve():
                    shutil.rmtree(parent, ignore_errors=True)
            if kind == "scene":
                snapshot = payload.get("snapshot", {})
                candidates = [str(snapshot.get("sequencePath", ""))]
                candidates.extend(str(item.get("path", "")) for item in snapshot.get("recorderTracks", []) if isinstance(item, dict))
                parents = {Path(value).resolve().parent for value in candidates if value}
                referenced_elsewhere = set()
                for other in self.list("scene"):
                    other_snapshot = other.get("snapshot", {})
                    values = [str(other_snapshot.get("sequencePath", ""))]
                    values.extend(str(item.get("path", "")) for item in other_snapshot.get("recorderTracks", []) if isinstance(item, dict))
                    referenced_elsewhere.update(Path(value).resolve().parent for value in values if value)
                for parent in parents - referenced_elsewhere:
                    if parent.parent == self.scene_audio_root.resolve():
                        shutil.rmtree(parent, ignore_errors=True)
