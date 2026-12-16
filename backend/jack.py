"""Live JACK device discovery and Groovebox graph reconfiguration."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Sequence

from audio_stack import (
    AudioStackError,
    JackDevice,
    JackPortInfo,
    clear_managed_routes,
    connect_route,
    desired_routes,
    discover_jack_devices,
    list_jack_port_info,
    load_device_config,
    parse_port_override,
    surge_output_pairs,
)


class JackConfigurationError(ValueError):
    """Raised when a requested JACK device or graph cannot be applied."""


class JackGraphManager:
    def __init__(
        self,
        data_root: Path,
        *,
        port_provider: Callable[[], list[JackPortInfo]] = list_jack_port_info,
    ) -> None:
        self.config_path = data_root / "state/jack-devices.json"
        self.port_provider = port_provider

    @staticmethod
    def _device_payload(device: JackDevice, selected: Sequence[str] | None) -> dict[str, Any]:
        selected_ports = tuple(selected or ())
        same_device = bool(selected_ports) and set(selected_ports) == set(device.ports)
        return {
            "id": device.id,
            "name": device.name,
            "ports": list(selected_ports if same_device else device.ports),
            "selected": same_device,
        }

    def status(self) -> dict[str, Any]:
        try:
            port_info = self.port_provider()
        except (AudioStackError, OSError) as exc:
            return {
                "running": False,
                "bridgeReady": False,
                "inputs": [],
                "outputs": [],
                "clients": {},
                "error": str(exc),
            }

        names = {port.name for port in port_info}
        ordered_names = [port.name for port in port_info]
        surge_pairs = surge_output_pairs(ordered_names)
        devices = discover_jack_devices(port_info)
        saved = load_device_config(self.config_path)
        input_ports = parse_port_override(os.getenv("GROOVEBOX_CAPTURE_PORTS", "")) or saved.get("inputPorts")
        output_ports = parse_port_override(os.getenv("GROOVEBOX_OUTPUT_PORTS", "")) or saved.get("outputPorts")
        if input_ports is not None and not all(port in names for port in input_ports):
            input_ports = None
        if output_ports is not None and not all(port in names for port in output_ports):
            output_ports = None
        if input_ports is None and devices["inputs"]:
            input_ports = devices["inputs"][0].ports
        if output_ports is None and devices["outputs"]:
            output_ports = devices["outputs"][0].ports
        return {
            "running": True,
            "bridgeReady": all(f"groovebox:{port}" in names for port in ("in_L", "in_R", "in_M", "out_L", "out_R", "out_M")),
            "inputs": [self._device_payload(device, input_ports) for device in devices["inputs"]],
            "outputs": [self._device_payload(device, output_ports) for device in devices["outputs"]],
            "inputPorts": list(input_ports or ()),
            "outputPorts": list(output_ports or ()),
            "clients": {
                "groovebox": any(name.startswith("groovebox:") for name in names),
                "recorder8": any("recorder8" in name.lower() for name in names),
                "sequencer8": any("sequencer8" in name.lower() for name in names),
                "surge-xt-1": len(surge_pairs) >= 1,
                "surge-xt-2": len(surge_pairs) >= 2,
            },
        }

    def _save(self, input_ports: Sequence[str], output_ports: Sequence[str]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.config_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps({
            "inputPorts": list(input_ports),
            "outputPorts": list(output_ports),
        }, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.config_path)

    def configure(self, input_id: str, output_id: str) -> dict[str, Any]:
        try:
            port_info = self.port_provider()
        except (AudioStackError, OSError) as exc:
            raise JackConfigurationError(str(exc)) from exc
        devices = discover_jack_devices(port_info)
        inputs = {device.id: device for device in devices["inputs"]}
        outputs = {device.id: device for device in devices["outputs"]}
        if input_id not in inputs:
            raise JackConfigurationError("The selected JACK input device is no longer available")
        if output_id not in outputs:
            raise JackConfigurationError("The selected JACK output device is no longer available")

        input_ports = inputs[input_id].ports
        output_ports = outputs[output_id].ports
        configured_input = parse_port_override(os.getenv("GROOVEBOX_CAPTURE_PORTS", ""))
        configured_output = parse_port_override(os.getenv("GROOVEBOX_OUTPUT_PORTS", ""))
        if configured_input is not None and set(configured_input) == set(input_ports):
            input_ports = configured_input
        if configured_output is not None and set(configured_output) == set(output_ports):
            output_ports = configured_output
        self._save(input_ports, output_ports)
        clear_managed_routes(port_info)

        names = [port.name for port in port_info]
        environment = {
            "GROOVEBOX_CAPTURE_PORTS": ",".join(input_ports),
            "GROOVEBOX_OUTPUT_PORTS": ",".join(output_ports),
        }
        applied = False
        detail = "Device preference saved; audio clients are still starting."
        try:
            routes = desired_routes(names, environment, port_info, require_core_clients=False)
            failures = [route for route in routes if not connect_route(route)]
            if failures:
                raise AudioStackError(f"Could not connect {failures[0].source} to {failures[0].destination}")
            applied = True
            detail = f"Connected {inputs[input_id].name} and {outputs[output_id].name}."
        except AudioStackError as exc:
            detail = f"Device preference saved; {exc}"

        result = self.status()
        result.update({"applied": applied, "detail": detail})
        return result
