"""Authoritative Groovebox tempo, transport, bypass and synth routing state."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import threading
import time
from typing import Any

from .osc import PluginBridge
from data_paths import AssetPaths


class PerformanceState:
    PAGES = ("sequencer", "recorder", "synth")

    def __init__(self, data_root: Path, bridge: PluginBridge) -> None:
        self.path = data_root.resolve() / "state/performance.json"
        self.asset_paths = AssetPaths(data_root)
        self.bridge = bridge
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {
            "bpm": 120.0,
            "playing": False,
            "looping": True,
            "position": 0.0,
            "startedAt": 0.0,
            "generation": 0,
            "sceneRevision": 0,
            "bypassed": {page: False for page in self.PAGES},
            "synth": {
                "one": {"midiChannel": 1, "transpose": 0, "noteLow": 0, "noteHigh": 127},
                "two": {"midiChannel": 2, "transpose": 0, "noteLow": 0, "noteHigh": 127},
            },
            "components": {},
        }
        self._load()

    def _load(self) -> None:
        try:
            loaded = self.asset_paths.convert(json.loads(self.path.read_text(encoding="utf-8")), portable=False)
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(loaded, dict):
            return
        self._state["bpm"] = max(20.0, min(300.0, float(loaded.get("bpm", 120))))
        self._state["looping"] = bool(loaded.get("looping", True))
        bypassed = loaded.get("bypassed", {})
        if isinstance(bypassed, dict):
            self._state["bypassed"].update({page: bool(bypassed.get(page, False)) for page in self.PAGES})
        synth = loaded.get("synth", {})
        if isinstance(synth, dict):
            for instance in ("one", "two"):
                if isinstance(synth.get(instance), dict):
                    self._state["synth"][instance] = self._normalise_synth(synth[instance])
        if isinstance(loaded.get("components"), dict):
            self._state["components"] = loaded["components"]

    def _save(self) -> None:
        payload = deepcopy(self._state)
        payload.update({"playing": False, "position": 0.0, "startedAt": 0.0})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(self.asset_paths.convert(payload, portable=True), indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    @staticmethod
    def _normalise_synth(source: dict[str, Any]) -> dict[str, int]:
        channel = int(source.get("midiChannel", 0))
        return {
            "midiChannel": max(0, min(16, channel)),
            "transpose": max(-48, min(48, int(source.get("transpose", 0)))),
            "noteLow": max(0, min(127, int(source.get("noteLow", 0)))),
            "noteHigh": max(0, min(127, int(source.get("noteHigh", 127)))),
        }

    def state(self) -> dict[str, Any]:
        with self._lock:
            result = deepcopy(self._state)
            if result["playing"]:
                result["position"] = max(0.0, time.monotonic() - float(result["startedAt"]))
            return result

    def set_tempo(self, bpm: float) -> dict[str, Any]:
        with self._lock:
            self._state["bpm"] = max(20.0, min(300.0, float(bpm)))
            bpm = self._state["bpm"]
            self._save()
        self.bridge.command("sequencer", "tempo", [bpm])
        self.bridge.command("recorder", "tempo", [bpm])
        return self.state()

    def configure_synth(self, instance: str, source: dict[str, Any]) -> dict[str, Any]:
        if instance not in {"one", "two"}:
            raise ValueError("Unknown Surge instance")
        with self._lock:
            current = {**self._state["synth"][instance], **source}
            current = self._normalise_synth(current)
            if current["noteLow"] > current["noteHigh"]:
                current["noteLow"], current["noteHigh"] = current["noteHigh"], current["noteLow"]
            self._state["synth"][instance] = current
            self._save()
        return self.state()

    def update_component(self, page: str, value: Any) -> dict[str, Any]:
        if page not in self.PAGES or not isinstance(value, dict):
            raise ValueError("Invalid performance component")
        with self._lock:
            self._state["components"][page] = deepcopy(value)
            self._save()
        return self.state()

    def transport(self, action: str, value: Any = None) -> dict[str, Any]:
        with self._lock:
            if action == "play":
                playing = not self._state["playing"] if value is None else bool(value)
                self._state["playing"] = playing
                self._state["startedAt"] = time.monotonic() if playing else 0.0
                if not playing:
                    self._state["position"] = 0.0
            elif action == "rewind":
                self._state["position"] = 0.0
                if self._state["playing"]:
                    self._state["startedAt"] = time.monotonic()
            elif action == "loop":
                self._state["looping"] = not self._state["looping"] if value is None else bool(value)
            else:
                raise ValueError("Unknown transport action")
            self._state["generation"] += 1
            state = deepcopy(self._state)
            self._save()
        if action == "play":
            enabled = bool(state["playing"])
            self.bridge.command("sequencer", "play", [int(enabled and not state["bypassed"]["sequencer"])])
            if enabled and not state["bypassed"]["recorder"]:
                self.bridge.command("recorder", "play_all", [])
            else:
                self.bridge.command("recorder", "stop_all", [])
        elif action == "rewind":
            self.bridge.command("sequencer", "seek", [0.0])
            for track in range(8):
                self.bridge.command("recorder", "seek", [track, 0.0])
        elif action == "loop":
            self.bridge.command("sequencer", "loop", [int(state["looping"])])
            for track in range(8):
                self.bridge.command("recorder", "loop", [track, int(state["looping"])])
        return self.state()

    def toggle_bypass(self, page: str) -> dict[str, Any]:
        if page not in self.PAGES:
            raise ValueError("Invalid bypass target")
        with self._lock:
            self._state["bypassed"][page] = not self._state["bypassed"][page]
            bypassed = self._state["bypassed"][page]
            playing = self._state["playing"]
            self._state["generation"] += 1
            self._save()
        if page == "sequencer":
            self.bridge.command("sequencer", "play", [int(playing and not bypassed)])
        elif page == "recorder":
            self.bridge.command("recorder", "stop_all" if bypassed or not playing else "play_all", [])
        return self.state()

    def apply_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._state["bpm"] = max(20.0, min(300.0, float(snapshot.get("bpm", self._state["bpm"]))))
            self._state["looping"] = bool(snapshot.get("looping", self._state["looping"]))
            if isinstance(snapshot.get("bypassed"), dict):
                self._state["bypassed"].update({page: bool(snapshot["bypassed"].get(page, False)) for page in self.PAGES})
            if isinstance(snapshot.get("synth"), dict):
                for instance in ("one", "two"):
                    if isinstance(snapshot["synth"].get(instance), dict):
                        self._state["synth"][instance] = self._normalise_synth(snapshot["synth"][instance])
            if isinstance(snapshot.get("components"), dict):
                self._state["components"] = deepcopy(snapshot["components"])
            self._state.update({"playing": False, "position": 0.0, "startedAt": 0.0})
            self._state["generation"] += 1
            self._state["sceneRevision"] += 1
            self._save()
        self.set_tempo(self._state["bpm"])
        return self.state()
