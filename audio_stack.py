#!/usr/bin/env python3
"""Launch Groovebox audio clients and establish the JACK connection graph."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Iterable, Mapping, Sequence
import xml.etree.ElementTree as ET
from data_paths import data_root, prepare_data_root


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_STATUS_FILE = data_root() / "state/audio-stack.json"
DEFAULT_PID_FILE = data_root() / "run/audio-stack.json"
DEFAULT_LOG_DIR = data_root() / "logs/audio"
DEFAULT_DEVICE_CONFIG_FILE = data_root() / "state/jack-devices.json"

# Keep JUCE standalone clients off the desktop when Groovebox starts them.
# Set to False temporarily when debugging a plug-in's native editor.
HEADLESS_SUBPROGRAMS = True


class AudioStackError(RuntimeError):
    """Raised when a required audio-stack stage cannot be completed."""


@dataclass(frozen=True)
class ClientSpec:
    name: str
    executable: Path
    arguments: tuple[str, ...] = ()
    node_name: str | None = None
    extra_environment: tuple[tuple[str, str], ...] = ()
    headless: bool = False

    @property
    def command(self) -> list[str]:
        command = [str(self.executable), *self.arguments]
        if HEADLESS_SUBPROGRAMS and self.headless:
            # JUCE standalone apps have no portable no-GUI flag.  xvfb-run gives
            # each app an invisible display without affecting its JACK client.
            return ["xvfb-run", "--auto-servernum", "--server-args=-screen 0 1280x720x24", *command]
        return command


@dataclass(frozen=True)
class JackRoute:
    source: str
    destination: str


@dataclass(frozen=True)
class JackPortInfo:
    name: str
    media_type: str
    direction: str
    physical: bool = False


@dataclass(frozen=True)
class JackDevice:
    id: str
    name: str
    ports: tuple[str, str]


class StatusReporter:
    """Persist launch state and optionally paint a tiny Tk loading window."""

    def __init__(self, status_file: Path, show_window: bool = True) -> None:
        self.status_file = status_file
        self.window = None
        self.label = None
        if show_window and os.environ.get("DISPLAY"):
            try:
                import tkinter as tk

                self.window = tk.Tk()
                self.window.title("Groovebox")
                self.window.geometry("620x180")
                self.window.configure(bg="#111827")
                self.label = tk.Label(
                    self.window,
                    text="Starting Groovebox…",
                    font=("sans", 20, "bold"),
                    bg="#111827",
                    fg="#f9fafb",
                    padx=28,
                    pady=52,
                )
                self.label.pack(fill="both", expand=True)
                self.window.update()
            except Exception:
                self.window = None
                self.label = None

    def update(self, stage: str, detail: str, *, complete: bool = False, error: bool = False) -> None:
        payload = {
            "stage": stage,
            "detail": detail,
            "complete": complete,
            "error": error,
            "updatedAt": time.time(),
        }
        self.status_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.status_file.with_suffix(self.status_file.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.status_file)
        print(f"[{stage}] {detail}", flush=True)
        if self.window is not None and self.label is not None:
            try:
                self.label.configure(text=f"{stage}\n{detail}")
                self.window.update()
            except Exception:
                self.close()

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
        self.window = None
        self.label = None


def run_command(command: Sequence[str], *, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def prepare_surge_jack_settings(config_home: Path) -> Path:
    """Pin a Groovebox Surge instance to JACK without replacing other settings.

    JUCE otherwise selects the first usable default device.  Once a desktop
    PulseAudio session is present, that can be the Pulse ALSA device even while
    the system-managed JACK server is running, leaving Surge alive but absent
    from the Groovebox JACK graph.
    """
    config_home.mkdir(parents=True, exist_ok=True)
    settings_file = config_home / "Surge XT.settings"
    if settings_file.exists():
        try:
            tree = ET.parse(settings_file)
        except (OSError, ET.ParseError) as exc:
            raise AudioStackError(f"Cannot read Surge XT settings at {settings_file}: {exc}") from exc
        root = tree.getroot()
        if root.tag != "PROPERTIES":
            raise AudioStackError(f"Unexpected Surge XT settings format at {settings_file}")
    else:
        root = ET.Element("PROPERTIES")
        tree = ET.ElementTree(root)

    audio_values = [
        value for value in root.findall("VALUE")
        if value.get("name") == "audioSetup"
    ]
    if audio_values:
        audio_value = audio_values[0]
        for duplicate in audio_values[1:]:
            root.remove(duplicate)
    else:
        audio_value = ET.SubElement(root, "VALUE", {"name": "audioSetup"})
    audio_value.attrib.pop("val", None)
    for child in list(audio_value):
        audio_value.remove(child)
    ET.SubElement(audio_value, "DEVICESETUP", {
        "deviceType": "JACK",
        "audioInputDeviceName": "groovebox",
        "audioOutputDeviceName": "groovebox",
        "audioDeviceInChans": "0",
        "audioDeviceOutChans": "11",
    })

    ET.indent(tree, space="  ")
    temporary = settings_file.with_suffix(settings_file.suffix + ".tmp")
    tree.write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(settings_file)
    return settings_file


def jack_is_running() -> bool:
    if shutil.which("jack_lsp") is None:
        return False
    try:
        result = run_command(["jack_lsp"], timeout=1.5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


_ALSA_DEVICE = re.compile(r"^card\s+(?P<index>\d+):\s+(?P<card>\S+).*device\s+(?P<device>\d+):\s+(?P<label>.+?)\s*\[")


def parse_alsa_devices(text: str) -> list[tuple[str, int, str]]:
    """Return `(card name, device number, label)` rows from aplay/arecord output."""
    devices: list[tuple[str, int, str]] = []
    for line in text.splitlines():
        match = _ALSA_DEVICE.match(line.strip())
        if match:
            devices.append((match.group("card"), int(match.group("device")), match.group("label").strip()))
    return devices


def discover_alsa_device(tool: str, hints: Sequence[str]) -> str | None:
    if shutil.which(tool) is None:
        return None
    try:
        result = run_command([tool, "-l"], timeout=2.0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lowered_hints = tuple(value.lower() for value in hints)
    devices = parse_alsa_devices(result.stdout)
    for card, device, label in devices:
        haystack = f"{card} {label}".lower()
        if all(hint in haystack for hint in lowered_hints):
            return f"hw:{card},{device}"
    return None


def jackd_command(environment: Mapping[str, str] | None = None) -> list[str]:
    env = environment or os.environ
    sample_rate = env.get("GROOVEBOX_SAMPLE_RATE", "48000")
    period = env.get("GROOVEBOX_JACK_PERIOD", "256")
    periods = env.get("GROOVEBOX_JACK_PERIODS", "2")
    capture = env.get("GROOVEBOX_CAPTURE_DEVICE", "").strip()
    playback = env.get("GROOVEBOX_PLAYBACK_DEVICE", "").strip()
    if not capture:
        capture = discover_alsa_device("arecord", ("generic", "analog")) or "hw:Generic,0"
    if not playback:
        playback = discover_alsa_device("aplay", ("nvidia", "sony tv"))
        if not playback:
            playback = discover_alsa_device("aplay", ("nvidia",)) or "hw:NVidia,3"
    return [
        "jackd", "-R", "-d", "alsa", "-r", sample_rate, "-p", period, "-n", periods,
        "-C", capture, "-P", playback,
    ]


def launch_detached(
    spec: ClientSpec,
    log_dir: Path,
    *,
    environment: Mapping[str, str] | None = None,
) -> subprocess.Popen[bytes]:
    if HEADLESS_SUBPROGRAMS and spec.headless and shutil.which("xvfb-run") is None:
        raise AudioStackError(
            "HEADLESS_SUBPROGRAMS requires xvfb-run (install the xvfb package, "
            "or set HEADLESS_SUBPROGRAMS = False in audio_stack.py)"
        )
    child_environment = dict(environment or os.environ)
    if spec.node_name:
        child_environment["PIPEWIRE_PROPS"] = (
            f"{{ node.name = {spec.node_name} node.description = \"{spec.node_name}\" }}"
        )
    child_environment.update(spec.extra_environment)
    for variable in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        configured = dict(spec.extra_environment).get(variable, "")
        if configured:
            Path(configured).mkdir(parents=True, exist_ok=True)
    if spec.name in {"surge-xt-1", "surge-xt-2"}:
        prepare_surge_jack_settings(Path(child_environment["XDG_CONFIG_HOME"]))
    log_dir.mkdir(parents=True, exist_ok=True)
    log = (log_dir / f"{spec.name}.log").open("ab", buffering=0)
    try:
        return subprocess.Popen(
            spec.command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=child_environment,
            start_new_session=True,
        )
    finally:
        log.close()


def first_executable(candidates: Iterable[Path | str]) -> Path | None:
    for candidate in candidates:
        value = Path(candidate).expanduser()
        if value.is_absolute() or value.parent != Path("."):
            if value.is_file() and os.access(value, os.X_OK):
                return value.resolve()
        else:
            resolved = shutil.which(str(value))
            if resolved:
                return Path(resolved).resolve()
    return None


def plugin_executable(name: str, environment: Mapping[str, str] | None = None) -> Path | None:
    env = environment or os.environ
    override = env.get(f"GROOVEBOX_{name.upper()}_BIN", "").strip()
    plugin_root = REPO_ROOT / "plugins" / name
    candidates: list[Path | str] = []
    if override:
        candidates.append(override)
    for build_name in ("build-native", "build-x86_64", "build-arm64", "build"):
        for configuration in ("Release", "RelWithDebInfo", "Debug"):
            candidates.append(plugin_root / build_name / f"{name}_artefacts" / configuration / "Standalone" / name)
    # Prototype bundles may place prebuilt ARM64 standalone clients beside the
    # top-level `src` directory rather than inside the plug-in build trees.
    # Prefer architecture-specific build trees when they exist, preserving the
    # same checkout's x86 development workflow.
    candidates.append(REPO_ROOT.parents[1] / name)
    candidates.append(name)
    return first_executable(candidates)


def executable_runtime_error(executable: Path) -> str | None:
    """Return a concise loader error for a dynamically incompatible binary."""
    if shutil.which("ldd") is None:
        return None
    try:
        result = run_command(["ldd", str(executable)], timeout=3.0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = "\n".join((result.stdout, result.stderr))
    for line in output.splitlines():
        detail = line.strip()
        if "version `" in detail and "not found" in detail:
            return detail
        if "=> not found" in detail:
            return detail
    return None


def bridge_executable(environment: Mapping[str, str] | None = None) -> Path | None:
    env = environment or os.environ
    override = env.get("GROOVEBOX_JACK_BRIDGE_BIN", "").strip()
    candidates: list[Path | str] = []
    if override:
        candidates.append(override)
    for build_name in ("build-native", "build-x86_64", "build-arm64", "build-aarch64"):
        candidates.append(REPO_ROOT / "native/groovebox_jack" / build_name / "groovebox-jack")
    candidates.append("groovebox-jack")
    return first_executable(candidates)


def surge_executable(environment: Mapping[str, str] | None = None) -> Path | None:
    env = environment or os.environ
    override = env.get("GROOVEBOX_SURGE_XT_BIN", "").strip()
    surge_root = REPO_ROOT / "third_party/surge-xt"
    candidates: list[Path | str] = []
    if override:
        candidates.append(override)
    candidates.extend(
        [
            surge_root / "build/src/surge-xt/surge-xt_artefacts/Release/Standalone/Surge XT",
            surge_root / "build/src/surge-xt/surge-xt_artefacts/Debug/Standalone/Surge XT",
            surge_root / "build/surge-xt_artefacts/Release/Standalone/Surge XT",
            surge_root / "build/surge-xt_artefacts/Debug/Standalone/Surge XT",
            surge_root / "build/products/Surge XT",
            surge_root / "build/Surge XT",
            "surge-xt",
            "Surge XT",
        ]
    )
    return first_executable(candidates)


def client_specs(environment: Mapping[str, str] | None = None) -> tuple[list[ClientSpec], list[str]]:
    env = environment or os.environ
    specs: list[ClientSpec] = []
    missing: list[str] = []
    runtime_root = Path(env.get("GROOVEBOX_RUNTIME_DIR", str(data_root(env) / "run"))).expanduser()
    bridge = bridge_executable(env)
    if bridge is None:
        missing.append("groovebox JACK bridge")
    else:
        specs.append(ClientSpec("groovebox", bridge))
    for name in ("recorder8", "sequencer8"):
        executable = plugin_executable(name, env)
        if executable is None:
            missing.append(name)
        else:
            runtime_error = executable_runtime_error(executable)
            if runtime_error:
                missing.append(f"{name} ({runtime_error})")
                continue
            home = runtime_root / name
            plugin_environment = [
                ("HOME", str(home)),
                ("XDG_CONFIG_HOME", str(home / ".config")),
                ("XDG_CACHE_HOME", str(home / ".cache")),
                ("XDG_STATE_HOME", str(home / ".local/state")),
            ]
            if name == "recorder8":
                state_file = env.get("GROOVEBOX_RECORDER8_STATE_FILE", "").strip()
                plugin_environment.append(("RECORDER8_STATE_FILE", state_file or str(home / "state.json")))
            specs.append(ClientSpec(
                name,
                executable,
                node_name=name,
                extra_environment=tuple(plugin_environment),
                headless=True,
            ))
    if env.get("GROOVEBOX_SKIP_SURGE", "0") == "1":
        return specs, missing
    surge = surge_executable(env)
    if surge is None:
        missing.append("Surge XT")
    else:
        arguments = tuple(shlex.split(env.get("GROOVEBOX_SURGE_XT_ARGS", "")))
        def surge_environment(name: str, osc_port: str, osc_out_port: str) -> tuple[tuple[str, str], ...]:
            home = runtime_root / name
            return (
                ("HOME", str(home)),
                ("XDG_CONFIG_HOME", str(home / ".config")),
                ("XDG_CACHE_HOME", str(home / ".cache")),
                ("XDG_STATE_HOME", str(home / ".local/state")),
                ("GROOVEBOX_SURGE_OSC_PORT", osc_port),
                ("GROOVEBOX_SURGE_OSC_OUT_PORT", osc_out_port),
            )

        specs.extend(
            [
                ClientSpec(
                    "surge-xt-1", surge, arguments, "surge-xt-1",
                    surge_environment("surge-xt-1", "17901", "17911"), headless=True,
                ),
                ClientSpec(
                    "surge-xt-2", surge, arguments, "surge-xt-2",
                    surge_environment("surge-xt-2", "17902", "17912"), headless=True,
                ),
            ]
        )
    return specs, missing


def list_jack_ports() -> list[str]:
    if shutil.which("jack_lsp") is None:
        raise AudioStackError("jack_lsp is not installed")
    result = run_command(["jack_lsp"], timeout=3.0)
    if result.returncode != 0:
        raise AudioStackError(result.stderr.strip() or "JACK ports are unavailable")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def parse_jack_port_info(text: str) -> list[JackPortInfo]:
    entries: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not line[:1].isspace():
            current = {"name": stripped, "media_type": "unknown", "direction": "unknown", "physical": False}
            entries.append(current)
        elif current is not None and stripped.startswith("properties:"):
            properties = {value.strip() for value in stripped.removeprefix("properties:").split(",") if value.strip()}
            current["direction"] = "output" if "output" in properties else "input" if "input" in properties else "unknown"
            current["physical"] = "physical" in properties
        elif current is not None:
            lowered = stripped.lower()
            if "midi" in lowered:
                current["media_type"] = "midi"
            elif "audio" in lowered:
                current["media_type"] = "audio"
    return [JackPortInfo(**entry) for entry in entries]  # type: ignore[arg-type]


def list_jack_port_info() -> list[JackPortInfo]:
    if shutil.which("jack_lsp") is None:
        raise AudioStackError("jack_lsp is not installed")
    result = run_command(["jack_lsp", "-tp"], timeout=3.0)
    if result.returncode != 0:
        raise AudioStackError(result.stderr.strip() or "JACK ports are unavailable")
    return parse_jack_port_info(result.stdout)


def _named_stereo_pair(names: Sequence[str]) -> tuple[str, str] | None:
    if len(names) < 2:
        return None

    def side_score(name: str, left: bool) -> tuple[int, str]:
        lowered = name.lower()
        hints = ("_fl", ":fl", "left", "_l", "_1", "_000") if left else ("_fr", ":fr", "right", "_r", "_2", "_001")
        return (0 if any(lowered.endswith(hint) or hint in lowered for hint in hints) else 1, lowered)

    left = sorted(names, key=lambda name: side_score(name, True))[0]
    right = sorted((name for name in names if name != left), key=lambda name: side_score(name, False))[0]
    return left, right


def discover_jack_devices(port_info: Sequence[JackPortInfo]) -> dict[str, list[JackDevice]]:
    devices: dict[str, list[JackDevice]] = {"inputs": [], "outputs": []}
    for direction, key in (("output", "inputs"), ("input", "outputs")):
        groups: dict[str, list[str]] = {}
        for port in port_info:
            if not port.physical or port.media_type != "audio" or port.direction != direction:
                continue
            client_name = port.name.rsplit(":", 1)[0]
            groups.setdefault(client_name, []).append(port.name)
        for client_name, names in groups.items():
            pair = _named_stereo_pair(names)
            if pair is not None:
                devices[key].append(JackDevice(client_name, client_name, pair))
    return devices


def load_device_config(path: Path = DEFAULT_DEVICE_CONFIG_FILE) -> dict[str, tuple[str, str]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    result: dict[str, tuple[str, str]] = {}
    for key in ("inputPorts", "outputPorts"):
        value = payload.get(key)
        if isinstance(value, list) and len(value) == 2 and all(isinstance(port, str) for port in value):
            result[key] = (value[0], value[1])
    return result


def resolve_device_selection(
    port_info: Sequence[JackPortInfo], environment: Mapping[str, str] | None = None,
) -> tuple[tuple[str, str] | None, tuple[str, str] | None]:
    env = environment or os.environ
    available = {port.name for port in port_info}
    config_path = Path(env.get("GROOVEBOX_JACK_DEVICE_CONFIG", str(DEFAULT_DEVICE_CONFIG_FILE)))
    saved = load_device_config(config_path)
    devices = discover_jack_devices(port_info)

    def select(override_name: str, saved_name: str, candidates: Sequence[JackDevice]) -> tuple[str, str] | None:
        override = parse_port_override(env.get(override_name, ""))
        if override is not None:
            return override
        stored = saved.get(saved_name)
        if stored is not None and all(port in available for port in stored):
            return stored
        return candidates[0].ports if candidates else None

    return (
        select("GROOVEBOX_CAPTURE_PORTS", "inputPorts", devices["inputs"]),
        select("GROOVEBOX_OUTPUT_PORTS", "outputPorts", devices["outputs"]),
    )


def _stereo_pair(ports: Sequence[str], client_hints: Sequence[str], direction_hints: Sequence[str]) -> tuple[str, str] | None:
    matches = [
        port for port in ports
        if any(client.lower() in port.lower() for client in client_hints)
        and any(direction.lower() in port.lower() for direction in direction_hints)
    ]
    if len(matches) < 2:
        return None

    def side_score(port: str, left: bool) -> tuple[int, str]:
        lowered = port.lower()
        hints = ("_fl", ":fl", "left", "_1", "_000") if left else ("_fr", ":fr", "right", "_2", "_001")
        return (0 if any(hint in lowered for hint in hints) else 1, lowered)

    left = sorted(matches, key=lambda port: side_score(port, True))[0]
    remaining = [port for port in matches if port != left]
    right = sorted(remaining, key=lambda port: side_score(port, False))[0]
    return left, right


def _client_name(port: str) -> str:
    return port.split(":", 1)[0]


def _plugin_stereo_pair(ports: Sequence[str], client: str, direction_hints: Sequence[str]) -> tuple[str, str] | None:
    """Return a stereo pair only when both ports belong to one exact client.

    PipeWire-JACK adds a numeric suffix when an unrelated/stale client has the
    same display name. Matching on a substring can otherwise connect a live
    recorder input to another recorder instance's output.
    """
    candidates = [port for port in ports if _client_name(port) == client]
    pair = _stereo_pair(candidates, (client,), direction_hints)
    if pair is not None:
        return pair

    # JUCE on native JACK2 opens a capture and playback client separately, for
    # example recorder8.C.<pid>.<id> and recorder8.P.<pid>.<id>. Only accept
    # this exact pattern: looser substring matching can join ports belonging to
    # different or stale application instances.
    wants_input = any(value.lower() in {"input", ":in", "in_"} for value in direction_hints)
    role = "C" if wants_input else "P"
    native_client = re.compile(rf"^{re.escape(client)}\.{role}\.\d+\.\d+$", re.IGNORECASE)
    seen: list[str] = []
    for port in ports:
        port_client = _client_name(port)
        if native_client.fullmatch(port_client) and port_client not in seen:
            seen.append(port_client)
    for port_client in seen:
        pair = _stereo_pair(
            [port for port in ports if _client_name(port) == port_client],
            (port_client,),
            direction_hints,
        )
        if pair is not None:
            return pair
    return None


def surge_output_pairs(ports: Sequence[str]) -> list[tuple[str, str]]:
    """Return Surge stereo outputs for PipeWire names and JUCE's JACK2 names.

    PIPEWIRE_PROPS gives the instances stable names under PipeWire-JACK. Native
    JACK2 ignores that property and JUCE opens per-direction clients such as
    ``surge-xt.P.<pid>.<id>``. Preserve JACK's client order so the two output
    clients continue to correspond to the launcher's instance order.
    """
    clients: list[str] = []
    for port in ports:
        client = _client_name(port)
        if "surge" in client.lower() and client not in clients:
            clients.append(client)
    pairs: list[tuple[str, str]] = []
    for client in clients:
        pair = _plugin_stereo_pair(ports, client, ("output", ":out", "out_"))
        if pair is not None:
            pairs.append(pair)
    return pairs


def parse_port_override(value: str) -> tuple[str, str] | None:
    ports = tuple(part.strip() for part in value.split(",") if part.strip())
    return (ports[0], ports[1]) if len(ports) == 2 else None


def _first_port(ports: Sequence[str], client_hint: str, directions: Sequence[str], *, midi: bool = False) -> str | None:
    for port in ports:
        lowered = port.lower()
        if client_hint.lower() not in lowered:
            continue
        if midi and "midi" not in lowered:
            continue
        if any(direction.lower() in lowered for direction in directions):
            return port
    return None


def desired_routes(
    ports: Sequence[str],
    environment: Mapping[str, str] | None = None,
    port_info: Sequence[JackPortInfo] | None = None,
    *,
    require_core_clients: bool = True,
) -> list[JackRoute]:
    env = environment or os.environ
    if port_info is not None:
        capture, output = resolve_device_selection(port_info, env)
    else:
        capture = parse_port_override(env.get("GROOVEBOX_CAPTURE_PORTS", ""))
        output = parse_port_override(env.get("GROOVEBOX_OUTPUT_PORTS", ""))
        if capture is None:
            capture = _stereo_pair(ports, ("system", "codec", "generic", "alc887", "us-1x2"), ("capture", "source", "output"))
        if output is None:
            output_hint = env.get("GROOVEBOX_OUTPUT_HINT", "")
            hints = (output_hint,) if output_hint else ("playback", "system")
            output = _stereo_pair(ports, hints, ("playback", "sink", "input"))
    if output is None:
        raise AudioStackError("No stereo JACK output device is available; select one from the Groovebox audio panel")
    if capture is None:
        raise AudioStackError("No stereo JACK input device is available; select one from the Groovebox audio panel")

    routes: list[JackRoute] = []
    port_names = set(ports)
    groovebox_input = ("groovebox:in_L", "groovebox:in_R") if {"groovebox:in_L", "groovebox:in_R"} <= port_names else None
    groovebox_output = ("groovebox:out_L", "groovebox:out_R") if {"groovebox:out_L", "groovebox:out_R"} <= port_names else None
    if groovebox_input is None or groovebox_output is None:
        raise AudioStackError("The groovebox JACK bridge is not ready")
    recorder_input = _plugin_stereo_pair(ports, "recorder8", ("input", ":in", "in_"))
    recorder_output = _plugin_stereo_pair(ports, "recorder8", ("output", ":out", "out_"))
    sequencer_output = _plugin_stereo_pair(ports, "sequencer8", ("output", ":out", "out_"))
    if require_core_clients and (recorder_input is None or recorder_output is None):
        raise AudioStackError("recorder8 stereo JACK ports are not ready")
    if require_core_clients and sequencer_output is None:
        raise AudioStackError("sequencer8 stereo JACK ports are not ready")

    routes.extend(JackRoute(capture[index], groovebox_input[index]) for index in range(2))
    if sequencer_output is not None:
        routes.extend(JackRoute(sequencer_output[index], groovebox_input[index]) for index in range(2))
    sequencer_midi_output = _first_port(ports, "sequencer8", ("output", "out"), midi=True)
    available_surge_outputs = surge_output_pairs(ports)
    for index, surge_name in enumerate(("surge-xt-1", "surge-xt-2")):
        surge_output = _plugin_stereo_pair(ports, surge_name, ("output", ":out", "out_"))
        if surge_output is None and index < len(available_surge_outputs):
            surge_output = available_surge_outputs[index]
        if surge_output:
            routes.extend(JackRoute(surge_output[index], groovebox_input[index]) for index in range(2))
        surge_midi_input = _first_port(ports, surge_name, ("input", "in"), midi=True)
        if sequencer_midi_output and surge_midi_input:
            routes.append(JackRoute(sequencer_midi_output, surge_midi_input))
    if recorder_input is not None:
        routes.extend(JackRoute(groovebox_output[index], recorder_input[index]) for index in range(2))
    routes.extend(JackRoute(groovebox_output[index], output[index]) for index in range(2))
    if recorder_output is not None:
        routes.extend(JackRoute(recorder_output[index], output[index]) for index in range(2))
    groovebox_midi_output = "groovebox:out_M" if "groovebox:out_M" in port_names else None
    sequencer_midi_input = _first_port(ports, "sequencer8", ("input", "in"), midi=True)
    if groovebox_midi_output and sequencer_midi_input:
        routes.append(JackRoute(groovebox_midi_output, sequencer_midi_input))
    return routes


def connect_route(route: JackRoute) -> bool:
    result = run_command(["jack_connect", route.source, route.destination], timeout=3.0)
    combined = f"{result.stdout}\n{result.stderr}".lower()
    return result.returncode == 0 or "already" in combined or "exists" in combined


def disconnect_route(route: JackRoute) -> bool:
    result = run_command(["jack_disconnect", route.source, route.destination], timeout=3.0)
    combined = f"{result.stdout}\n{result.stderr}".lower()
    return result.returncode == 0 or "not connected" in combined or "cannot disconnect" in combined


def clear_managed_routes(port_info: Sequence[JackPortInfo]) -> None:
    """Remove JUCE's automatic hardware links before applying our explicit graph."""
    physical_sources = [
        port.name for port in port_info
        if port.physical and port.media_type == "audio" and port.direction == "output"
    ]
    physical_destinations = [
        port.name for port in port_info
        if port.physical and port.media_type == "audio" and port.direction == "input"
    ]
    managed_outputs = [
        port.name for port in port_info
        if port.media_type == "audio" and port.direction == "output"
        and any(name in port.name.lower() for name in ("groovebox:", "recorder8", "sequencer8", "surge"))
    ]
    managed_inputs = [
        port.name for port in port_info
        if port.media_type == "audio" and port.direction == "input"
        and any(name in port.name.lower() for name in ("groovebox:", "recorder8", "surge"))
    ]
    for source in physical_sources:
        for destination in managed_inputs:
            disconnect_route(JackRoute(source, destination))
    for source in managed_outputs:
        for destination in (*physical_destinations, *managed_inputs):
            disconnect_route(JackRoute(source, destination))


def route_audio(
    environment: Mapping[str, str] | None = None,
    *,
    timeout: float = 12.0,
    minimum_routes: int = 6,
    require_core_clients: bool = True,
) -> list[JackRoute]:
    deadline = time.monotonic() + timeout
    last_error = "waiting for JACK client ports"
    graph_cleared = False
    while time.monotonic() < deadline:
        try:
            port_info = list_jack_port_info()
            ports = [port.name for port in port_info]
            routes = desired_routes(
                ports,
                environment,
                port_info,
                require_core_clients=require_core_clients,
            )
            if len(routes) >= minimum_routes:
                if not graph_cleared:
                    clear_managed_routes(port_info)
                    graph_cleared = True
                if all(connect_route(route) for route in routes):
                    return routes
            last_error = "required recorder/sequencer/output ports are not all ready"
        except AudioStackError as exc:
            last_error = str(exc)
        time.sleep(0.2)
    raise AudioStackError(last_error)


def wait_for_jack(timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if jack_is_running():
            return True
        time.sleep(0.2)
    return False


def write_pid_manifest(pid_file: Path, processes: Sequence[tuple[str, subprocess.Popen[bytes]]]) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {"processes": [{"name": name, "pid": process.pid} for name, process in processes]}
    temporary = pid_file.with_suffix(pid_file.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(pid_file)


def launch_stack(args: argparse.Namespace) -> int:
    reporter = StatusReporter(args.status_file, show_window=not args.no_loading_screen and not args.dry_run)
    processes: list[tuple[str, subprocess.Popen[bytes]]] = []
    try:
        reporter.update("Audio server", "Checking JACK/PipeWire-JACK…")
        if not jack_is_running() and not args.skip_jack:
            if shutil.which("jackd") is None:
                raise AudioStackError("JACK is not running and jackd is not installed")
            command = jackd_command()
            if args.dry_run:
                print(shlex.join(command))
            else:
                jack = launch_detached(ClientSpec("jackd", Path(command[0]), tuple(command[1:])), args.log_dir)
                processes.append(("jackd", jack))
                if not wait_for_jack():
                    raise AudioStackError(f"JACK failed to start; see {args.log_dir / 'jackd.log'}")
        elif not jack_is_running() and args.skip_jack:
            reporter.update("Audio server", "JACK check skipped by configuration.")
        else:
            reporter.update("Audio server", "JACK is ready at 48 kHz.")

        specs, missing = client_specs()
        if missing and args.strict:
            raise AudioStackError("Missing audio executables: " + ", ".join(missing))
        if missing:
            reporter.update("Audio clients", "Unavailable (continuing): " + ", ".join(missing))
        for spec in specs:
            reporter.update("Audio clients", f"Starting {spec.name}…")
            if args.dry_run:
                print(shlex.join(spec.command))
                continue
            process = launch_detached(spec, args.log_dir)
            processes.append((spec.name, process))

        if not args.dry_run:
            time.sleep(0.4)
            early_failures = [name for name, process in processes if process.poll() is not None]
            if early_failures:
                raise AudioStackError("Audio clients exited during startup: " + ", ".join(early_failures))
            write_pid_manifest(args.pid_file, processes)

        launched_names = {spec.name for spec in specs}
        core_clients_ready = {"groovebox", "recorder8", "sequencer8"}.issubset(launched_names)
        if specs and not args.skip_routing and not args.dry_run:
            reporter.update("JACK graph", "Connecting the selected devices through Groovebox…")
            expected_routes = 4
            expected_routes += 4 if "recorder8" in launched_names else 0
            expected_routes += 2 if "sequencer8" in launched_names else 0
            expected_routes += 2 * sum(name in launched_names for name in ("surge-xt-1", "surge-xt-2"))
            try:
                routes = route_audio(
                    timeout=args.route_timeout,
                    minimum_routes=expected_routes,
                    require_core_clients=core_clients_ready,
                )
                reporter.update("JACK graph", f"Connected {len(routes)} audio routes.")
            except AudioStackError:
                if args.strict:
                    raise
                reporter.update("JACK graph", "Routing is incomplete; continuing in development mode.")
        elif args.skip_routing:
            reporter.update("JACK graph", "Routing skipped by configuration.")

        reporter.update("Ready", "Groovebox audio stack is running.", complete=True)
        return 0
    except (AudioStackError, OSError, subprocess.SubprocessError) as exc:
        reporter.update("Startup failed", str(exc), complete=True, error=True)
        if processes:
            write_pid_manifest(args.pid_file, processes)
        return 1
    finally:
        reporter.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status-file", type=Path, default=DEFAULT_STATUS_FILE)
    parser.add_argument("--pid-file", type=Path, default=DEFAULT_PID_FILE)
    parser.add_argument("--log-dir", type=Path, default=DEFAULT_LOG_DIR)
    parser.add_argument("--route-timeout", type=float, default=12.0)
    parser.add_argument("--strict", action="store_true", help="Fail if any plug-in or Surge XT is unavailable")
    parser.add_argument("--skip-jack", action="store_true")
    parser.add_argument("--skip-routing", action="store_true")
    parser.add_argument("--no-loading-screen", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.dry_run:
        prepare_data_root(data_root())
    return launch_stack(args)


if __name__ == "__main__":
    sys.exit(main())
