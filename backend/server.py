"""Stdlib HTTP API joining the Groovebox React UI to JUCE OSC controls."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import struct
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse
import wave

from .hardware_midi import HardwareMidiInput
from .jack import JackConfigurationError, JackGraphManager
from .library import Library, LibraryError, safe_filename
from .midi_map import write_midi_map
from .midi_runtime import MidiRuntime, MidiRuntimeError
from .midi import build_synth_pattern, parse_pattern, write_pattern
from .mixer import AlsaMixer, MixerError
from .objects import ObjectError, ObjectStore
from .osc import OscError, PluginBridge
from .performance import PerformanceState
from .recorder import RecorderStateError, RecorderTelemetry, recorder_state_path
from .surge import SurgeControl, SurgeControlError
from data_paths import data_root, prepare_data_root


MAX_REQUEST_BYTES = 128 * 1024 * 1024


class BackendContext:
    def __init__(
        self,
        data_root: Path,
        bridge: PluginBridge | None = None,
        *,
        start_midi: bool = True,
        surge: SurgeControl | None = None,
        start_surge: bool | None = None,
        exit_callback: Callable[[], None] | None = None,
    ) -> None:
        self.data_root = data_root.resolve()
        self.library = Library(self.data_root)
        self.bridge = bridge or PluginBridge()
        self.jack = JackGraphManager(self.data_root)
        self.objects = ObjectStore(self.data_root, self.library)
        self.surge = surge or SurgeControl(
            self.data_root, start_listeners=start_midi if start_surge is None else start_surge
        )
        self.performance = PerformanceState(self.data_root, self.bridge)
        self.recorder = RecorderTelemetry(recorder_state_path(self.data_root))
        self.mixer = AlsaMixer(self.data_root)
        self.midi = MidiRuntime(self.data_root, self.bridge, self.objects,
                                kit_loader=self.load_kit, song_loader=self.load_song,
                                scene_loader=self.load_scene, performance=self.performance,
                                start_listener=start_midi)
        self.hardware_midi = HardwareMidiInput(
            self.midi.handle_synth_midi, start_listener=start_midi
        )
        self.performance.set_tempo(self.performance.state()["bpm"])
        self.exit_callback = exit_callback

    def close(self) -> None:
        self.hardware_midi.close()
        self.midi.close()
        self.surge.close()

    def request_exit(self) -> dict[str, Any]:
        if self.exit_callback is None:
            return {"accepted": False, "detail": "Groovebox was not started by a managed launcher."}
        # Give the HTTP response enough time to reach Chromium before the
        # launcher tears down this backend, its kiosk, and the audio clients.
        timer = threading.Timer(0.2, self.exit_callback)
        timer.daemon = True
        timer.start()
        return {"accepted": True, "detail": "Returning to Launchpad."}

    def rpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        target = str(payload.get("target", ""))
        command = str(payload.get("command", ""))
        arguments = payload.get("args", [])
        if not isinstance(arguments, list):
            raise ValueError("RPC args must be an array")
        self.midi.observe_command(target, command, arguments)
        address, coerced = self.bridge.command(target, command, arguments)
        return {"accepted": True, "address": address, "args": coerced}

    def create_pattern(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = safe_filename(str(payload.get("name", "Current Pattern")))
        if Path(name).suffix.lower() in {".mid", ".midi"}:
            name = Path(name).stem
        bpm = max(1.0, float(payload.get("bpm", 120)))
        bars = max(1, min(8, int(payload.get("bars", 1))))
        steps = payload.get("steps", [])
        if not isinstance(steps, list):
            raise ValueError("Pattern steps must be an array")
        signature = payload.get("timeSignature", {})
        numerator = max(1, min(255, int(signature.get("numerator", 4)))) if isinstance(signature, dict) else 4
        denominator = int(signature.get("denominator", 4)) if isinstance(signature, dict) else 4
        if denominator not in {2, 4, 8, 16, 32, 64, 128}: denominator = 4
        path = self.library.root("midi") / f"{name}.mid"
        write_pattern(path, steps, bpm=bpm, bars=bars, numerator=numerator, denominator=denominator)
        self.bridge.command("sequencer", "sequence_load", [str(path)])
        self.bridge.command("sequencer", "tempo", [bpm])
        self.bridge.command("sequencer", "time_signature", [numerator, denominator])
        self.performance.update_component("sequencer", payload)
        return {"id": path.name, "name": path.stem, "bpm": bpm, "bars": bars,
                "timeSignature": {"numerator": numerator, "denominator": denominator}, "stepCount": len(steps)}

    def save_kit(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = self.objects.create_kit(payload)
        write_midi_map(self.data_root, self.objects)
        return result

    def create_synth_pattern(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = safe_filename(str(payload.get("name", "Synth Loop")))
        notes = payload.get("notes", [])
        if not isinstance(notes, list):
            raise ValueError("Synth notes must be an array")
        bpm = max(1.0, float(payload.get("bpm", 120)))
        path = self.library.root("synth-midi") / f"{Path(name).stem}.mid"
        temporary = path.with_suffix(".mid.tmp")
        temporary.write_bytes(build_synth_pattern(notes, bpm=bpm)); temporary.replace(path)
        return {"id": path.name, "name": path.stem, "extension": ".mid", "size": path.stat().st_size, "bpm": bpm, "noteCount": len(notes)}

    def _load_lanes(self, samples: list) -> list:
        # Sparse legacy kits carry explicit slots. Always reset unused lanes.
        slots = {row.get("slot", i): row for i, row in enumerate(samples) if isinstance(row, dict)}
        lanes = []
        root = self.library.root("sample")
        for index in range(8):
            sample = slots.get(index, {})
            path = Path(str(sample.get("path", "")))
            valid = (path.parent == root and not root.is_symlink()
                     and not path.is_symlink() and path.is_file())
            if valid:
                self.bridge.command("sequencer", "sample_load", [index, str(path)])
            else:
                self.bridge.command("sequencer", "sample_clear", [index])
            note = int(sample.get("note", 36 + index))
            self.bridge.command("sequencer", "sample_note", [index, note])
            lanes.append({"slot": index, "label": "Empty", "path": "", "note": note, **sample})
        return lanes

    def load_kit(self, object_id: str) -> dict[str, Any]:
        kit = self.objects.get("kit", object_id)
        kit["samples"] = self._load_lanes(kit.get("samples", []))
        component = self.performance.state().get("components", {}).get("sequencer", {})
        self.performance.update_component("sequencer", {**component, "kitId": object_id, "lanes": kit.get("samples", [])})
        return kit

    def save_song(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_tracks = payload.get("tracks", [])
        if not isinstance(raw_tracks, list):
            raise ObjectError("Song tracks must be an array")
        folder = self.objects.song_audio_root / f"song-{time.time_ns()}"
        tracks: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_tracks[:8]):
            item = raw if isinstance(raw, dict) else {}
            occupied = bool(item.get("occupied", False))
            path = folder / f"track-{index + 1:02d}.wav" if occupied else None
            if path is not None:
                self.bridge.command("recorder", "export", [index, str(path), 0])
            tracks.append({"slot": index, "label": safe_filename(str(item.get("label", f"Track {index + 1}"))),
                           "path": str(path) if path is not None else ""})
        expected = [Path(track["path"]) for track in tracks if track["path"]]
        deadline = time.monotonic() + 5.0
        while expected and time.monotonic() < deadline and not all(path.is_file() for path in expected):
            time.sleep(0.05)
        for track in tracks:
            if track["path"] and not Path(track["path"]).is_file():
                track["path"] = ""
        result = self.objects.create_song(payload, tracks)
        self.performance.update_component("recorder", {**payload, "tracks": raw_tracks, "songId": result["id"]})
        write_midi_map(self.data_root, self.objects)
        return result

    def load_song(self, object_id: str) -> dict[str, Any]:
        song = self.objects.get("song", object_id)
        tracks = song.get("tracks", [])
        for index in range(8):
            track = tracks[index] if index < len(tracks) and isinstance(tracks[index], dict) else {}
            path = str(track.get("path", ""))
            if path and Path(path).is_file():
                self.bridge.command("recorder", "import", [index, path])
            else:
                self.bridge.command("recorder", "clear", [index])
        signature = song.get("timeSignature", {"numerator": 4, "denominator": 4})
        self.midi.observe_command("recorder", "tempo", [float(song.get("bpm", 120))])
        self.bridge.command("recorder", "tempo", [float(song.get("bpm", 120))])
        self.bridge.command("recorder", "time_signature", [int(signature["numerator"]), int(signature["denominator"])])
        self.performance.update_component("recorder", {**song, "songId": object_id})
        return song

    def save_scene(self, payload: dict[str, Any]) -> dict[str, Any]:
        snapshot = self.performance.state()
        snapshot["surge"] = {instance: self.surge.snapshot(instance) for instance in ("one", "two")}
        folder = self.objects.scene_audio_root / f"scene-{time.time_ns()}"
        folder.mkdir(parents=True, exist_ok=True)
        recorder = snapshot.get("components", {}).get("recorder", {})
        raw_tracks = recorder.get("tracks", []) if isinstance(recorder, dict) else []
        scene_tracks = []
        for index in range(8):
            raw = raw_tracks[index] if index < len(raw_tracks) and isinstance(raw_tracks[index], dict) else {}
            path = folder / f"track-{index + 1:02d}.wav"
            if bool(raw.get("occupied", False)):
                self.bridge.command("recorder", "export", [index, str(path), 0])
            scene_tracks.append({"slot": index, "label": str(raw.get("label", f"Track {index + 1}")), "path": str(path)})
        deadline = time.monotonic() + 5.0
        expected = [Path(item["path"]) for item in scene_tracks if Path(item["path"]).is_file() or bool((raw_tracks[item["slot"]] if item["slot"] < len(raw_tracks) else {}).get("occupied", False))]
        while expected and time.monotonic() < deadline and not all(path.is_file() for path in expected):
            time.sleep(0.05)
        for item in scene_tracks:
            if not Path(item["path"]).is_file(): item["path"] = ""
        snapshot["recorderTracks"] = scene_tracks
        sequencer = snapshot.get("components", {}).get("sequencer", {})
        if isinstance(sequencer, dict) and isinstance(sequencer.get("steps"), list):
            pattern_path = folder / "sequencer.mid"
            signature = sequencer.get("timeSignature", {})
            write_pattern(pattern_path, sequencer["steps"], bpm=snapshot["bpm"],
                          bars=int(sequencer.get("bars", 1)), numerator=int(signature.get("numerator", 4)),
                          denominator=int(signature.get("denominator", 4)))
            snapshot["sequencePath"] = str(pattern_path)
        result = self.objects.create_scene(str(payload.get("name", "New Scene")), snapshot)
        write_midi_map(self.data_root, self.objects)
        return result

    def load_scene(self, object_id: str) -> dict[str, Any]:
        scene = self.objects.get("scene", object_id)
        snapshot = scene.get("snapshot", {})
        if not isinstance(snapshot, dict): raise ObjectError("Scene snapshot is invalid")
        state = self.performance.apply_snapshot(snapshot)
        sequence_path = str(snapshot.get("sequencePath", ""))
        if sequence_path and Path(sequence_path).is_file():
            self.bridge.command("sequencer", "sequence_load", [sequence_path])
        sequencer = snapshot.get("components", {}).get("sequencer", {})
        if isinstance(sequencer, dict):
            self._load_lanes(sequencer.get("lanes", []))
        tracks = snapshot.get("recorderTracks", [])
        for index in range(8):
            track = tracks[index] if index < len(tracks) and isinstance(tracks[index], dict) else {}
            path = str(track.get("path", ""))
            self.bridge.command("recorder", "import" if path and Path(path).is_file() else "clear", [index, path] if path and Path(path).is_file() else [index])
        surge_snapshot = snapshot.get("surge", {})
        for instance in ("one", "two"):
            item = surge_snapshot.get(instance, {}) if isinstance(surge_snapshot, dict) else {}
            if not isinstance(item, dict): continue
            patch_id = str(item.get("patch", ""))
            if patch_id:
                try: self.surge.load_patch(instance, patch_id)
                except SurgeControlError: pass
            for address, value in item.get("parameters", {}).items():
                try: self.surge.set_parameter(instance, str(address), float(value))
                except (SurgeControlError, ValueError): pass
            for assignment in item.get("macroAssignments", []):
                if isinstance(assignment, dict):
                    try: self.surge.assign_macro(instance, int(assignment.get("macro", 1)), str(assignment.get("address", "")), float(assignment.get("depth", .5)))
                    except (SurgeControlError, ValueError): pass
        return {**scene, "performance": state}

    def object_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        kind, action, object_id = str(payload.get("kind", "")), str(payload.get("action", "")), str(payload.get("id", ""))
        if kind not in {"kit", "song", "scene"}:
            raise ObjectError(f"Unknown object type: {kind}")
        if action == "load": return self.load_kit(object_id) if kind == "kit" else self.load_song(object_id) if kind == "song" else self.load_scene(object_id)
        if action == "rename": result = self.objects.rename(kind, object_id, str(payload.get("name", "")))
        elif action == "duplicate": result = self.objects.duplicate(kind, object_id)
        elif action == "delete": self.objects.delete(kind, object_id); result = {"deleted": object_id}
        else: raise ObjectError(f"Unknown object action: {action}")
        write_midi_map(self.data_root, self.objects)
        return result

    def upload(self, kind: str, lane: int | None, filename: str, content: bytes) -> dict[str, Any]:
        path = self.library.store(kind, filename, content)
        if kind == "sample":
            if lane is None or not 0 <= lane < 8:
                raise ValueError("A sample upload requires lane 0..7")
            self.bridge.command("sequencer", "sample_load", [lane, str(path)])
        elif kind == "midi":
            self.bridge.command("sequencer", "sequence_load", [str(path)])
        result = {"id": path.name, "name": path.stem, "extension": path.suffix.lower(), "size": path.stat().st_size}
        if kind == "midi":
            result["pattern"] = parse_pattern(content)
        return result

    def export_recording(self, payload: dict[str, Any]) -> dict[str, Any]:
        track = max(0, min(7, int(payload.get("track", 0))))
        format_name = "mp3" if str(payload.get("format", "wav")).lower() == "mp3" else "wav"
        name = safe_filename(str(payload.get("name", f"Track {track + 1}")))
        path = self.library.root("audio") / f"{name}.{format_name}"
        self.bridge.command("recorder", "export", [track, str(path), 1 if format_name == "mp3" else 0])
        return {"accepted": True, "id": path.name, "name": path.stem, "format": format_name}

    def recorder_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        track = max(0, min(7, int(payload.get("track", 0))))
        try:
            native = self.recorder.preview(track)
        except RecorderStateError:
            native = None
        if native is not None:
            return native
        path = self.data_root / "previews" / f"track-{track + 1}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        time.sleep(0.03)
        self.bridge.command("recorder", "export", [track, str(path), 0])
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not path.is_file():
            time.sleep(0.025)
        if not path.is_file():
            return {"track": track, "occupied": False, "left": [], "right": []}
        try:
            with wave.open(str(path), "rb") as source:
                channels, width, frames = source.getnchannels(), source.getsampwidth(), source.getnframes()
                if channels < 2 or width not in {2, 3, 4} or frames == 0:
                    return {"track": track, "occupied": False, "left": [], "right": []}
                scale = float(1 << (width * 8 - 1))
                buckets = min(256, frames)
                envelopes: list[list[list[float]]] = [[], []]
                for bucket in range(buckets):
                    start = bucket * frames // buckets
                    end = max(start + 1, (bucket + 1) * frames // buckets)
                    source.setpos(min(start, frames - 1))
                    raw = source.readframes(max(1, end - start))
                    minima = [0.0, 0.0]
                    maxima = [0.0, 0.0]
                    frame_count = len(raw) // (channels * width)
                    for frame in range(frame_count):
                        for channel in range(2):
                            offset = (frame * channels + channel) * width
                            sample = int.from_bytes(raw[offset:offset + width], "little", signed=True)
                            normalised = sample / scale
                            minima[channel] = min(minima[channel], normalised)
                            maxima[channel] = max(maxima[channel], normalised)
                    envelopes[0].append([minima[0], maxima[0]])
                    envelopes[1].append([minima[1], maxima[1]])
            return {"track": track, "occupied": True, "left": envelopes[0], "right": envelopes[1]}
        except (OSError, wave.Error, struct.error):
            return {"track": track, "occupied": False, "left": [], "right": []}

    def library_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        kind = str(payload.get("kind", ""))
        action = str(payload.get("action", ""))
        item_id = str(payload.get("id", ""))
        if action == "rename":
            path = self.library.rename(kind, item_id, str(payload.get("name", "")))
            return {"id": path.name}
        if action == "duplicate":
            path = self.library.duplicate(kind, item_id)
            return {"id": path.name}
        if action == "delete":
            self.library.delete(kind, item_id)
            return {"deleted": item_id}
        if action == "play":
            path = self.library.resolve(kind, item_id)
            if kind == "midi":
                self.bridge.command("sequencer", "sequence_load", [str(path)])
                self.bridge.command("sequencer", "play", [1])
            elif kind == "audio":
                track = max(0, min(7, int(payload.get("track", 0))))
                self.bridge.command("recorder", "import", [track, str(path)])
                self.bridge.command("recorder", "play", [track, 1])
            else:
                return {"accepted": False, "detail": "Surge patch loading RPC is not enabled yet."}
            return {"accepted": True, "id": item_id}
        raise ValueError(f"Unknown library action: {action}")


class GrooveboxRequestHandler(BaseHTTPRequestHandler):
    server_version = "GrooveboxHTTP/0.1"

    @property
    def context(self) -> BackendContext:
        return self.server.context  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_REQUEST_BYTES:
            raise ValueError("Request is too large")
        payload = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(payload, dict):
            raise ValueError("JSON request body must be an object")
        return payload

    def do_OPTIONS(self) -> None:
        self._send(204, {})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/health":
                self._send(200, {
                    "ok": True,
                    "service": "groovebox",
                    "pid": os.getpid(),
                    "capabilities": ["surge-control-v1", "performance-transport-v1", "recorder-state-v1", "scenes-v1"],
                    "osc": self.context.bridge.ports,
                })
                return
            if parsed.path == "/api/library":
                kind = parse_qs(parsed.query).get("kind", ["midi"])[0]
                self._send(200, {"ok": True, "items": self.context.library.list(kind)})
                return
            if parsed.path == "/api/jack":
                self._send(200, {"ok": True, "result": self.context.jack.status()})
                return
            if parsed.path == "/api/midi":
                result = self.context.midi.status()
                result["hardwareInput"] = self.context.hardware_midi.status()
                self._send(200, {"ok": True, "result": result})
                return
            if parsed.path == "/api/mixer":
                self._send(200, {"ok": True, "result": self.context.mixer.status()})
                return
            if parsed.path == "/api/performance":
                self._send(200, {"ok": True, "result": self.context.performance.state()})
                return
            if parsed.path == "/api/recorder/state":
                self._send(200, {"ok": True, "result": self.context.recorder.state()})
                return
            if parsed.path == "/api/synth/patches":
                self._send(200, {"ok": True, "result": self.context.surge.patches()})
                return
            if parsed.path == "/api/synth/state":
                query = parse_qs(parsed.query)
                instance = query.get("instance", ["one"])[0]
                refresh = query.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                self._send(200, {"ok": True, "result": self.context.surge.state(instance, refresh=refresh)})
                return
            if parsed.path == "/api/objects":
                kind = parse_qs(parsed.query).get("kind", ["kit"])[0]
                self._send(200, {"ok": True, "result": self.context.objects.list(kind)})
                return
            self._send(404, {"ok": False, "error": "Unknown endpoint"})
        except (ValueError, LibraryError, MixerError, RecorderStateError) as exc:
            self._send(400, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/upload":
                query = parse_qs(parsed.query)
                kind = query.get("kind", ["sample"])[0]
                lane_value = query.get("lane", [None])[0]
                lane = int(lane_value) if lane_value is not None else None
                filename = self.headers.get("X-Filename", query.get("name", ["upload.bin"])[0])
                length = int(self.headers.get("Content-Length", "0"))
                if length > MAX_REQUEST_BYTES:
                    raise ValueError("Upload is too large")
                result = self.context.upload(kind, lane, filename, self.rfile.read(length))
            else:
                payload = self._json_body()
                if parsed.path == "/api/rpc":
                    result = self.context.rpc(payload)
                elif parsed.path == "/api/sequencer/pattern":
                    result = self.context.create_pattern(payload)
                elif parsed.path == "/api/synth/pattern":
                    result = self.context.create_synth_pattern(payload)
                elif parsed.path == "/api/recorder/export":
                    result = self.context.export_recording(payload)
                elif parsed.path == "/api/recorder/preview":
                    result = self.context.recorder_preview(payload)
                elif parsed.path == "/api/library/action":
                    result = self.context.library_action(payload)
                elif parsed.path == "/api/jack/config":
                    result = self.context.jack.configure(str(payload.get("inputId", "")), str(payload.get("outputId", "")))
                elif parsed.path == "/api/midi/config":
                    result = self.context.midi.set_channel(int(payload.get("channel", 1)))
                elif parsed.path == "/api/mixer/level":
                    result = self.context.mixer.set_level(str(payload.get("channelId", "")), payload.get("level"))
                elif parsed.path == "/api/synth/note":
                    self.context.midi.send_synth_note(int(payload.get("note", 60)), int(payload.get("velocity", 0)), str(payload.get("target", "dual")), transpose=True)
                    result = {"accepted": True}
                elif parsed.path == "/api/synth/panic":
                    self.context.midi.panic(); result = {"accepted": True}
                elif parsed.path == "/api/synth/patch":
                    result = self.context.surge.load_patch(
                        str(payload.get("instance", "one")), str(payload.get("patchId", ""))
                    )
                elif parsed.path == "/api/synth/parameter":
                    result = self.context.surge.set_parameter(
                        str(payload.get("instance", "one")),
                        str(payload.get("address", "")),
                        float(payload.get("value", 0)),
                    )
                elif parsed.path == "/api/synth/macro":
                    result = self.context.surge.assign_macro(
                        str(payload.get("instance", "one")), int(payload.get("macro", 1)),
                        str(payload.get("address", "")), float(payload.get("depth", .5)),
                    )
                elif parsed.path == "/api/performance/tempo":
                    result = self.context.performance.set_tempo(float(payload.get("bpm", 120)))
                elif parsed.path == "/api/performance/transport":
                    result = self.context.performance.transport(str(payload.get("action", "")), payload.get("value"))
                    if not result["playing"]: self.context.midi.panic()
                elif parsed.path == "/api/performance/bypass":
                    result = self.context.performance.toggle_bypass(str(payload.get("page", "")))
                    if result["bypassed"].get("synth"): self.context.midi.panic()
                elif parsed.path == "/api/performance/synth":
                    self.context.midi.panic()
                    result = self.context.performance.configure_synth(str(payload.get("instance", "one")), payload)
                elif parsed.path == "/api/performance/component":
                    result = self.context.performance.update_component(str(payload.get("page", "")), payload.get("value", {}))
                elif parsed.path == "/api/kits":
                    result = self.context.save_kit(payload)
                elif parsed.path == "/api/songs":
                    result = self.context.save_song(payload)
                elif parsed.path == "/api/scenes":
                    result = self.context.save_scene(payload)
                elif parsed.path == "/api/objects/action":
                    result = self.context.object_action(payload)
                elif parsed.path == "/api/system/exit":
                    result = self.context.request_exit()
                else:
                    self._send(404, {"ok": False, "error": "Unknown endpoint"})
                    return
            self._send(200, {"ok": True, "result": result})
        except (ValueError, TypeError, json.JSONDecodeError, JackConfigurationError, LibraryError, MidiRuntimeError, MixerError, ObjectError, OscError, RecorderStateError, SurgeControlError) as exc:
            self._send(400, {"ok": False, "error": str(exc)})
        except OSError as exc:
            self._send(503, {"ok": False, "error": str(exc)})


class GrooveboxServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], context: BackendContext) -> None:
        super().__init__(address, GrooveboxRequestHandler)
        self.context = context

    def server_close(self) -> None:
        self.context.close()
        super().server_close()


def make_server(host: str, port: int, context: BackendContext) -> GrooveboxServer:
    return GrooveboxServer((host, port), context)


def managed_launcher_exit_callback(environment: dict[str, str] | None = None) -> Callable[[], None] | None:
    env = environment or os.environ
    raw_pid = env.get("GROOVEBOX_LAUNCHER_PID", "").strip()
    if not raw_pid.isdigit():
        return None
    launcher_pid = int(raw_pid)
    # The backend must be a direct child of the claimed launcher. This guards
    # against a stale or externally supplied PID targeting an unrelated task.
    if launcher_pid <= 1 or launcher_pid != os.getppid():
        return None
    return lambda: os.kill(launcher_pid, signal.SIGTERM)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-root", type=Path, default=data_root())
    args = parser.parse_args(argv)
    server = make_server(
        args.host,
        args.port,
        BackendContext(prepare_data_root(args.data_root), exit_callback=managed_launcher_exit_callback()),
    )
    print(f"Groovebox API listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
