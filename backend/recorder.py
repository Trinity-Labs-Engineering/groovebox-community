"""Read recorder8's atomic transport and signed waveform telemetry."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
from typing import Any


RECORDER_TRACK_COUNT = 8
RECORDER_STATE_STALE_SECONDS = 2.0


class RecorderStateError(ValueError):
    """Raised when recorder8 has not published a usable current state."""


def recorder_state_path(data_root: Path, environment: dict[str, str] | None = None) -> Path:
    env = environment or os.environ
    explicit = env.get("GROOVEBOX_RECORDER8_STATE_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    runtime_root = env.get("GROOVEBOX_RUNTIME_DIR", "").strip()
    if runtime_root:
        return (Path(runtime_root).expanduser() / "recorder8/state.json").resolve()
    return (data_root / "run/recorder8/state.json").resolve()


def _track_index(value: Any, fallback: int = 0) -> int:
    try:
        return max(0, min(RECORDER_TRACK_COUNT - 1, int(value)))
    except (TypeError, ValueError):
        return fallback


def _number(value: Any, fallback: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return fallback
    return result if result == result and abs(result) != float("inf") else fallback


def _raw_track(raw: dict[str, Any], index: int) -> dict[str, Any]:
    tracks = raw.get("tracks")
    if not isinstance(tracks, list):
        return {}
    for track in tracks:
        if not isinstance(track, dict):
            continue
        try:
            source_index = int(track.get("index", -1))
        except (TypeError, ValueError):
            continue
        if source_index == index:
            return track
    return {}


def _envelopes(raw: dict[str, Any], selected_index: int) -> tuple[int, int, list[list[float]], list[list[float]]]:
    waveform = raw.get("waveform") if isinstance(raw.get("waveform"), dict) else {}
    waveform_index = _track_index(waveform.get("track", selected_index), selected_index)
    samples_per_point = max(1, int(_number(waveform.get("samplesPerPoint"), 1)))
    left: list[list[float]] = []
    right: list[list[float]] = []
    points = waveform.get("points") if isinstance(waveform.get("points"), list) else []
    for point in points:
        if not isinstance(point, list) or len(point) < 4:
            continue
        values = [max(-1.5, min(1.5, _number(value))) for value in point[:4]]
        left.append(values[:2])
        right.append(values[2:4])
    return waveform_index, samples_per_point, left, right


def normalise_recorder_state(raw: dict[str, Any]) -> dict[str, Any]:
    if raw.get("ready") is not True:
        raise RecorderStateError("recorder8 has not reported a ready OSC surface.")

    sample_rate = max(1.0, _number(raw.get("sampleRate"), 48000.0))
    selected_index = _track_index(raw.get("selectedTrack", 0))
    waveform_index, samples_per_point, left, right = _envelopes(raw, selected_index)
    tracks: list[dict[str, Any]] = []
    session_frames = 0

    for index in range(RECORDER_TRACK_COUNT):
        source = _raw_track(raw, index)
        length = max(0, int(_number(source.get("length"))))
        playhead = max(0, int(_number(source.get("playhead"))))
        trim_start = max(0, min(length, int(_number(source.get("trimStart")))))
        trim_end = max(trim_start, min(length, int(_number(source.get("trimEnd"), length))))
        session_frames = max(session_frames, length)
        tracks.append({
            "id": f"track-{index + 1}",
            "index": index,
            "frames": length,
            "duration_seconds": length / sample_rate,
            "selected": index == selected_index,
            "has_audio": length > 0,
            "playing": bool(source.get("playing")),
            "recording": bool(source.get("recording")),
            "overdubbing": bool(source.get("overdubbing")),
            "looping": bool(source.get("looping")),
            "playhead_frame": playhead,
            "playhead_ratio": min(1.0, playhead / length) if length else 0.0,
            "trim_start": trim_start,
            "trim_end": trim_end,
            "trim_start_ratio": trim_start / length if length else 0.0,
            "trim_end_ratio": trim_end / length if length else 1.0,
            "waveform_left": left if index == waveform_index else [],
            "waveform_right": right if index == waveform_index else [],
        })

    active = any(track["playing"] or track["recording"] or track["overdubbing"] for track in tracks)
    capturing = any(track["recording"] or track["overdubbing"] for track in tracks)
    return {
        "ready": True,
        "version": int(_number(raw.get("version"), 1)),
        "sample_rate": sample_rate,
        "updated_at_ms": int(_number(raw.get("updatedAtMs"))),
        "transport": {
            "playing": active,
            "recording": capturing,
            "loop_enabled": any(track["looping"] for track in tracks),
            "session_frames": session_frames,
            "session_seconds": session_frames / sample_rate,
            "selected_track_id": f"track-{selected_index + 1}",
            "selected_track_index": selected_index,
        },
        "waveform": {
            "track": waveform_index,
            "samples_per_point": samples_per_point,
            "point_count": max(len(left), len(right)),
        },
        "tracks": tracks,
    }


class RecorderTelemetry:
    """Expose the state file emitted by the already-running recorder8 binary."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    def state(self, *, require_fresh: bool = True) -> dict[str, Any]:
        try:
            stat = self.path.stat()
            if require_fresh and time.time() - stat.st_mtime > RECORDER_STATE_STALE_SECONDS:
                raise RecorderStateError("recorder8 telemetry is stale.")
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except RecorderStateError:
            raise
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise RecorderStateError("recorder8 telemetry is not available yet.") from exc
        if not isinstance(payload, dict):
            raise RecorderStateError("recorder8 telemetry is invalid.")
        return normalise_recorder_state(payload)

    def preview(self, track: int) -> dict[str, Any] | None:
        state = self.state()
        item = state["tracks"][_track_index(track)]
        if item["waveform_left"] or item["waveform_right"] or not item["has_audio"]:
            return {
                "track": item["index"],
                "occupied": item["has_audio"],
                "left": item["waveform_left"],
                "right": item["waveform_right"],
            }
        return None
