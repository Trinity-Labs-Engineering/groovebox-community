"""Channel-filtered MIDI command dispatcher fed by the Groovebox JACK bridge."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import struct
import threading
from typing import Any, Callable

from .midi_map import PC_COMMANDS, write_midi_map
from .objects import ObjectStore
from .osc import PluginBridge


class MidiRuntimeError(ValueError):
    pass


def decode_osc_midi(packet: bytes) -> tuple[int, int, int, int] | None:
    def string_at(offset: int) -> tuple[str, int]:
        end = packet.find(b"\0", offset)
        if end < 0:
            raise ValueError
        value = packet[offset:end].decode("utf-8")
        return value, (end + 4) & ~3

    try:
        address, offset = string_at(0)
        tags, offset = string_at(offset)
        if address != "/groovebox/midi" or tags != ",iiii" or len(packet) < offset + 16:
            return None
        return struct.unpack_from(">iiii", packet, offset)
    except (UnicodeDecodeError, ValueError, struct.error):
        return None


class MidiRuntime:
    def __init__(
        self,
        data_root: Path,
        bridge: PluginBridge,
        objects: ObjectStore,
        *,
        kit_loader: Callable[[str], Any],
        song_loader: Callable[[str], Any],
        scene_loader: Callable[[str], Any] | None = None,
        performance: Any = None,
        port: int = 17800,
        start_listener: bool = True,
    ) -> None:
        self.data_root = data_root.resolve()
        self.bridge = bridge
        self.objects = objects
        self.kit_loader = kit_loader
        self.song_loader = song_loader
        self.scene_loader = scene_loader
        self.performance = performance
        self.config_path = self.data_root / "state/midi.json"
        self.channel = self._read_channel()
        self.selected_lane = 0
        self.selected_track = 0
        self.seq_bpm = 150.0
        self.rec_bpm = 120.0
        self.seq_signature = (4, 4)
        self.rec_signature = (4, 4)
        self.seq_trim = [0.0, 1.0]
        self.rec_trim = [[0.0, 1.0] for _ in range(8)]
        self.seq_state = {"play": False, "record": False, "loop": True, "metronome": False}
        self.rec_state = {key: [False] * 8 for key in ("play", "record", "overdub", "loop")}
        self.rec_metronome = False
        self.lane_muted = [False] * 8
        self.surge_ports = (17901, 17902)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._closing = threading.Event()
        write_midi_map(self.data_root, self.objects)
        if start_listener:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._socket.settimeout(0.2)
            self._socket.bind(("127.0.0.1", port))
            self._thread = threading.Thread(target=self._listen, name="groovebox-midi", daemon=True)
            self._thread.start()

    def _read_channel(self) -> int:
        try:
            value = int(json.loads(self.config_path.read_text(encoding="utf-8")).get("channel", 1))
        except (OSError, ValueError, TypeError, AttributeError):
            value = 1
        return max(1, min(16, value))

    def set_channel(self, value: int) -> dict[str, Any]:
        self.channel = max(1, min(16, int(value)))
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.config_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps({"channel": self.channel}, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.config_path)
        return self.status()

    def status(self) -> dict[str, Any]:
        result = write_midi_map(self.data_root, self.objects)
        result["channel"] = self.channel
        return result

    def close(self) -> None:
        self._closing.set()
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None

    def _listen(self) -> None:
        while not self._closing.is_set() and self._socket is not None:
            try:
                packet, _ = self._socket.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            message = decode_osc_midi(packet)
            if message is not None:
                self.handle_midi(*message)

    def send_synth_note(self, note: int, velocity: int, target: str = "dual", *, transpose: bool = False) -> None:
        if target not in {"dual", "one", "two"}:
            raise MidiRuntimeError(f"Unknown synth target: {target}")
        ports = self.surge_ports if target == "dual" else (self.surge_ports[0],) if target == "one" else (self.surge_ports[1],)
        instances = ("one", "two") if target == "dual" else (target,)
        routing = self.performance.state().get("synth", {}) if self.performance is not None else {}
        bypassed = bool(self.performance and self.performance.state().get("bypassed", {}).get("synth"))
        if bypassed and velocity > 0:
            return
        for instance, port in zip(instances, ports):
            config = routing.get(instance, {}) if transpose else {}
            output_note = note + int(config.get("transpose", 0))
            self.bridge.send("/mnote", [float(max(0, min(127, output_note))), float(max(0, min(127, velocity)))], port)

    def panic(self) -> None:
        for note in range(128):
            self.send_synth_note(note, 0)

    def handle_synth_midi(self, size: int, byte1: int, byte2: int, byte3: int) -> bool:
        """Route one external keyboard note to Surge without sequencer controls."""
        if size < 3:
            return False
        status = byte1 & 0xFF
        kind = status & 0xF0
        if kind not in {0x80, 0x90}:
            return False
        channel = (status & 0x0F) + 1
        note = byte2 & 0x7F
        velocity = (byte3 & 0x7F) if kind == 0x90 else 0
        return self._route_synth_note(channel, note, velocity)

    def _route_synth_note(self, channel: int, note: int, velocity: int) -> bool:
        accepted = False
        routing = self.performance.state().get("synth", {}) if self.performance is not None else {
            "one": {"midiChannel": self.channel, "noteLow": 0, "noteHigh": 127},
            "two": {"midiChannel": self.channel, "noteLow": 0, "noteHigh": 127},
        }
        for instance in ("one", "two"):
            config = routing.get(instance, {})
            wanted = int(config.get("midiChannel", self.channel))
            in_range = int(config.get("noteLow", 0)) <= note <= int(config.get("noteHigh", 127))
            if wanted in {0, channel} and (in_range or velocity == 0):
                self.send_synth_note(note, velocity, instance, transpose=True)
                accepted = True
        return accepted

    def handle_midi(self, size: int, byte1: int, byte2: int, byte3: int) -> bool:
        if size < 1:
            return False
        status = byte1 & 0xFF
        if not 0x80 <= status <= 0xEF:
            return False
        kind = status & 0xF0
        channel = (status & 0x0F) + 1
        data1, data2 = byte2 & 0x7F, byte3 & 0x7F
        if kind in {0x80, 0x90}:
            velocity = data2 if kind == 0x90 else 0
            accepted = False
            if channel == self.channel:
                self.bridge.command("sequencer", "midi", [3, status, data1, data2]); accepted = True
            return self._route_synth_note(channel, data1, velocity) or accepted
        if channel != self.channel:
            return False
        if kind == 0xC0:
            self._program(data1)
            return True
        if kind == 0xB0:
            self._control(data1, data2)
            return True
        return False

    def observe_command(self, target: str, command: str, args: list[Any]) -> None:
        if target == "sequencer":
            if command in self.seq_state and args:
                self.seq_state[command] = bool(args[-1])
            elif command == "select" and args:
                self.selected_lane = max(0, min(7, int(args[0])))
            elif command == "tempo" and args:
                self.seq_bpm = max(1.0, float(args[0]))
            elif command == "time_signature" and len(args) >= 2:
                self.seq_signature = (int(args[0]), int(args[1]))
            elif command == "sequence_trim" and len(args) >= 2:
                self.seq_trim = [float(args[0]), float(args[1])]
        elif target == "recorder":
            if command == "select" and args:
                self.selected_track = max(0, min(7, int(args[0])))
            elif command in self.rec_state and len(args) >= 2:
                self.rec_state[command][max(0, min(7, int(args[0])))] = bool(args[1])
            elif command == "tempo" and args:
                self.rec_bpm = max(1.0, float(args[0]))
            elif command == "trim" and len(args) >= 3:
                track = max(0, min(7, int(args[0])))
                self.rec_trim[track] = [float(args[1]), float(args[2])]

    def _send(self, target: str, command: str, args: list[Any]) -> None:
        self.observe_command(target, command, args)
        self.bridge.command(target, command, args)

    def _toggle_seq(self, key: str) -> None:
        value = not self.seq_state[key]
        self._send("sequencer", key, [1 if value else 0])

    def _toggle_rec(self, key: str, track: int) -> None:
        value = not self.rec_state[key][track]
        self._send("recorder", key, [track, 1 if value else 0])

    def _program(self, program: int) -> None:
        action = next((action for number, _, action in PC_COMMANDS if number == program), "")
        if action == "sequencer_toggle_play": self._toggle_seq("play")
        elif action == "sequencer_stop":
            self._send("sequencer", "play", [0]); self._send("sequencer", "record", [0])
        elif action == "sequencer_toggle_record": self._toggle_seq("record")
        elif action == "sequencer_toggle_loop": self._toggle_seq("loop")
        elif action == "sequencer_toggle_metronome":
            self.seq_state["metronome"] = not self.seq_state["metronome"]
            self._send("sequencer", "metronome", [int(self.seq_state["metronome"])])
        elif action == "sequencer_clear": self._send("sequencer", "sequence_clear", [])
        elif action == "recorder_toggle_play": self._toggle_rec("play", self.selected_track)
        elif action == "recorder_stop":
            for key in ("play", "record", "overdub"): self.rec_state[key] = [False] * 8
            self._send("recorder", "stop_all", [])
        elif action == "recorder_toggle_record": self._toggle_rec("record", self.selected_track)
        elif action == "recorder_toggle_overdub": self._toggle_rec("overdub", self.selected_track)
        elif action == "recorder_toggle_loop": self._toggle_rec("loop", self.selected_track)
        elif action == "recorder_clear": self._send("recorder", "clear", [self.selected_track])
        elif action == "recorder_play_all": self.rec_state["play"] = [True] * 8; self._send("recorder", "play_all", [])
        elif action == "recorder_toggle_metronome":
            self.rec_metronome = not self.rec_metronome
            self._send("recorder", "metronome", [int(self.rec_metronome)])
        elif action == "global_stop":
            if self.performance is not None: self.performance.transport("play", False)
            else: self._send("sequencer", "play", [0]); self._send("recorder", "stop_all", [])
            self._send("sequencer", "record", [0]); self.rec_state["play"] = [False] * 8; self.rec_state["record"] = [False] * 8; self.rec_state["overdub"] = [False] * 8; self.panic()
        elif action == "synth_panic": self.panic()
        elif action == "global_toggle_play" and self.performance is not None: self.performance.transport("play")
        elif action.startswith("global_bypass_") and self.performance is not None: self.performance.toggle_bypass(action.removeprefix("global_bypass_"))
        elif action.startswith("sequencer_lane_"):
            self.selected_lane = int(action.rsplit("_", 1)[1]); self._send("sequencer", "select", [self.selected_lane])
        elif action.startswith("sequencer_mute_"):
            lane = int(action.rsplit("_", 1)[1]); self.lane_muted[lane] = not self.lane_muted[lane]
            self._send("sequencer", "sample_mute", [lane, int(self.lane_muted[lane])])
        elif action.startswith("recorder_track_"):
            self.selected_track = int(action.rsplit("_", 1)[1]); self._send("recorder", "select", [self.selected_track])
        elif any(action.startswith(prefix) for prefix in ("recorder_play_", "recorder_record_", "recorder_overdub_", "recorder_loop_")):
            key = action.split("_")[1]; self._toggle_rec(key, int(action.rsplit("_", 1)[1]))
        elif action.startswith("recorder_clear_"): self._send("recorder", "clear", [int(action.rsplit("_", 1)[1])])
        elif action in {"sequencer_tempo_down", "recorder_tempo_down"}: self._set_tempo(self.seq_bpm - 1)
        elif action in {"sequencer_tempo_up", "recorder_tempo_up"}: self._set_tempo(self.seq_bpm + 1)
        elif action in {"sequencer_signature_next", "recorder_signature_next"}:
            signatures = ((4, 4), (3, 4), (6, 8), (5, 4), (7, 8))
            target = "sequencer" if action.startswith("sequencer") else "recorder"
            current = self.seq_signature if target == "sequencer" else self.rec_signature
            value = signatures[(signatures.index(current) + 1) % len(signatures)] if current in signatures else signatures[0]
            if target == "sequencer": self.seq_signature = value
            else: self.rec_signature = value
            self._send(target, "time_signature", list(value))
        elif action == "sequencer_rewind": self._send("sequencer", "seek", [0.0])
        elif action == "recorder_rewind": self._send("recorder", "seek", [self.selected_track, 0.0])

    def _control(self, controller: int, value: int) -> None:
        if controller in {0, 1, 12}:
            kind = "kit" if controller == 0 else "song" if controller == 1 else "scene"
            item = next((entry for entry in self.objects.list(kind) if int(entry.get("midiIndex", -1)) == value), None)
            if item:
                loader = self.kit_loader if kind == "kit" else self.song_loader if kind == "song" else self.scene_loader
                if loader is not None: loader(item["id"])
            return
        normalised = value / 127.0
        if controller == 2: self._send("sequencer", "seek", [normalised])
        elif controller == 3: self._send("recorder", "seek", [self.selected_track, normalised])
        elif controller in {4, 5}: self._set_tempo(20 + normalised * 280)
        elif controller in {6, 7}:
            edge = 0 if controller == 6 else 1
            self.seq_trim[edge] = min(normalised, self.seq_trim[1] - 1 / 127) if edge == 0 else max(normalised, self.seq_trim[0] + 1 / 127)
            self._send("sequencer", "sequence_trim", self.seq_trim.copy())
        elif controller in {8, 9}:
            edge = 0 if controller == 8 else 1
            trim = self.rec_trim[self.selected_track]
            trim[edge] = min(normalised, trim[1] - 1 / 127) if edge == 0 else max(normalised, trim[0] + 1 / 127)
            self._send("recorder", "trim", [self.selected_track, *trim])
        elif controller == 10:
            self.selected_lane = min(7, value // 16); self._send("sequencer", "select", [self.selected_lane])
        elif controller == 11:
            self.selected_track = min(7, value // 16); self._send("recorder", "select", [self.selected_track])

    def _set_tempo(self, value: float) -> None:
        value = max(20.0, min(300.0, float(value)))
        self.seq_bpm = self.rec_bpm = value
        if self.performance is not None:
            self.performance.set_tempo(value)
        else:
            self._send("sequencer", "tempo", [value]); self._send("recorder", "tempo", [value])
