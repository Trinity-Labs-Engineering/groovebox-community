"""Generate Groovebox's channel-less MIDI command map."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tempfile
from typing import Any

from .objects import ObjectStore


PC_COMMANDS: tuple[tuple[int, str, str], ...] = (
    (0, "Sequencer Play / Pause", "sequencer_toggle_play"),
    (1, "Sequencer Stop", "sequencer_stop"),
    (2, "Sequencer Record", "sequencer_toggle_record"),
    (3, "Sequencer Loop", "sequencer_toggle_loop"),
    (4, "Sequencer Metronome", "sequencer_toggle_metronome"),
    (5, "Sequencer Clear Pattern", "sequencer_clear"),
    (6, "Recorder Play / Pause Selected Track", "recorder_toggle_play"),
    (7, "Recorder Stop All", "recorder_stop"),
    (8, "Recorder Record Selected Track", "recorder_toggle_record"),
    (9, "Recorder Overdub Selected Track", "recorder_toggle_overdub"),
    (10, "Recorder Loop Selected Track", "recorder_toggle_loop"),
    (11, "Recorder Clear Selected Track", "recorder_clear"),
    (12, "Recorder Play All", "recorder_play_all"),
    (13, "Recorder Metronome", "recorder_toggle_metronome"),
    (14, "Global Stop", "global_stop"),
    (15, "Synth Panic", "synth_panic"),
    *((16 + index, f"Select Sequencer Lane {index + 1}", f"sequencer_lane_{index}") for index in range(8)),
    *((24 + index, f"Mute / Unmute Sequencer Lane {index + 1}", f"sequencer_mute_{index}") for index in range(8)),
    *((32 + index, f"Select Recorder Track {index + 1}", f"recorder_track_{index}") for index in range(8)),
    *((40 + index, f"Play / Pause Recorder Track {index + 1}", f"recorder_play_{index}") for index in range(8)),
    *((48 + index, f"Record Recorder Track {index + 1}", f"recorder_record_{index}") for index in range(8)),
    *((56 + index, f"Overdub Recorder Track {index + 1}", f"recorder_overdub_{index}") for index in range(8)),
    *((64 + index, f"Loop Recorder Track {index + 1}", f"recorder_loop_{index}") for index in range(8)),
    *((72 + index, f"Clear Recorder Track {index + 1}", f"recorder_clear_{index}") for index in range(8)),
    (80, "Groovebox Tempo -1 BPM", "sequencer_tempo_down"),
    (81, "Groovebox Tempo +1 BPM", "sequencer_tempo_up"),
    (82, "Groovebox Tempo -1 BPM", "recorder_tempo_down"),
    (83, "Groovebox Tempo +1 BPM", "recorder_tempo_up"),
    (84, "Sequencer Next Time Signature", "sequencer_signature_next"),
    (85, "Recorder Next Time Signature", "recorder_signature_next"),
    (86, "Sequencer Rewind", "sequencer_rewind"),
    (87, "Recorder Rewind Selected Track", "recorder_rewind"),
    (88, "Groovebox Play / Pause All", "global_toggle_play"),
    (89, "Bypass / Enable Sequencer", "global_bypass_sequencer"),
    (90, "Bypass / Enable Recorder", "global_bypass_recorder"),
    (91, "Bypass / Enable Synth", "global_bypass_synth"),
)

CONTINUOUS_COMMANDS: tuple[tuple[int, str, str], ...] = (
    (2, "Sequencer Playhead", "sequencer_seek"),
    (3, "Recorder Selected Track Playhead", "recorder_seek"),
    (4, "Groovebox Tempo 20–300 BPM", "sequencer_tempo"),
    (5, "Groovebox Tempo 20–300 BPM", "recorder_tempo"),
    (6, "Sequencer Trim Start", "sequencer_trim_start"),
    (7, "Sequencer Trim End", "sequencer_trim_end"),
    (8, "Recorder Trim Start", "recorder_trim_start"),
    (9, "Recorder Trim End", "recorder_trim_end"),
    (10, "Select Sequencer Lane", "sequencer_lane"),
    (11, "Select Recorder Track", "recorder_track"),
)


@dataclass(frozen=True)
class MidiMapEntry:
    message_type: str
    label: str
    action: str
    program: int | None = None
    controller: int | None = None
    value: int | None = None
    target_id: str = ""
    target_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        address = str(self.program) if self.message_type == "pc" else f"{self.controller},{self.value if self.value is not None else 'n'}"
        return {"type": self.message_type.upper(), "messageType": self.message_type, "address": address,
                "program": self.program, "controller": self.controller, "value": self.value,
                "label": self.label, "action": self.action, "targetId": self.target_id,
                "targetType": self.target_type}

    def line(self) -> str:
        address = str(self.program) if self.message_type == "pc" else f"{self.controller},{self.value if self.value is not None else 'n'}"
        return f"{address}: {self.label}"


def generate_entries(objects: ObjectStore) -> list[MidiMapEntry]:
    entries = [MidiMapEntry("pc", label, action, program=program) for program, label, action in PC_COMMANDS]
    entries.extend(MidiMapEntry("cc", label, action, controller=controller) for controller, label, action in CONTINUOUS_COMMANDS)
    for kind, controller in (("kit", 0), ("song", 1), ("scene", 12)):
        for item in objects.list(kind):
            index = int(item.get("midiIndex", -1))
            if 0 <= index < 128:
                entries.append(MidiMapEntry("cc", f"Load {kind.title()}: {item['name']}", f"load_{kind}",
                                            controller=controller, value=index, target_id=item["id"], target_type=kind))
    return entries


def write_midi_map(data_root: Path, objects: ObjectStore) -> dict[str, Any]:
    path = data_root / "midi" / "map.md"
    entries = generate_entries(objects)
    text = "\n".join(entry.line() for entry in entries) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    updated = not path.exists() or path.read_text(encoding="utf-8") != text
    if updated:
        fd, temporary_name = tempfile.mkstemp(prefix=".map.", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        Path(temporary_name).replace(path)
    return {"path": str(path), "updated": updated, "entryCount": len(entries),
            "entries": [entry.to_dict() for entry in entries]}
