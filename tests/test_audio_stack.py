from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

import audio_stack


class AlsaDiscoveryTests(unittest.TestCase):
    def test_parses_named_card_and_device(self) -> None:
        text = """card 0: NVidia [HDA NVidia], device 3: HDMI 0 [SONY TV]\ncard 1: Generic [HD-Audio Generic], device 0: ALC887 [Analog]\n"""
        self.assertEqual(
            audio_stack.parse_alsa_devices(text),
            [("NVidia", 3, "HDMI 0"), ("Generic", 0, "ALC887")],
        )

    @mock.patch.object(audio_stack, "discover_alsa_device")
    def test_jack_command_uses_gp106_playback_and_codec_capture(self, discover: mock.Mock) -> None:
        discover.side_effect = ["hw:Generic,0", "hw:NVidia,3"]
        command = audio_stack.jackd_command({})
        self.assertEqual(command[-4:], ["-C", "hw:Generic,0", "-P", "hw:NVidia,3"])
        self.assertIn("48000", command)


class JackGraphTests(unittest.TestCase):
    def test_rejects_a_split_recorder_client_instead_of_cross_wiring_audio(self) -> None:
        ports = [
            *["groovebox:" + name for name in ("in_L", "in_R", "out_L", "out_R")],
            *["recorder8:" + name for name in ("in_000", "in_001")],
            *["recorder8-117:" + name for name in ("out_000", "out_001")],
            *["sequencer8:" + name for name in ("out_000", "out_001")],
            *["system:" + name for name in ("capture_FL", "capture_FR", "playback_FL", "playback_FR")],
        ]
        with self.assertRaises(audio_stack.AudioStackError):
            audio_stack.desired_routes(ports)

    PORTS = [
        "codec:capture_FL",
        "codec:capture_FR",
        "groovebox:in_L",
        "groovebox:in_R",
        "groovebox:in_M",
        "groovebox:out_L",
        "groovebox:out_R",
        "groovebox:out_M",
        "recorder8:input_FL",
        "recorder8:input_FR",
        "recorder8:output_FL",
        "recorder8:output_FR",
        "sequencer8:output_FL",
        "sequencer8:output_FR",
        "sequencer8:midi_output",
        "sequencer8:midi_input",
        "surge-xt-1:output_FL",
        "surge-xt-1:output_FR",
        "surge-xt-1:midi_input",
        "surge-xt-2:output_FL",
        "surge-xt-2:output_FR",
        "surge-xt-2:midi_input",
        "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FL",
        "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FR",
    ]

    def test_routes_codec_and_every_client_to_gp106(self) -> None:
        routes = audio_stack.desired_routes(self.PORTS)
        self.assertEqual(len(routes), 17)
        self.assertEqual(routes[0], audio_stack.JackRoute("codec:capture_FL", "groovebox:in_L"))
        self.assertIn(audio_stack.JackRoute("sequencer8:output_FL", "groovebox:in_L"), routes)
        self.assertIn(audio_stack.JackRoute("surge-xt-1:output_FL", "groovebox:in_L"), routes)
        self.assertIn(audio_stack.JackRoute("groovebox:out_L", "recorder8:input_FL"), routes)
        self.assertIn(audio_stack.JackRoute("groovebox:out_L", "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FL"), routes)
        self.assertIn(audio_stack.JackRoute("recorder8:output_FL", "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FL"), routes)
        self.assertIn(audio_stack.JackRoute("groovebox:out_M", "sequencer8:midi_input"), routes)
        self.assertIn(audio_stack.JackRoute("sequencer8:midi_output", "surge-xt-1:midi_input"), routes)

    def test_routes_native_jack2_surge_playback_clients(self) -> None:
        ports = [
            port for port in self.PORTS
            if not port.startswith("surge-xt-")
        ] + [
            "surge-xt.C.4101.4:in_000",
            "surge-xt.C.4101.4:in_001",
            "surge-xt.P.4101.5:out_000",
            "surge-xt.P.4101.5:out_001",
            "surge-xt.C.4202.4:in_000",
            "surge-xt.C.4202.4:in_001",
            "surge-xt.P.4202.5:out_000",
            "surge-xt.P.4202.5:out_001",
        ]

        routes = audio_stack.desired_routes(ports)

        self.assertIn(audio_stack.JackRoute("surge-xt.P.4101.5:out_000", "groovebox:in_L"), routes)
        self.assertIn(audio_stack.JackRoute("surge-xt.P.4202.5:out_001", "groovebox:in_R"), routes)

    def test_routes_native_jack2_recorder_and_sequencer_clients(self) -> None:
        ports = [
            port for port in self.PORTS
            if not port.startswith("recorder8:") and not port.startswith("sequencer8:")
        ] + [
            "recorder8.C.5101.4:in_000",
            "recorder8.C.5101.4:in_001",
            "recorder8.P.5101.5:out_000",
            "recorder8.P.5101.5:out_001",
            "sequencer8.P.5202.5:out_000",
            "sequencer8.P.5202.5:out_001",
        ]

        routes = audio_stack.desired_routes(ports)

        self.assertIn(audio_stack.JackRoute("groovebox:out_L", "recorder8.C.5101.4:in_000"), routes)
        self.assertIn(
            audio_stack.JackRoute(
                "recorder8.P.5101.5:out_001",
                "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FR",
            ),
            routes,
        )
        self.assertIn(audio_stack.JackRoute("sequencer8.P.5202.5:out_000", "groovebox:in_L"), routes)

    def test_routes_first_stereo_pair_from_recorder_with_auxiliary_ports(self) -> None:
        ports = [
            port for port in self.PORTS
            if not port.startswith("recorder8:") and not port.startswith("sequencer8:")
        ] + [
            "recorder8:in_1",
            "recorder8:in_2",
            "recorder8:in_3",
            "recorder8:out_1",
            "recorder8:out_2",
            "recorder8:out_3",
            "sequencer8:out_1",
            "sequencer8:out_2",
            "sequencer8:out_3",
        ]

        routes = audio_stack.desired_routes(ports)

        self.assertIn(audio_stack.JackRoute("groovebox:out_L", "recorder8:in_1"), routes)
        self.assertIn(audio_stack.JackRoute("groovebox:out_R", "recorder8:in_2"), routes)
        self.assertNotIn(audio_stack.JackRoute("groovebox:out_L", "recorder8:in_3"), routes)
        self.assertIn(
            audio_stack.JackRoute(
                "recorder8:out_2",
                "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FR",
            ),
            routes,
        )

    def test_explicit_port_overrides_win(self) -> None:
        ports = self.PORTS + ["custom:left", "custom:right"]
        routes = audio_stack.desired_routes(
            ports,
            {"GROOVEBOX_OUTPUT_PORTS": "custom:left,custom:right", "GROOVEBOX_CAPTURE_PORTS": "codec:capture_FL,codec:capture_FR"},
        )
        self.assertIn(audio_stack.JackRoute("groovebox:out_L", "custom:left"), routes)
        self.assertIn(audio_stack.JackRoute("recorder8:output_FR", "custom:right"), routes)

    def test_missing_codec_capture_is_reported(self) -> None:
        ports = [port for port in self.PORTS if not port.startswith("codec:")]
        with self.assertRaisesRegex(audio_stack.AudioStackError, "No stereo JACK input"):
            audio_stack.desired_routes(ports)

    def test_partial_graph_keeps_codec_passthrough_and_surge_audio(self) -> None:
        ports = [
            port for port in self.PORTS
            if not port.startswith("recorder8:") and not port.startswith("sequencer8:")
        ]

        routes = audio_stack.desired_routes(ports, require_core_clients=False)

        self.assertEqual(len(routes), 8)
        self.assertIn(audio_stack.JackRoute("codec:capture_FL", "groovebox:in_L"), routes)
        self.assertIn(
            audio_stack.JackRoute(
                "groovebox:out_R",
                "GP106 High Definition Audio Controller Digital Stereo (HDMI):playback_FR",
            ),
            routes,
        )
        self.assertIn(audio_stack.JackRoute("surge-xt-2:output_FR", "groovebox:in_R"), routes)

    def test_discovers_physical_stereo_devices_and_saved_selection(self) -> None:
        details = audio_stack.parse_jack_port_info("""Tascam:capture_FL
 properties: output,physical,terminal,
 32 bit float mono audio
Tascam:capture_FR
 properties: output,physical,terminal,
 32 bit float mono audio
HDMI:playback_FL
 properties: input,physical,terminal,
 32 bit float mono audio
HDMI:playback_FR
 properties: input,physical,terminal,
 32 bit float mono audio
Midi:out
 properties: output,physical,terminal,
 8 bit raw midi
""")
        devices = audio_stack.discover_jack_devices(details)
        self.assertEqual(devices["inputs"][0].ports, ("Tascam:capture_FL", "Tascam:capture_FR"))
        self.assertEqual(devices["outputs"][0].ports, ("HDMI:playback_FL", "HDMI:playback_FR"))
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "devices.json"
            config.write_text(json.dumps({"inputPorts": list(devices["inputs"][0].ports), "outputPorts": list(devices["outputs"][0].ports)}))
            selected = audio_stack.resolve_device_selection(details, {"GROOVEBOX_JACK_DEVICE_CONFIG": str(config)})
        self.assertEqual(selected, (devices["inputs"][0].ports, devices["outputs"][0].ports))

    @mock.patch.object(audio_stack, "run_command")
    def test_existing_connection_is_success(self, run: mock.Mock) -> None:
        run.return_value = subprocess.CompletedProcess([], 1, "", "ports already connected")
        self.assertTrue(audio_stack.connect_route(audio_stack.JackRoute("a", "b")))

    @mock.patch.object(audio_stack, "disconnect_route", return_value=True)
    def test_clears_automatic_hardware_routes_before_routing(self, disconnect: mock.Mock) -> None:
        details = [
            audio_stack.JackPortInfo("Tascam:capture_FL", "audio", "output", True),
            audio_stack.JackPortInfo("HDMI:playback_FL", "audio", "input", True),
            audio_stack.JackPortInfo("sequencer8:out_000", "audio", "output"),
            audio_stack.JackPortInfo("surge-xt-1:out_000", "audio", "output"),
            audio_stack.JackPortInfo("recorder8:in_000", "audio", "input"),
            audio_stack.JackPortInfo("groovebox:in_L", "audio", "input"),
        ]
        audio_stack.clear_managed_routes(details)
        routes = {call.args[0] for call in disconnect.call_args_list}
        self.assertIn(audio_stack.JackRoute("Tascam:capture_FL", "recorder8:in_000"), routes)
        self.assertIn(audio_stack.JackRoute("sequencer8:out_000", "HDMI:playback_FL"), routes)
        self.assertIn(audio_stack.JackRoute("surge-xt-1:out_000", "groovebox:in_L"), routes)


class LaunchTests(unittest.TestCase):
    def test_surge_settings_force_jack_without_replacing_other_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_home = Path(directory)
            settings = config_home / "Surge XT.settings"
            settings.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<PROPERTIES>
  <VALUE name="windowX" val="42"/>
  <VALUE name="audioSetup" val=""/>
</PROPERTIES>
""",
                encoding="utf-8",
            )

            result = audio_stack.prepare_surge_jack_settings(config_home)

            self.assertEqual(result, settings)
            root = ET.parse(settings).getroot()
            self.assertEqual(root.find("./VALUE[@name='windowX']").get("val"), "42")
            device = root.find("./VALUE[@name='audioSetup']/DEVICESETUP")
            self.assertIsNotNone(device)
            self.assertEqual(device.get("deviceType"), "JACK")
            self.assertEqual(device.get("audioDeviceOutChans"), "11")

    def test_writes_pid_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "pids.json"
            process = mock.Mock(pid=1234)
            audio_stack.write_pid_manifest(target, [("recorder8", process)])
            self.assertEqual(json.loads(target.read_text())["processes"], [{"name": "recorder8", "pid": 1234}])

    @mock.patch.object(audio_stack, "client_specs", return_value=([], []))
    @mock.patch.object(audio_stack, "jack_is_running", return_value=True)
    def test_dry_run_completes_without_launching(self, _jack: mock.Mock, _specs: mock.Mock) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = audio_stack.main([
                "--dry-run",
                "--no-loading-screen",
                "--status-file", str(root / "status.json"),
                "--pid-file", str(root / "pids.json"),
                "--log-dir", str(root / "logs"),
            ])
            self.assertEqual(result, 0)
            self.assertTrue(json.loads((root / "status.json").read_text())["complete"])

    def test_skip_surge_keeps_core_clients_without_a_missing_dependency(self) -> None:
        fake = Path("/bin/true")
        with mock.patch.object(audio_stack, "bridge_executable", return_value=fake), mock.patch.object(
            audio_stack, "plugin_executable", return_value=fake
        ), mock.patch.object(audio_stack, "surge_executable") as discover_surge:
            specs, missing = audio_stack.client_specs({"GROOVEBOX_SKIP_SURGE": "1"})
        self.assertEqual([spec.name for spec in specs], ["groovebox", "recorder8", "sequencer8"])
        self.assertFalse(missing)
        discover_surge.assert_not_called()

    def test_client_specs_launch_two_distinct_surge_instances(self) -> None:
        fake = Path("/bin/true")
        with mock.patch.object(audio_stack, "bridge_executable", return_value=fake), mock.patch.object(
            audio_stack, "plugin_executable", return_value=fake
        ), mock.patch.object(
            audio_stack, "surge_executable", return_value=fake
        ):
            specs, missing = audio_stack.client_specs({})
        self.assertFalse(missing)
        self.assertEqual([spec.name for spec in specs], ["groovebox", "recorder8", "sequencer8", "surge-xt-1", "surge-xt-2"])
        self.assertEqual(specs[-2].node_name, "surge-xt-1")
        self.assertEqual(specs[-1].node_name, "surge-xt-2")
        self.assertEqual(dict(specs[-2].extra_environment)["GROOVEBOX_SURGE_OSC_PORT"], "17901")
        self.assertEqual(dict(specs[-1].extra_environment)["GROOVEBOX_SURGE_OSC_PORT"], "17902")
        self.assertEqual(dict(specs[-2].extra_environment)["GROOVEBOX_SURGE_OSC_OUT_PORT"], "17911")
        self.assertEqual(dict(specs[-1].extra_environment)["GROOVEBOX_SURGE_OSC_OUT_PORT"], "17912")
        self.assertNotEqual(
            dict(specs[-2].extra_environment)["HOME"],
            dict(specs[-1].extra_environment)["HOME"],
        )
        self.assertEqual(dict(specs[1].extra_environment)["HOME"], str(audio_stack.REPO_ROOT / "data/run/recorder8"))
        self.assertEqual(dict(specs[2].extra_environment)["HOME"], str(audio_stack.REPO_ROOT / "data/run/sequencer8"))
        self.assertEqual(
            dict(specs[1].extra_environment)["RECORDER8_STATE_FILE"],
            str(audio_stack.REPO_ROOT / "data/run/recorder8/state.json"),
        )
        self.assertNotIn("RECORDER8_STATE_FILE", dict(specs[2].extra_environment))

    def test_recorder_telemetry_path_can_be_overridden_without_changing_the_plugin(self) -> None:
        fake = Path("/bin/true")
        with mock.patch.object(audio_stack, "bridge_executable", return_value=fake), mock.patch.object(
            audio_stack, "plugin_executable", return_value=fake
        ), mock.patch.object(audio_stack, "surge_executable", return_value=fake):
            specs, _ = audio_stack.client_specs({"GROOVEBOX_RECORDER8_STATE_FILE": "/runtime/recorder.json"})

        self.assertEqual(dict(specs[1].extra_environment)["RECORDER8_STATE_FILE"], "/runtime/recorder.json")

    def test_workspace_root_plugin_binaries_are_discovered(self) -> None:
        workspace_binary = audio_stack.REPO_ROOT.parents[1] / "recorder8"
        with mock.patch.object(audio_stack, "first_executable", return_value=workspace_binary) as first:
            self.assertEqual(audio_stack.plugin_executable("recorder8", {}), workspace_binary)
        self.assertIn(workspace_binary, first.call_args.args[0])

    @mock.patch.object(audio_stack, "executable_runtime_error", return_value="GLIBC_2.43 not found")
    def test_incompatible_plugins_are_reported_without_launching(self, _runtime_error: mock.Mock) -> None:
        fake = Path("/bin/true")
        with mock.patch.object(audio_stack, "bridge_executable", return_value=fake), mock.patch.object(
            audio_stack, "plugin_executable", return_value=fake
        ), mock.patch.object(audio_stack, "surge_executable", return_value=fake):
            specs, missing = audio_stack.client_specs({})

        self.assertEqual([spec.name for spec in specs], ["groovebox", "surge-xt-1", "surge-xt-2"])
        self.assertEqual(missing, [
            "recorder8 (GLIBC_2.43 not found)",
            "sequencer8 (GLIBC_2.43 not found)",
        ])

    def test_surge_runtime_homes_follow_the_configured_runtime_root(self) -> None:
        fake = Path("/bin/true")
        with mock.patch.object(audio_stack, "bridge_executable", return_value=fake), mock.patch.object(
            audio_stack, "plugin_executable", return_value=fake
        ), mock.patch.object(audio_stack, "surge_executable", return_value=fake):
            specs, _ = audio_stack.client_specs({"GROOVEBOX_RUNTIME_DIR": "/runtime/groovebox"})

        self.assertEqual(dict(specs[-2].extra_environment)["HOME"], "/runtime/groovebox/surge-xt-1")
        self.assertEqual(dict(specs[-1].extra_environment)["HOME"], "/runtime/groovebox/surge-xt-2")

    def test_gui_audio_clients_use_an_invisible_display_by_default(self) -> None:
        spec = audio_stack.ClientSpec("recorder8", Path("/bin/true"), headless=True)
        self.assertEqual(
            spec.command,
            ["xvfb-run", "--auto-servernum", "--server-args=-screen 0 1280x720x24", "/bin/true"],
        )

    def test_headless_toggle_can_be_disabled_for_plugin_debugging(self) -> None:
        spec = audio_stack.ClientSpec("recorder8", Path("/bin/true"), headless=True)
        with mock.patch.object(audio_stack, "HEADLESS_SUBPROGRAMS", False):
            self.assertEqual(spec.command, ["/bin/true"])


if __name__ == "__main__":
    unittest.main()
