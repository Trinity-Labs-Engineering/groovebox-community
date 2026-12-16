"""Per-instance Surge XT patch and parameter control over OSC."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import struct
import threading
import time
from typing import Any, Mapping

from .osc import PluginBridge


class SurgeControlError(ValueError):
    """Raised when a Surge instance or control address is invalid."""


def decode_message(packet: bytes) -> tuple[str, list[Any]] | None:
    """Decode the OSC scalar types emitted by Surge XT."""

    def string_at(offset: int) -> tuple[str, int]:
        end = packet.find(b"\0", offset)
        if end < 0:
            raise ValueError
        return packet[offset:end].decode("utf-8"), (end + 4) & ~3

    try:
        address, offset = string_at(0)
        tags, offset = string_at(offset)
        if not address.startswith("/") or not tags.startswith(","):
            return None
        values: list[Any] = []
        for tag in tags[1:]:
            if tag == "f":
                values.append(struct.unpack_from(">f", packet, offset)[0]); offset += 4
            elif tag == "i":
                values.append(struct.unpack_from(">i", packet, offset)[0]); offset += 4
            elif tag == "s":
                value, offset = string_at(offset); values.append(value)
            elif tag == "T":
                values.append(True)
            elif tag == "F":
                values.append(False)
            else:
                return None
        return address, values
    except (UnicodeDecodeError, ValueError, struct.error):
        return None


class SurgeControl:
    """Maintain queryable control state for both standalone Surge processes."""

    INSTANCES = ("one", "two")

    def __init__(
        self,
        data_root: Path,
        *,
        input_ports: Mapping[str, int] | None = None,
        output_ports: Mapping[str, int] | None = None,
        start_listeners: bool = True,
    ) -> None:
        self.data_root = data_root.resolve()
        self.input_ports = dict(input_ports or {"one": 17901, "two": 17902})
        self.output_ports = dict(output_ports or {"one": 17911, "two": 17912})
        self._parameters: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in self.INSTANCES}
        self._changed: dict[str, set[str]] = {name: set() for name in self.INSTANCES}
        self._macro_assignments: dict[str, dict[int, dict[str, Any]]] = {name: {} for name in self.INSTANCES}
        self._patches: dict[str, str] = {name: "" for name in self.INSTANCES}
        self._patch_changed: dict[str, float] = {name: 0.0 for name in self.INSTANCES}
        self._last_received: dict[str, float] = {name: 0.0 for name in self.INSTANCES}
        self._dump_complete: dict[str, float] = {name: 0.0 for name in self.INSTANCES}
        self._dump_expected: dict[str, int] = {name: 0 for name in self.INSTANCES}
        self._lock = threading.RLock()
        self._closing = threading.Event()
        self._sockets: dict[str, socket.socket] = {}
        self._threads: list[threading.Thread] = []
        self._patch_cache: dict[str, dict[str, str]] | None = None
        if start_listeners:
            for instance in self.INSTANCES:
                transport = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                transport.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                transport.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
                transport.settimeout(0.2)
                transport.bind(("127.0.0.1", self.output_ports[instance]))
                self._sockets[instance] = transport
                thread = threading.Thread(
                    target=self._listen, args=(instance, transport),
                    name=f"surge-osc-{instance}", daemon=True,
                )
                thread.start(); self._threads.append(thread)

    def close(self) -> None:
        self._closing.set()
        for transport in self._sockets.values():
            transport.close()
        self._sockets.clear()
        for thread in self._threads:
            thread.join(timeout=1)
        self._threads.clear()

    def _instance(self, value: str) -> str:
        if value not in self.INSTANCES:
            raise SurgeControlError(f"Unknown Surge instance: {value}")
        return value

    def _listen(self, instance: str, transport: socket.socket) -> None:
        while not self._closing.is_set():
            try:
                packet, _ = transport.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            decoded = decode_message(packet)
            if decoded is not None:
                self.accept(instance, *decoded)

    def accept(self, instance: str, address: str, values: list[Any]) -> None:
        """Merge one Surge OSC response into the instance cache."""
        instance = self._instance(instance)
        now = time.monotonic()
        with self._lock:
            self._last_received[instance] = now
            if address == "/q/all_params/done":
                self._dump_complete[instance] = now
                if values and isinstance(values[0], (int, float)):
                    self._dump_expected[instance] = int(values[0])
                return
            if address in {"/patch", "/patch/load"} and values and isinstance(values[0], str):
                self._patches[instance] = values[0]
                self._patch_changed[instance] = now
                return
            if address.startswith("/doc/param/"):
                parameter_address = address.removeprefix("/doc")
                if parameter_address.endswith("/ext"):
                    parameter_address = parameter_address.removesuffix("/ext")
                    entry = self._parameters[instance].setdefault(parameter_address, {"address": parameter_address})
                    entry["extensions"] = [str(value) for value in values]
                elif len(values) >= 4:
                    entry = self._parameters[instance].setdefault(parameter_address, {"address": parameter_address})
                    entry.update({
                        "name": str(values[0]), "type": str(values[1]),
                        "min": _number(values[2]), "max": _number(values[3]),
                    })
                return
            if address.startswith("/param/") and values and isinstance(values[0], (int, float)):
                entry = self._parameters[instance].setdefault(address, {"address": address})
                entry["value"] = float(values[0])
                if len(values) > 1 and isinstance(values[1], str):
                    entry["display"] = values[1]

    def send(self, instance: str, address: str, arguments: list[Any]) -> None:
        instance = self._instance(instance)
        PluginBridge.send(address, arguments, self.input_ports[instance])

    def query(self, instance: str, *, wait: float = 0.7) -> None:
        instance = self._instance(instance)
        self.send(instance, "/q/patch", [])
        for _attempt in range(3):
            before = time.monotonic()
            self.send(instance, "/q/all_params", [])
            deadline = before + wait
            while time.monotonic() < deadline:
                with self._lock:
                    complete = self._dump_complete[instance]
                if complete >= before:
                    break
                time.sleep(0.01)
            with self._lock:
                expected = self._dump_expected[instance]
                ready = sum(
                    "value" in entry and "type" in entry
                    for address, entry in self._parameters[instance].items()
                    if not address.endswith("+") and not address.startswith("/param/macro/")
                )
            if expected and ready >= expected:
                break

    def state(self, instance: str, *, refresh: bool = False) -> dict[str, Any]:
        instance = self._instance(instance)
        if refresh:
            self.query(instance)
        with self._lock:
            entries = [self._serialise_parameter(item, self._parameters[instance])
                       for item in self._parameters[instance].values()]
            entries.sort(key=lambda item: (item["group"].casefold(), item["name"].casefold(), item["address"]))
            patch_path = self._patches[instance]
        result = {
            "instance": instance,
            "connected": bool(entries),
            "patch": self._patch_id_for_path(patch_path),
            "patchPath": patch_path,
            "parameters": entries,
            "macroAssignments": deepcopy_assignments(self._macro_assignments[instance]),
        }
        if result["connected"] and not result["macroAssignments"]:
            self.ensure_default_macros(instance)
            result["macroAssignments"] = deepcopy_assignments(self._macro_assignments[instance])
        return result

    @staticmethod
    def _serialise_parameter(entry: dict[str, Any], all_entries: dict[str, dict[str, Any]]) -> dict[str, Any]:
        address = str(entry["address"])
        base_address, option = _base_and_option(address)
        base = all_entries.get(base_address, entry)
        value_type = str(entry.get("type", base.get("type", "float")))
        minimum = entry.get("min", base.get("min", 0))
        maximum = entry.get("max", base.get("max", 1))
        fallback_name = (f"Macro {base_address.rsplit('/', 1)[-1]}"
                         if base_address.startswith("/param/macro/") else _friendly_name(base_address))
        name = str(entry.get("name", base.get("name", fallback_name)))
        if option:
            name = f"{name} · {_friendly_name(option)}"
            value_type = "int" if option in {"deform", "curve"} else "bool"
            minimum, maximum = (-1, 1) if option == "curve" else (0, 1)
        return {
            "address": address, "name": name, "group": _parameter_group(base_address),
            "type": value_type, "min": minimum, "max": maximum,
            "value": float(entry.get("value", 0)), "display": str(entry.get("display", "")),
            "extensions": list(base.get("extensions", [])) if not option else [],
        }

    def set_parameter(self, instance: str, address: str, value: float) -> dict[str, Any]:
        instance = self._instance(instance)
        if not address.startswith("/param/") or ".." in address or not address.isascii():
            raise SurgeControlError("Invalid Surge parameter address")
        with self._lock:
            known = self._parameters[instance].get(address)
            base_address, option = _base_and_option(address)
            base = self._parameters[instance].get(base_address)
            if self._parameters[instance] and known is None and base is None:
                raise SurgeControlError(f"Unknown Surge parameter: {address}")
            value_type = str((known or base or {}).get("type", "float"))
            minimum = float((known or base or {}).get("min", 0))
            maximum = float((known or base or {}).get("max", 1))
            if option and option not in {"deform", "curve"}:
                value_type, minimum, maximum = "bool", 0, 1
            if value_type == "float":
                value = max(0.0, min(1.0, float(value)))
            elif value_type in {"int", "bool"}:
                value = float(max(minimum, min(maximum, round(float(value)))))
            else:
                value = float(value)
            entry = self._parameters[instance].setdefault(address, {"address": address})
            entry["value"] = value
            entry["display"] = ""
            self._changed[instance].add(address)
        self.send(instance, address, [float(value)])
        return {"accepted": True, "instance": instance, "address": address, "value": value}

    def assign_macro(self, instance: str, macro: int, address: str, depth: float = 0.5) -> dict[str, Any]:
        instance = self._instance(instance)
        macro = max(1, min(8, int(macro)))
        depth = max(-1.0, min(1.0, float(depth)))
        if not address.startswith("/param/") or ".." in address or not address.isascii():
            raise SurgeControlError("Invalid Surge macro destination")
        with self._lock:
            if self._parameters[instance] and address not in self._parameters[instance]:
                raise SurgeControlError(f"Unknown Surge parameter: {address}")
            previous = self._macro_assignments[instance].get(macro)
        if previous and previous["address"] != address:
            self.send(instance, f"/mod/macro_{macro}", [previous["address"], 0.0])
        self.send(instance, f"/mod/macro_{macro}", [address, depth])
        with self._lock:
            self._macro_assignments[instance][macro] = {"macro": macro, "address": address, "depth": depth}
        return {"accepted": True, "instance": instance, "macro": macro, "address": address, "depth": depth}

    def ensure_default_macros(self, instance: str) -> list[dict[str, Any]]:
        defaults = (
            "/param/a/filter/1/cutoff", "/param/a/filter/1/resonance",
            "/param/a/aeg/attack", "/param/a/aeg/release",
            "/param/a/filter/2/cutoff", "/param/a/waveshaper/drive",
            "/param/b/filter/1/cutoff", "/param/b/filter/1/resonance",
        )
        result = []
        with self._lock:
            known = set(self._parameters[self._instance(instance)])
        for macro, address in enumerate(defaults, 1):
            if address in known:
                result.append(self.assign_macro(instance, macro, address, 0.5))
        return result

    def snapshot(self, instance: str) -> dict[str, Any]:
        state = self.state(instance)
        with self._lock:
            changed = {address: self._parameters[instance][address].get("value", 0.0)
                       for address in self._changed[instance] if address in self._parameters[instance]}
        return {"patch": state["patch"], "parameters": changed,
                "macroAssignments": state["macroAssignments"]}

    def patches(self) -> list[dict[str, str]]:
        return [{key: value for key, value in patch.items() if key != "path"}
                for patch in self._patch_map(refresh=True).values()]

    def load_patch(self, instance: str, patch_id: str) -> dict[str, Any]:
        instance = self._instance(instance)
        patch = self._patch_map().get(patch_id)
        if patch is None:
            raise SurgeControlError("Unknown Surge patch")
        path = Path(patch["path"])
        if not path.is_file() or path.suffix.lower() != ".fxp":
            raise SurgeControlError("Surge patch is unavailable")
        stem = str(path.with_suffix(""))
        started = time.monotonic()
        self.send(instance, "/patch/load", [stem])
        with self._lock:
            self._parameters[instance].clear()
            self._changed[instance].clear()
            self._macro_assignments[instance].clear()
        deadline = started + 1.5
        while time.monotonic() < deadline:
            with self._lock:
                changed = self._patch_changed[instance]
                loaded = self._patches[instance]
            if changed >= started and Path(loaded) == Path(stem):
                break
            time.sleep(0.01)
        self.query(instance)
        self.ensure_default_macros(instance)
        result = self.state(instance)
        result["accepted"] = True
        result["patch"] = patch_id
        return result

    def _patch_roots(self) -> list[tuple[str, str, Path]]:
        repository = Path(__file__).resolve().parents[1]
        roots = [
            ("factory", "Factory", repository / "third_party/surge-xt/resources/data/patches_factory"),
            ("third-party", "Third party", repository / "third_party/surge-xt/resources/data/patches_3rdparty"),
            ("user", "User", self.data_root / "patches"),
        ]
        surge_home = os.getenv("SURGE_DATA_HOME", "").strip()
        if surge_home:
            roots.extend([
                ("installed-factory", "Factory", Path(surge_home) / "patches_factory"),
                ("installed-third-party", "Third party", Path(surge_home) / "patches_3rdparty"),
            ])
        for base in (Path("/usr/share/surge-xt"), Path("/usr/local/share/surge-xt")):
            roots.extend([
                (f"installed-{len(roots)}", "Factory", base / "patches_factory"),
                (f"installed-{len(roots) + 1}", "Third party", base / "patches_3rdparty"),
            ])
        return roots

    def _patch_map(self, *, refresh: bool = False) -> dict[str, dict[str, str]]:
        with self._lock:
            if self._patch_cache is not None and not refresh:
                return self._patch_cache
        result: dict[str, dict[str, str]] = {}
        seen: set[Path] = set()
        for prefix, collection, root in self._patch_roots():
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*.fxp"), key=lambda item: str(item).casefold()):
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                relative = path.relative_to(root).with_suffix("")
                patch_id = f"{prefix}:{relative.as_posix()}"
                result[patch_id] = {
                    "id": patch_id, "name": path.stem,
                    "category": relative.parent.as_posix() if relative.parent != Path(".") else "Uncategorised",
                    "collection": collection, "path": str(resolved),
                }
        with self._lock:
            self._patch_cache = result
        return result

    def _patch_id_for_path(self, value: str) -> str:
        if not value:
            return ""
        candidate = Path(value)
        if candidate.suffix.lower() != ".fxp":
            candidate = Path(f"{candidate}.fxp")
        try:
            resolved = candidate.resolve()
        except OSError:
            return ""
        for patch_id, patch in self._patch_map().items():
            if Path(patch["path"]) == resolved:
                return patch_id
        return ""


def deepcopy_assignments(source: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(source[index]) for index in sorted(source)]


def _number(value: Any) -> float | int:
    text = str(value)
    try:
        number = float(text)
    except ValueError:
        return 0
    return int(number) if number.is_integer() else number


def _base_and_option(address: str) -> tuple[str, str]:
    if address.endswith("+") and "/" in address:
        base, option = address.rsplit("/", 1)
        return base, option.removesuffix("+")
    return address, ""


def _friendly_name(value: str) -> str:
    return value.rsplit("/", 1)[-1].replace("_", " ").replace("-", " ").title()


def _parameter_group(address: str) -> str:
    parts = address.removeprefix("/param/").split("/")
    if not parts:
        return "Global"
    if parts[0] in {"a", "b"}:
        scene = f"Scene {parts[0].upper()}"
        if len(parts) >= 3 and parts[1] == "osc":
            return f"{scene} · Oscillator {parts[2]}"
        if len(parts) >= 2:
            return f"{scene} · {_friendly_name(parts[1])}"
        return scene
    if parts[0] == "fx" and len(parts) >= 3:
        return f"FX · {_friendly_name(parts[1])} {parts[2]}"
    if parts[0] == "macro":
        return "Macros"
    return _friendly_name(parts[0])
