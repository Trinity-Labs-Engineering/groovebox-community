"""Physical Artemis DIN MIDI input for Groovebox synth notes.

The device firmware reports decoded MIDI input events over the same ACP UART
stream used by Houston.  Groovebox only consumes keyboard note events here;
its existing JACK/OSC MIDI path remains responsible for sequencer control.
"""

from __future__ import annotations

import importlib.util
import inspect
import os
from pathlib import Path
import sys
import threading
from typing import Any, Callable


DEFAULT_SERIAL_PORT = "/dev/ttyAMA0"
DEFAULT_BAUDRATE = 460800


class HardwareMidiInput:
    """Own one ACP UART listener and forward note-on/off messages only."""

    def __init__(
        self,
        receiver: Callable[[int, int, int, int], bool],
        *,
        start_listener: bool = True,
        acp_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.receiver = receiver
        self._acp_factory = acp_factory
        self._client: Any | None = None
        self._lock = threading.RLock()
        self._running = False
        self._detail = "Physical MIDI listener is disabled."
        self._notes_received = 0
        if start_listener and _enabled():
            self.start()

    def start(self) -> bool:
        with self._lock:
            if self._client is not None:
                return True
            try:
                factory = self._acp_factory or _acp_client_factory()
                kwargs: dict[str, Any] = {
                    "baud": _env_int("GROOVEBOX_ARTEMIS_BAUDRATE", DEFAULT_BAUDRATE),
                    "timeout": _env_float("GROOVEBOX_ARTEMIS_TIMEOUT_SECONDS", 0.25),
                    "retries": _env_int("GROOVEBOX_ARTEMIS_RETRIES", 2),
                }
                try:
                    parameters = inspect.signature(factory).parameters
                except (TypeError, ValueError):
                    parameters = {}
                accepts_keywords = any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters.values()
                )
                if "event_queue_size" in parameters or accepts_keywords:
                    kwargs["event_queue_size"] = 0
                if "callback_queue_size" in parameters or accepts_keywords:
                    kwargs["callback_queue_size"] = 256
                client = factory(_serial_port(), **kwargs)
                # Pure receive mode avoids echoing a keyboard back out through
                # the physical port and producing a duplicate note path.
                client.set_midi_receive_mode("receive")
                client.start_midi_listener(self.handle_event)
                self._client = client
                self._running = True
                self._detail = "Physical MIDI notes are connected through Artemis ACP."
                return True
            except Exception as exc:
                self._client = None
                self._running = False
                self._detail = f"Physical MIDI unavailable: {exc}"
                return False

    def handle_event(self, event: Any) -> bool:
        """Translate one decoded ACP event, rejecting non-note MIDI kinds."""
        kind = str(getattr(event, "kind", ""))
        if kind not in {"NoteOn", "NoteOff"}:
            return False
        fields = getattr(event, "fields", {})
        data = getattr(event, "data", ())
        values = list(data) if isinstance(data, (bytes, bytearray, list, tuple)) else []

        channel = getattr(event, "channel", None)
        if not isinstance(channel, int) and isinstance(fields, dict):
            channel = fields.get("ch")
        note = fields.get("note") if isinstance(fields, dict) else None
        velocity = fields.get("vel") if isinstance(fields, dict) else None
        if len(values) >= 3:
            note = values[1]
            velocity = values[2]
        try:
            channel_value = int(channel)
            note_value = int(note)
            velocity_value = int(velocity)
        except (TypeError, ValueError):
            return False
        if not 1 <= channel_value <= 16 or not 0 <= note_value <= 127:
            return False
        if not 0 <= velocity_value <= 127:
            return False

        status = (0x90 if kind == "NoteOn" else 0x80) | (channel_value - 1)
        accepted = self.receiver(3, status, note_value, velocity_value)
        with self._lock:
            self._notes_received += 1
        return accepted

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": _enabled(),
                "running": self._running,
                "mode": "notes-only",
                "port": _serial_port(),
                "notesReceived": self._notes_received,
                "detail": self._detail,
            }

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
            self._running = False
        if client is not None:
            close = getattr(client, "close", None)
            if callable(close):
                close()


def _enabled() -> bool:
    return os.getenv("GROOVEBOX_HARDWARE_MIDI", "1").strip().lower() not in {
        "", "0", "false", "no", "off",
    }


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _serial_port() -> str:
    return (
        os.getenv("GROOVEBOX_SERIAL_PORT", "").strip()
        or os.getenv("HOUSTON_SERIAL_PORT", "").strip()
        or os.getenv("HOUSTON_ARTEMIS_UART", "").strip()
        or DEFAULT_SERIAL_PORT
    )


def _acp_tool_path() -> Path:
    configured = os.getenv("GROOVEBOX_ARTEMIS_ACP_TOOL", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    configured_root = (
        os.getenv("GROOVEBOX_ARTEMIS_FW_ROOT", "").strip()
        or os.getenv("ARTEMIS_FW_ROOT", "").strip()
    )
    roots = [Path(configured_root).expanduser()] if configured_root else [
        Path(__file__).resolve().parents[2] / "artemis-fw",
        Path.home() / "artemis-fw",
        Path("/home/artemis/artemis-fw"),
    ]
    candidates = [root / "stm32cube/artemis-fw/tools/artemis_acp.py" for root in roots]
    return next((path.resolve() for path in candidates if path.is_file()), candidates[0].resolve())


def _acp_client_factory() -> Callable[..., Any]:
    tool_path = _acp_tool_path()
    if not tool_path.is_file():
        raise FileNotFoundError(f"Artemis ACP tool not found: {tool_path}")
    name = "groovebox_artemis_acp"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, tool_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load Artemis ACP tool: {tool_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module.AcpClient
