from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import struct
import tempfile
import threading
import unittest
import wave
from types import SimpleNamespace
from urllib.request import Request, urlopen
from unittest import mock

from audio_stack import JackPortInfo
from backend.jack import JackConfigurationError, JackGraphManager
from backend.hardware_midi import HardwareMidiInput
from backend.library import Library, LibraryError, safe_filename
from backend.midi_map import write_midi_map
from backend.midi_runtime import MidiRuntime, decode_osc_midi
from backend.midi import PPQ, build_pattern, build_synth_pattern, normalise_steps, parse_pattern, steps_per_bar, variable_length
from backend.mixer import AlsaMixer
from backend.objects import ObjectStore
from backend.osc import OscError, PluginBridge, encode_message
from backend.server import BackendContext, make_server
from backend.surge import SurgeControl, decode_message


def audio_port(name: str, direction: str, *, physical: bool = False) -> JackPortInfo:
    return JackPortInfo(name, "audio", direction, physical)


def midi_port(name: str, direction: str, *, physical: bool = False) -> JackPortInfo:
    return JackPortInfo(name, "midi", direction, physical)


class OscTests(unittest.TestCase):
    def test_encodes_aligned_typed_message(self) -> None:
        packet = encode_message("/tempo", [150.0, 1, "beat"])
        self.assertEqual(len(packet) % 4, 0)
        self.assertTrue(packet.startswith(b"/tempo\0\0"))
        self.assertIn(b",fis\0\0\0\0", packet)
        self.assertIn(struct.pack(">f", 150.0), packet)

    def test_bridge_validates_and_sends_mapped_command(self) -> None:
        bridge = PluginBridge(recorder_port=1001, sequencer_port=1002)
        transport = mock.MagicMock()
        transport.__enter__.return_value = transport
        with mock.patch("backend.osc.socket.socket", return_value=transport):
            address, args = bridge.command("sequencer", "tempo", [150])
        self.assertEqual((address, args), ("/sequencer8/tempo", [150.0]))
        self.assertEqual(transport.sendto.call_args.args[1], ("127.0.0.1", 1002))
        with mock.patch("backend.osc.socket.socket", return_value=transport):
            address, args = bridge.command("recorder", "record_limit", [2])
        self.assertEqual((address, args), ("/recorder8/record-limit", [2.0]))
        with self.assertRaises(OscError):
            bridge.command("sequencer", "unknown", [])

    def test_decodes_surge_osc_responses(self) -> None:
        self.assertEqual(decode_message(encode_message("/param/macro/1", [0.75, "75 %"])),
                         ("/param/macro/1", [0.75, "75 %"]))


class MixerTests(unittest.TestCase):
    def test_sets_codec_level_using_the_control_native_range(self) -> None:
        current = "numid=1,iface=MIXER,name='OUT1 Volume'\n  ; type=INTEGER,access=rw---R--,values=1,min=0,max=255\n  : values=255\n"
        applied = "numid=1,iface=MIXER,name='OUT1 Volume'\n  ; type=INTEGER,access=rw---R--,values=1,min=0,max=255\n  : values=51\n"
        responses = [
            subprocess.CompletedProcess([], 0, stdout=current, stderr=""),
            subprocess.CompletedProcess([], 0, stdout=applied, stderr=""),
        ]
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch("backend.mixer.shutil.which", return_value="/usr/bin/amixer"),
            mock.patch("backend.mixer.subprocess.run", side_effect=responses) as run,
        ):
            result = AlsaMixer(Path(directory)).set_level("output-1", 20)

        self.assertEqual((result["level"], result["rawValue"]), (20, 51))
        self.assertEqual(run.call_args_list[1].args[0], [
            "/usr/bin/amixer", "-c", "CS4282P", "cset", "name=OUT1 Volume", "51",
        ])


class SurgeControlTests(unittest.TestCase):
    def test_builds_complete_parameter_metadata_and_sends_normalised_edits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            control = SurgeControl(Path(directory), start_listeners=False)
            control.accept("one", "/param/a/filter/1/cutoff", [0.5, "440 Hz"])
            control.accept("one", "/doc/param/a/filter/1/cutoff", ["Filter Cutoff", "float", "-60", "70"])
            control.accept("one", "/doc/param/a/filter/1/cutoff/ext", ["extend"])
            control.accept("one", "/param/a/filter/1/cutoff/extend+", [1.0])
            with mock.patch.object(PluginBridge, "send") as send:
                result = control.set_parameter("one", "/param/a/filter/1/cutoff", 1.4)
            state = control.state("one")
            control.close()
        self.assertTrue(state["connected"])
        self.assertEqual(len(state["parameters"]), 2)
        self.assertEqual(state["parameters"][0]["group"], "Scene A · Filter")
        self.assertEqual(result["value"], 1.0)
        send.assert_called_once_with("/param/a/filter/1/cutoff", [1.0], 17901)

    def test_discovers_uploaded_fxp_patches_with_opaque_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "patches/My Bass.fxp"
            path.parent.mkdir(parents=True); path.write_bytes(b"CcnK")
            control = SurgeControl(Path(directory), start_listeners=False)
            patches = control.patches()
            control.close()
        uploaded = next(patch for patch in patches if patch["collection"] == "User")
        self.assertEqual((uploaded["id"], uploaded["name"]), ("user:My Bass", "My Bass"))


class MidiTests(unittest.TestCase):
    def test_variable_length_encoding(self) -> None:
        self.assertEqual(variable_length(0), b"\x00")
        self.assertEqual(variable_length(128), b"\x81\x00")

    def test_pattern_is_format_zero_with_tempo_and_lane_notes(self) -> None:
        content = build_pattern([{"lane": 0, "step": 0, "velocity": 127}, {"lane": 7, "step": 15}], bpm=150, bars=1)
        self.assertEqual(content[:4], b"MThd")
        self.assertEqual(struct.unpack(">H", content[12:14])[0], PPQ)
        self.assertIn(b"\xff\x51\x03", content)
        self.assertIn(bytes((0x99, 36, 127)), content)
        self.assertIn(bytes((0x99, 43, 110)), content)

    def test_steps_are_validated_and_deduplicated(self) -> None:
        steps = normalise_steps([{"lane": 0, "step": 2}, {"lane": 0, "step": 2, "velocity": 90}, {"lane": 9, "step": 0}], bars=1)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].velocity, 90)

    def test_writes_non_four_four_time_signature(self) -> None:
        content = build_pattern([], bpm=90, bars=2, numerator=6, denominator=8)
        self.assertIn(b"\xff\x58\x04\x06\x03\x18\x08", content)

    def test_grid_width_follows_meter_and_subdivision(self) -> None:
        self.assertEqual(steps_per_bar(4, 4), 16)
        self.assertEqual(steps_per_bar(5, 4), 20)
        self.assertEqual(steps_per_bar(7, 8), 14)
        self.assertEqual(steps_per_bar(9, 16), 9)
        self.assertEqual(steps_per_bar(3, 2), 24)

    def test_non_four_four_pattern_keeps_notes_at_the_end_of_each_bar(self) -> None:
        content = build_pattern([{"lane": 0, "step": 19, "velocity": 101}], bars=1, numerator=5, denominator=4)
        parsed = parse_pattern(content)
        self.assertEqual(parsed["timeSignature"], {"numerator": 5, "denominator": 4})
        self.assertEqual(parsed["steps"], [{"lane": 0, "step": 19, "velocity": 101}])

    def test_saved_drum_pattern_round_trips_into_the_touch_grid(self) -> None:
        content = build_pattern([{"lane": 2, "step": 17, "velocity": 91}], bpm=375, bars=2, numerator=7, denominator=8)
        parsed = parse_pattern(content)
        self.assertEqual(parsed["bpm"], 375)
        self.assertEqual(parsed["bars"], 2)
        self.assertEqual(parsed["timeSignature"], {"numerator": 7, "denominator": 8})
        self.assertEqual(parsed["steps"], [{"lane": 2, "step": 17, "velocity": 91}])

    def test_rejects_truncated_midi_instead_of_partially_loading_it(self) -> None:
        with self.assertRaisesRegex(ValueError, "Truncated MIDI track data"):
            parse_pattern(build_pattern([], bpm=120)[:-2])

    def test_builds_arbitrary_length_synth_notes_above_the_drum_channel(self) -> None:
        content = build_synth_pattern([{"note": 64, "start": 3, "length": 7}], bpm=333)
        self.assertIn(bytes((0x90, 64, 104)), content)
        self.assertIn(bytes((0x80, 64, 0)), content)
        self.assertNotIn(bytes((0x99, 64, 104)), content)

    def test_extreme_touch_tempo_values_still_serialize_as_valid_midi(self) -> None:
        self.assertTrue(build_pattern([], bpm=1).startswith(b"MThd"))
        self.assertTrue(build_synth_pattern([], bpm=100_000_000).startswith(b"MThd"))


class GrooveboxObjectTests(unittest.TestCase):
    def test_kit_song_hierarchy_and_generated_midi_indexes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); library = Library(root); store = ObjectStore(root, library)
            sample = library.store("sample", "kick.wav", b"RIFF")
            kit = store.create_kit({"name": "Studio Kit", "samples": [{"label": "Big Kick", "path": str(sample), "note": 36}]})
            song = store.create_song({"name": "Night Drive", "tag": "set-a", "bpm": 128, "timeSignature": {"numerator": 6, "denominator": 8}}, [])
            mapping = write_midi_map(root, store)
            text = (root / "midi/map.md").read_text()
        self.assertEqual((kit["midiIndex"], song["midiIndex"]), (0, 0))
        self.assertEqual(kit["samples"][0]["label"], "Big Kick")
        self.assertEqual(song["timeSignature"], {"numerator": 6, "denominator": 8})
        self.assertEqual(len(song["tracks"]), 8)
        self.assertIn("0,0: Load Kit: Studio Kit", text)
        self.assertIn("1,0: Load Song: Night Drive", text)
        self.assertGreater(mapping["entryCount"], 80)

    def test_channel_filter_and_pc_cc_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); library = Library(root); store = ObjectStore(root, library)
            kit = store.create_kit({"name": "Kit One", "samples": []})
            bridge = mock.Mock()
            loaded: list[str] = []
            runtime = MidiRuntime(root, bridge, store, kit_loader=loaded.append, song_loader=loaded.append, start_listener=False)
            self.assertFalse(runtime.handle_midi(2, 0xC1, 0, 0))
            self.assertTrue(runtime.handle_midi(2, 0xC0, 0, 0))
            bridge.command.assert_called_with("sequencer", "play", [1])
            runtime.handle_midi(3, 0xB0, 0, 0)
            self.assertEqual(loaded, [kit["id"]])
            runtime.handle_midi(3, 0xB0, 6, 32)
            bridge.command.assert_called_with("sequencer", "sequence_trim", [32 / 127, 1.0])
            runtime.handle_midi(3, 0xB0, 9, 96)
            bridge.command.assert_called_with("recorder", "trim", [0, 0.0, 96 / 127])
            runtime.handle_midi(3, 0x90, 60, 100)
            bridge.command.assert_called_with("sequencer", "midi", [3, 0x90, 60, 100])
            self.assertEqual([call.args[2] for call in bridge.send.call_args_list[-2:]], [17901, 17902])
            bridge.reset_mock()
            self.assertTrue(runtime.handle_synth_midi(3, 0x90, 62, 99))
            bridge.command.assert_not_called()
            self.assertEqual([call.args[2] for call in bridge.send.call_args_list], [17901, 17902])
            self.assertFalse(runtime.handle_synth_midi(3, 0xB0, 1, 127))
            runtime.set_channel(10)
            self.assertFalse(runtime.handle_midi(2, 0xC0, 1, 0))
            self.assertTrue(runtime.handle_midi(2, 0xC9, 1, 0))
            runtime.close()

    def test_decodes_bridge_osc_packet(self) -> None:
        self.assertEqual(decode_osc_midi(encode_message("/groovebox/midi", [3, 0x90, 60, 100])), (3, 0x90, 60, 100))

    def test_physical_artemis_midi_forwards_notes_but_not_cc_or_pc(self) -> None:
        received: list[tuple[int, int, int, int]] = []
        hardware = HardwareMidiInput(
            lambda *message: received.append(message) or True,
            start_listener=False,
        )
        self.assertTrue(hardware.handle_event(SimpleNamespace(
            kind="NoteOn", channel=2, fields={"ch": 2, "note": 64, "vel": 105},
            data=(0x91, 64, 105),
        )))
        self.assertTrue(hardware.handle_event(SimpleNamespace(
            kind="NoteOff", channel=2, fields={"ch": 2, "note": 64, "vel": 12},
            data=(0x81, 64, 12),
        )))
        self.assertFalse(hardware.handle_event(SimpleNamespace(
            kind="CC", channel=2, fields={"ch": 2, "cc": 1, "value": 127},
            data=(0xB1, 1, 127),
        )))
        self.assertFalse(hardware.handle_event(SimpleNamespace(
            kind="ProgramChange", channel=2, fields={"ch": 2, "program": 8},
            data=(0xC1, 8),
        )))
        self.assertEqual(received, [
            (3, 0x91, 64, 105),
            (3, 0x81, 64, 12),
        ])
        self.assertEqual(hardware.status()["notesReceived"], 2)

    def test_physical_artemis_midi_uses_receive_mode_and_closes_client(self) -> None:
        client = mock.Mock()
        hardware = HardwareMidiInput(
            lambda *_message: True,
            acp_factory=lambda _port, **_kwargs: client,
        )
        client.set_midi_receive_mode.assert_called_once_with("receive")
        client.start_midi_listener.assert_called_once_with(hardware.handle_event)
        self.assertTrue(hardware.status()["running"])
        hardware.close()
        client.close.assert_called_once_with()


class LibraryTests(unittest.TestCase):
    def test_scoped_crud_operations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory))
            source = library.store("midi", "Beat.mid", b"midi")
            self.assertEqual(library.list("midi")[0]["id"], "Beat.mid")
            duplicate = library.duplicate("midi", source.name)
            self.assertEqual(duplicate.name, "Beat copy.mid")
            renamed = library.rename("midi", duplicate.name, "Second Beat")
            self.assertEqual(renamed.name, "Second Beat.mid")
            library.delete("midi", source.name)
            self.assertFalse(source.exists())

    def test_keeps_drum_and_synth_midi_in_separate_libraries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory))
            library.store("midi", "Beat.mid", b"drums")
            library.store("synth-midi", "Lead.mid", b"notes")
            self.assertEqual([item["id"] for item in library.list("midi")], ["Beat.mid"])
            self.assertEqual([item["id"] for item in library.list("synth-midi")], ["Lead.mid"])

    def test_rejects_traversal_and_wrong_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory))
            with self.assertRaises(LibraryError):
                library.resolve("midi", "../escape.mid")
            with self.assertRaises(LibraryError):
                library.store("sample", "malware.exe", b"x")
            with self.assertRaises(LibraryError):
                library.store("unknown", "file.mid", b"x")
        self.assertEqual(safe_filename("../../My:Beat"), "My-Beat")


class JackGraphManagerTests(unittest.TestCase):
    def test_reports_native_jack2_surge_clients_and_crossed_codec_selection(self) -> None:
        info = [
            *[audio_port(name, "output", physical=True) for name in ("system:capture_1", "system:capture_2")],
            *[audio_port(name, "input", physical=True) for name in ("system:playback_1", "system:playback_2")],
            *[audio_port(name, "input") for name in ("groovebox:in_L", "groovebox:in_R")],
            *[audio_port(name, "output") for name in ("groovebox:out_L", "groovebox:out_R")],
            midi_port("groovebox:in_M", "input"),
            midi_port("groovebox:out_M", "output"),
            *[audio_port(name, "output") for name in ("surge-xt.P.100.5:out_000", "surge-xt.P.100.5:out_001")],
            *[audio_port(name, "output") for name in ("surge-xt.P.200.5:out_000", "surge-xt.P.200.5:out_001")],
        ]
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ,
            {
                "GROOVEBOX_CAPTURE_PORTS": "system:capture_2,system:capture_1",
                "GROOVEBOX_OUTPUT_PORTS": "system:playback_2,system:playback_1",
            },
        ):
            result = JackGraphManager(Path(directory), port_provider=lambda: info).status()

        self.assertEqual(result["inputPorts"], ["system:capture_2", "system:capture_1"])
        self.assertEqual(result["outputPorts"], ["system:playback_2", "system:playback_1"])
        self.assertTrue(result["clients"]["surge-xt-1"])
        self.assertTrue(result["clients"]["surge-xt-2"])

    def test_saves_and_applies_selected_physical_devices(self) -> None:
        info = [
            *[audio_port(name, "output", physical=True) for name in ("Tascam:capture_FL", "Tascam:capture_FR")],
            *[audio_port(name, "input", physical=True) for name in ("HDMI:playback_FL", "HDMI:playback_FR")],
            *[audio_port(name, "input") for name in ("groovebox:in_L", "groovebox:in_R")],
            *[audio_port(name, "output") for name in ("groovebox:out_L", "groovebox:out_R")],
            midi_port("groovebox:in_M", "input"),
            midi_port("groovebox:out_M", "output"),
            *[audio_port(name, "input") for name in ("recorder8:input_FL", "recorder8:input_FR")],
            *[audio_port(name, "output") for name in ("recorder8:output_FL", "recorder8:output_FR")],
            *[audio_port(name, "output") for name in ("sequencer8:output_FL", "sequencer8:output_FR")],
        ]
        with tempfile.TemporaryDirectory() as directory, mock.patch("backend.jack.connect_route", return_value=True), mock.patch("audio_stack.run_command"):
            manager = JackGraphManager(Path(directory), port_provider=lambda: info)
            result = manager.configure("Tascam", "HDMI")
            saved = json.loads((Path(directory) / "state/jack-devices.json").read_text())
        self.assertTrue(result["applied"])
        self.assertEqual(saved["inputPorts"], ["Tascam:capture_FL", "Tascam:capture_FR"])
        self.assertEqual(saved["outputPorts"], ["HDMI:playback_FL", "HDMI:playback_FR"])

    def test_rejects_a_stale_device(self) -> None:
        manager = JackGraphManager(Path("/tmp/not-used"), port_provider=lambda: [])
        with self.assertRaises(JackConfigurationError):
            manager.configure("missing", "missing")


class BackendApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.bridge = mock.create_autospec(PluginBridge, instance=True)
        self.bridge.ports = {"recorder": 17801, "sequencer": 17802}
        self.bridge.command.return_value = ("/accepted", [])
        self.context = BackendContext(Path(self.temporary.name), self.bridge, start_midi=False)
        self.server = make_server("127.0.0.1", 0, self.context)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temporary.cleanup()

    def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, data=body, method=method, headers={"Content-Type": "application/json"})
        with urlopen(request) as response:
            return json.load(response)

    def test_health_and_pattern_creation(self) -> None:
        health = self.request("GET", "/api/health")
        self.assertTrue(health["ok"])
        self.assertIn("surge-control-v1", health["capabilities"])
        self.assertIn("recorder-state-v1", health["capabilities"])
        result = self.request("POST", "/api/sequencer/pattern", {
            "name": "Office Beat.mid", "bpm": 150, "bars": 1, "steps": [{"lane": 0, "step": 0}],
        })["result"]
        self.assertEqual(result["id"], "Office Beat.mid")
        self.assertEqual(result["bpm"], 150)
        self.assertTrue((Path(self.temporary.name) / "midi/Office Beat.mid").is_file())
        self.assertEqual(self.bridge.command.call_args_list[-3].args[:2], ("sequencer", "sequence_load"))

    def test_export_and_library_actions(self) -> None:
        result = self.request("POST", "/api/recorder/export", {"track": 0, "name": "Demo", "format": "wav"})
        self.assertEqual(result["result"]["id"], "Demo.wav")
        self.bridge.command.assert_called_with("recorder", "export", [0, mock.ANY, 0])

    def test_creates_a_separate_synth_pattern(self) -> None:
        result = self.request("POST", "/api/synth/pattern", {
            "name": "Touch Lead", "bpm": 360, "notes": [{"note": 72, "start": 2, "length": 6}],
        })["result"]
        self.assertEqual((result["id"], result["bpm"], result["noteCount"]), ("Touch Lead.mid", 360, 1))
        self.assertTrue((Path(self.temporary.name) / "synth-midi/Touch Lead.mid").is_file())

    def test_exposes_per_instance_surge_patch_and_parameter_routes(self) -> None:
        surge = mock.Mock()
        surge.patches.return_value = [{"id": "factory:Basses/Test", "name": "Test"}]
        surge.state.return_value = {"instance": "two", "connected": True, "parameters": []}
        surge.load_patch.return_value = {"instance": "one", "patch": "factory:Basses/Test"}
        surge.set_parameter.return_value = {"accepted": True, "instance": "two"}
        self.context.surge = surge

        self.assertEqual(self.request("GET", "/api/synth/patches")["result"][0]["name"], "Test")
        self.assertTrue(self.request("GET", "/api/synth/state?instance=two&refresh=1")["result"]["connected"])
        self.request("POST", "/api/synth/patch", {"instance": "one", "patchId": "factory:Basses/Test"})
        self.request("POST", "/api/synth/parameter", {"instance": "two", "address": "/param/macro/1", "value": 0.75})

        surge.state.assert_called_once_with("two", refresh=True)
        surge.load_patch.assert_called_once_with("one", "factory:Basses/Test")
        surge.set_parameter.assert_called_once_with("two", "/param/macro/1", 0.75)

    def test_generates_independent_left_and_right_waveform_previews(self) -> None:
        def export_track(_target: str, command: str, arguments: list) -> tuple[str, list]:
            if command == "export":
                path = Path(arguments[1]); path.parent.mkdir(parents=True, exist_ok=True)
                samples = b"".join(struct.pack("<hh", left, right) for left, right in [(1000, -4000), (8000, 2000), (-12000, 6000)] * 32)
                with wave.open(str(path), "wb") as output:
                    output.setnchannels(2); output.setsampwidth(2); output.setframerate(48000); output.writeframes(samples)
            return "/accepted", arguments

        self.bridge.command.side_effect = export_track
        preview = self.context.recorder_preview({"track": 0})
        self.assertTrue(preview["occupied"])
        self.assertEqual((len(preview["left"]), len(preview["right"])), (96, 96))
        self.assertNotEqual(preview["left"], preview["right"])
        self.assertTrue(all(len(point) == 2 for point in preview["left"]))
        self.assertLess(min(point[0] for point in preview["left"]), 0)

    def test_exposes_recorder8_native_state_without_exporting_the_selected_track(self) -> None:
        state_path = Path(self.temporary.name) / "run/recorder8/state.json"
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps({
            "version": 1,
            "ready": True,
            "sampleRate": 48000,
            "selectedTrack": 1,
            "updatedAtMs": 1234,
            "tracks": [
                {
                    "index": index,
                    "playing": index == 1,
                    "recording": False,
                    "overdubbing": False,
                    "looping": True,
                    "playhead": 240 if index == 1 else 0,
                    "length": 480 if index == 1 else 0,
                    "trimStart": 48 if index == 1 else 0,
                    "trimEnd": 432 if index == 1 else 0,
                }
                for index in range(8)
            ],
            "waveform": {
                "track": 1,
                "samplesPerPoint": 2,
                "points": [[-0.7, 0.5, -0.2, 0.9], [-0.1, 0.8, -0.6, 0.4]],
            },
        }), encoding="utf-8")

        state = self.request("GET", "/api/recorder/state")["result"]
        selected = state["tracks"][1]
        self.assertEqual(state["transport"]["selected_track_index"], 1)
        self.assertEqual(selected["playhead_ratio"], 0.5)
        self.assertEqual((selected["trim_start_ratio"], selected["trim_end_ratio"]), (0.1, 0.9))
        self.assertEqual(selected["waveform_left"][0], [-0.7, 0.5])
        self.assertEqual(selected["waveform_right"][0], [-0.2, 0.9])

        command_count = self.bridge.command.call_count
        preview = self.context.recorder_preview({"track": 1})
        self.assertTrue(preview["occupied"])
        self.assertEqual(preview["left"], selected["waveform_left"])
        self.assertEqual(self.bridge.command.call_count, command_count)

    def test_reads_and_updates_the_jack_device_graph(self) -> None:
        self.context.jack = mock.Mock()
        self.context.jack.status.return_value = {"running": True, "inputs": [], "outputs": []}
        self.context.jack.configure.return_value = {"running": True, "applied": True}
        self.assertTrue(self.request("GET", "/api/jack")["result"]["running"])
        result = self.request("POST", "/api/jack/config", {"inputId": "Tascam", "outputId": "HDMI"})
        self.assertTrue(result["result"]["applied"])
        self.context.jack.configure.assert_called_once_with("Tascam", "HDMI")

    def test_managed_exit_endpoint_schedules_launcher_shutdown(self) -> None:
        exited = threading.Event()
        self.context.exit_callback = exited.set

        result = self.request("POST", "/api/system/exit")

        self.assertTrue(result["result"]["accepted"])
        self.assertTrue(exited.wait(timeout=1))

    def test_reads_and_updates_alsa_codec_gains(self) -> None:
        self.context.mixer = mock.Mock()
        self.context.mixer.status.return_value = {"card": "CS4282P", "channels": [{"id": "output-1", "level": 100}]}
        self.context.mixer.set_level.return_value = {"id": "output-1", "level": 20}

        self.assertEqual(self.request("GET", "/api/mixer")["result"]["channels"][0]["level"], 100)
        result = self.request("POST", "/api/mixer/level", {"channelId": "output-1", "level": 20})

        self.assertEqual(result["result"]["level"], 20)
        self.context.mixer.set_level.assert_called_once_with("output-1", 20)

    def test_creates_loadable_kits_and_updates_the_midi_channel(self) -> None:
        kit = self.request("POST", "/api/kits", {"name": "808 Kit", "samples": [{"label": "Kick", "path": "", "note": 36}]})["result"]
        self.assertEqual(kit["midiIndex"], 0)
        self.assertEqual(self.request("GET", "/api/objects?kind=kit")["result"][0]["name"], "808 Kit")
        midi = self.request("POST", "/api/midi/config", {"channel": 10})["result"]
        self.assertEqual(midi["channel"], 10)
        self.assertTrue(any(entry["label"] == "Load Kit: 808 Kit" for entry in midi["entries"]))


if __name__ == "__main__":
    unittest.main()
