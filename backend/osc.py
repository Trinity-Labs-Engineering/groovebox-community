"""Minimal OSC encoding and Groovebox plug-in command routing."""

from __future__ import annotations

import os
import socket
import struct
from typing import Any, Mapping, Sequence


class OscError(ValueError):
    """Raised for an invalid OSC message or Groovebox command."""


def _padded_string(value: str) -> bytes:
    encoded = value.encode("utf-8") + b"\0"
    return encoded + (b"\0" * ((-len(encoded)) % 4))


def encode_message(address: str, arguments: Sequence[Any] = ()) -> bytes:
    if not address.startswith("/"):
        raise OscError("OSC addresses must start with '/'")
    tags = [","]
    payload: list[bytes] = []
    for argument in arguments:
        if isinstance(argument, bool):
            tags.append("i")
            payload.append(struct.pack(">i", int(argument)))
        elif isinstance(argument, int):
            tags.append("i")
            payload.append(struct.pack(">i", argument))
        elif isinstance(argument, float):
            tags.append("f")
            payload.append(struct.pack(">f", argument))
        elif isinstance(argument, str):
            tags.append("s")
            payload.append(_padded_string(argument))
        else:
            raise OscError(f"Unsupported OSC argument: {type(argument).__name__}")
    return b"".join((_padded_string(address), _padded_string("".join(tags)), *payload))


class PluginBridge:
    """Map stable browser commands to the two JUCE OSC control surfaces."""

    RECORDER_COMMANDS: Mapping[str, tuple[str, tuple[type, ...]]] = {
        "select": ("/recorder8/track", (int,)),
        "play": ("/recorder8/play", (int, int)),
        "record": ("/recorder8/record", (int, int)),
        "overdub": ("/recorder8/overdub", (int, int)),
        "capture_toggle": ("/recorder8/capture-toggle", (int,)),
        "capture_stop": ("/recorder8/capture-stop", (int, int)),
        "loop": ("/recorder8/loop", (int, int)),
        "loop_all": ("/recorder8/loop-all", (int,)),
        "seek": ("/recorder8/seek", (int, float)),
        "trim": ("/recorder8/trim", (int, float, float)),
        "clear": ("/recorder8/clear", (int,)),
        "play_all": ("/recorder8/play-all", ()),
        "stop_all": ("/recorder8/stop-all", ()),
        "play_toggle": ("/recorder8/play-toggle", ()),
        "clear_all": ("/recorder8/clear-all", ()),
        "import": ("/recorder8/import", (int, str)),
        "export": ("/recorder8/export", (int, str, int)),
        "tempo": ("/recorder8/tempo", (float,)),
        "metronome": ("/recorder8/metronome", (int,)),
        "record_limit": ("/recorder8/record-limit", (float,)),
        "time_signature": ("/recorder8/time-signature", (int, int)),
    }
    SEQUENCER_COMMANDS: Mapping[str, tuple[str, tuple[type, ...]]] = {
        "select": ("/sequencer8/lane", (int,)),
        "play": ("/sequencer8/play", (int,)),
        "record": ("/sequencer8/record", (int,)),
        "loop": ("/sequencer8/loop", (int,)),
        "tempo": ("/sequencer8/tempo", (float,)),
        "seek": ("/sequencer8/seek", (float,)),
        "sequence_trim": ("/sequencer8/sequence-trim", (float, float)),
        "sample_trim": ("/sequencer8/sample-trim", (int, float, float)),
        "sample_note": ("/sequencer8/sample-note", (int, int)),
        "sample_mute": ("/sequencer8/sample-mute", (int, int)),
        "sample_clear": ("/sequencer8/sample-clear", (int,)),
        "sample_load": ("/sequencer8/sample-load", (int, str)),
        "sequence_load": ("/sequencer8/sequence-load", (str,)),
        "sequence_save": ("/sequencer8/sequence-save", (str,)),
        "sequence_clear": ("/sequencer8/sequence-clear", ()),
        "note_on": ("/sequencer8/note-on", (int, int)),
        "note_off": ("/sequencer8/note-off", (int,)),
        "midi": ("/sequencer8/midi", (int, int, int, int)),
        "metronome": ("/sequencer8/metronome", (int,)),
        "time_signature": ("/sequencer8/time-signature", (int, int)),
    }

    def __init__(self, *, recorder_port: int | None = None, sequencer_port: int | None = None) -> None:
        self.ports = {
            "recorder": recorder_port or int(os.getenv("GROOVEBOX_RECORDER8_OSC_PORT", "17801")),
            "sequencer": sequencer_port or int(os.getenv("GROOVEBOX_SEQUENCER8_OSC_PORT", "17802")),
        }

    @staticmethod
    def _coerce(arguments: Sequence[Any], expected: Sequence[type]) -> list[Any]:
        if len(arguments) != len(expected):
            raise OscError(f"Expected {len(expected)} arguments, received {len(arguments)}")
        values: list[Any] = []
        for argument, value_type in zip(arguments, expected, strict=True):
            if value_type is int:
                values.append(int(argument))
            elif value_type is float:
                values.append(float(argument))
            elif value_type is str:
                values.append(str(argument))
        return values

    def command(self, target: str, command: str, arguments: Sequence[Any] = ()) -> tuple[str, list[Any]]:
        mappings = self.RECORDER_COMMANDS if target == "recorder" else self.SEQUENCER_COMMANDS if target == "sequencer" else None
        if mappings is None or command not in mappings:
            raise OscError(f"Unknown {target!r} command: {command}")
        address, expected = mappings[command]
        values = self._coerce(arguments, expected)
        packet = encode_message(address, values)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
            transport.sendto(packet, ("127.0.0.1", self.ports[target]))
        return address, values

    @staticmethod
    def send(address: str, arguments: Sequence[Any], port: int) -> None:
        packet = encode_message(address, arguments)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
            transport.sendto(packet, ("127.0.0.1", port))
