"""Write compact format-0 MIDI drum patterns without third-party dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
from typing import Iterable, Mapping, Any


PPQ = 960


@dataclass(frozen=True)
class DrumStep:
    lane: int
    step: int
    velocity: int = 110


def variable_length(value: int) -> bytes:
    if value < 0:
        raise ValueError("MIDI delta times cannot be negative")
    output = [value & 0x7F]
    value >>= 7
    while value:
        output.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(output))


def steps_per_bar(numerator: int = 4, denominator: int = 4) -> int:
    """Return the UI/MIDI grid width, using sixteenth notes where possible."""
    numerator = max(1, min(255, int(numerator)))
    denominator = int(denominator) if int(denominator) in {2, 4, 8, 16, 32, 64, 128} else 4
    return numerator * max(1, 16 // denominator)


def normalise_steps(
    source: Iterable[Mapping[str, Any]], *, bars: int, numerator: int = 4, denominator: int = 4,
) -> list[DrumStep]:
    maximum_step = bars * steps_per_bar(numerator, denominator)
    unique: dict[tuple[int, int], DrumStep] = {}
    for raw in source:
        lane = int(raw.get("lane", -1))
        step = int(raw.get("step", -1))
        velocity = max(1, min(127, int(raw.get("velocity", 110))))
        if 0 <= lane < 8 and 0 <= step < maximum_step:
            unique[(lane, step)] = DrumStep(lane, step, velocity)
    return sorted(unique.values(), key=lambda item: (item.step, item.lane))


def build_pattern(
    steps: Iterable[Mapping[str, Any]], *, bpm: float = 120.0, bars: int = 1,
    numerator: int = 4, denominator: int = 4,
) -> bytes:
    bpm = max(1.0, float(bpm))
    bars = max(1, min(8, int(bars)))
    numerator = max(1, min(255, int(numerator)))
    denominator = int(denominator) if int(denominator) in {2, 4, 8, 16, 32, 64, 128} else 4
    ticks_per_bar = numerator * PPQ * 4 // denominator
    grid_steps_per_bar = steps_per_bar(numerator, denominator)
    ticks_per_step = max(1, ticks_per_bar // grid_steps_per_bar)
    duration = max(1, ticks_per_step // 2)
    events: list[tuple[int, int, bytes]] = []
    # MIDI's tempo meta-event is only three bytes. Keep every UI/native tempo
    # valid while saturating the serialized representation at the SMF limits.
    microseconds = max(1, min(0xFFFFFF, round(60_000_000 / bpm)))
    events.append((0, 0, b"\xff\x51\x03" + microseconds.to_bytes(3, "big")))
    denominator_power = denominator.bit_length() - 1
    events.append((0, 1, b"\xff\x58\x04" + bytes((numerator, denominator_power, 24, 8))))
    for step in normalise_steps(steps, bars=bars, numerator=numerator, denominator=denominator):
        tick = step.step * ticks_per_step
        note = 36 + step.lane
        events.append((tick, 2, bytes((0x99, note, step.velocity))))
        events.append((tick + duration, 1, bytes((0x89, note, 0))))
    end_tick = bars * ticks_per_bar
    events.append((end_tick, 3, b"\xff\x2f\x00"))
    events.sort(key=lambda item: (item[0], item[1]))

    track = bytearray()
    previous_tick = 0
    for tick, _, message in events:
        track.extend(variable_length(tick - previous_tick))
        track.extend(message)
        previous_tick = tick
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ)
    return header + b"MTrk" + struct.pack(">I", len(track)) + bytes(track)


def _read_variable_length(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if offset >= len(data):
            raise ValueError("Truncated MIDI variable-length value")
        byte = data[offset]; offset += 1
        value = (value << 7) | (byte & 0x7F)
        if byte & 0x80 == 0:
            return value, offset
    raise ValueError("Invalid MIDI variable-length value")


def parse_pattern(content: bytes) -> dict[str, Any]:
    """Read enough of a Standard MIDI File to repopulate Groovebox's drum grid."""
    if len(content) < 14 or content[:4] != b"MThd":
        raise ValueError("Not a Standard MIDI File")
    try:
        header_length, _, track_count, division = struct.unpack_from(">IHHH", content, 4)
    except struct.error as error:
        raise ValueError("Truncated MIDI header") from error
    if division & 0x8000 or division == 0:
        raise ValueError("SMPTE-timed MIDI files are not supported")
    offset = 8 + header_length
    bpm, numerator, denominator = 120.0, 4, 4
    notes: list[tuple[int, int, int]] = []
    maximum_tick = 0
    for _ in range(track_count):
        if offset + 8 > len(content):
            raise ValueError("Truncated MIDI track header")
        if content[offset:offset + 4] != b"MTrk" or offset + 8 > len(content):
            raise ValueError("Invalid MIDI track chunk")
        length = struct.unpack_from(">I", content, offset + 4)[0]
        if offset + 8 + length > len(content):
            raise ValueError("Truncated MIDI track data")
        data = content[offset + 8:offset + 8 + length]
        offset += 8 + length
        cursor = tick = 0
        running_status = 0
        while cursor < len(data):
            delta, cursor = _read_variable_length(data, cursor); tick += delta; maximum_tick = max(maximum_tick, tick)
            if cursor >= len(data): break
            status = data[cursor]
            if status < 0x80:
                if running_status == 0: raise ValueError("MIDI running status has no predecessor")
                status = running_status
            else:
                cursor += 1
                if status < 0xF0: running_status = status
            if status == 0xFF:
                if cursor >= len(data): raise ValueError("Truncated MIDI meta event")
                kind = data[cursor]; cursor += 1
                size, cursor = _read_variable_length(data, cursor)
                if cursor + size > len(data): raise ValueError("Truncated MIDI meta payload")
                payload = data[cursor:cursor + size]; cursor += size
                if kind == 0x51 and len(payload) == 3:
                    microseconds = int.from_bytes(payload, "big"); bpm = 60_000_000 / microseconds if microseconds else bpm
                elif kind == 0x58 and len(payload) >= 2:
                    numerator, denominator = max(1, payload[0]), 1 << min(payload[1], 7)
                continue
            if status in {0xF0, 0xF7}:
                size, cursor = _read_variable_length(data, cursor)
                if cursor + size > len(data): raise ValueError("Truncated MIDI SysEx payload")
                cursor += size; continue
            kind = status & 0xF0
            count = 1 if kind in {0xC0, 0xD0} else 2
            if cursor + count > len(data): raise ValueError("Truncated MIDI channel message")
            payload = data[cursor:cursor + count]; cursor += count
            if kind == 0x90 and len(payload) == 2 and payload[1] > 0 and 36 <= payload[0] <= 43:
                notes.append((tick, payload[0] - 36, payload[1]))
    ticks_per_bar = max(1, numerator * division * 4 // denominator)
    bars = max(1, min(8, (maximum_tick + ticks_per_bar - 1) // ticks_per_bar))
    grid_steps_per_bar = steps_per_bar(numerator, denominator)
    ticks_per_step = max(1, ticks_per_bar // grid_steps_per_bar)
    steps = [{"lane": lane, "step": min(bars * grid_steps_per_bar - 1, round(tick / ticks_per_step)), "velocity": velocity}
             for tick, lane, velocity in notes]
    return {"bpm": round(bpm, 3), "bars": bars, "timeSignature": {"numerator": numerator, "denominator": denominator}, "steps": steps}


def write_pattern(
    path: Path, steps: Iterable[Mapping[str, Any]], *, bpm: float, bars: int,
    numerator: int = 4, denominator: int = 4,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(build_pattern(steps, bpm=bpm, bars=bars, numerator=numerator, denominator=denominator))
    temporary.replace(path)
    return path


def build_synth_pattern(notes: Iterable[Mapping[str, Any]], *, bpm: float = 120.0) -> bytes:
    bpm = max(1.0, float(bpm))
    ticks_per_step = PPQ // 4
    events: list[tuple[int, int, bytes]] = [
        (0, 0, b"\xff\x51\x03" + max(1, min(0xFFFFFF, round(60_000_000 / bpm))).to_bytes(3, "big")),
        (0, 1, b"\xff\x58\x04\x04\x02\x18\x08"),
    ]
    for raw in notes:
        note = max(0, min(127, int(raw.get("note", 60))))
        start = max(0, min(15, int(raw.get("start", 0))))
        length = max(1, min(16 - start, int(raw.get("length", 1))))
        events.append((start * ticks_per_step, 2, bytes((0x90, note, 104))))
        events.append(((start + length) * ticks_per_step, 1, bytes((0x80, note, 0))))
    events.append((16 * ticks_per_step, 3, b"\xff\x2f\x00"))
    events.sort(key=lambda item: (item[0], item[1]))
    track = bytearray(); previous = 0
    for tick, _, message in events:
        track.extend(variable_length(tick - previous)); track.extend(message); previous = tick
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ)
    return header + b"MTrk" + struct.pack(">I", len(track)) + bytes(track)
