"""ALSA codec gain controls exposed by the Groovebox system menu."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any


ALSA_TIMEOUT_SECONDS = 2.0
DEFAULT_RAW_MIN = 0
DEFAULT_RAW_MAX = 255

CHANNELS = (
    {"id": "output-1", "name": "Output 1", "direction": "output", "alsa_control": "OUT1 Volume"},
    {"id": "output-2", "name": "Output 2", "direction": "output", "alsa_control": "OUT2 Volume"},
    {"id": "input-1", "name": "Input 1", "direction": "input", "alsa_control": "IN1 Volume"},
    {"id": "input-2", "name": "Input 2", "direction": "input", "alsa_control": "IN2 Volume"},
)
CHANNEL_BY_ID = {channel["id"]: channel for channel in CHANNELS}


class MixerError(RuntimeError):
    """Raised when the hardware mixer cannot be queried or updated."""


class AlsaMixer:
    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root

    @staticmethod
    def card() -> str:
        return (
            os.getenv("ARTEMIS_CS4282P_CARD", "").strip()
            or os.getenv("GROOVEBOX_CS4282P_CARD", "").strip()
            or "CS4282P"
        )

    @staticmethod
    def _command() -> str:
        command = shutil.which("amixer")
        if not command:
            raise MixerError("amixer is unavailable; cannot control the audio codec gains.")
        return command

    @classmethod
    def _run(cls, *args: str) -> str:
        try:
            result = subprocess.run(
                [cls._command(), "-c", cls.card(), *args],
                capture_output=True,
                check=False,
                text=True,
                timeout=ALSA_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise MixerError("Timed out while communicating with the audio codec.") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or f"exit status {result.returncode}").strip()
            raise MixerError(f"Unable to update audio codec gain: {detail}")
        return result.stdout

    @staticmethod
    def _parse_level(output: str, control_name: str) -> dict[str, int | float]:
        range_match = re.search(r"\bmin=(-?\d+),max=(-?\d+)", output)
        value_match = re.search(r"^\s*:\s*values=(-?\d+)", output, flags=re.MULTILINE)
        raw_min = int(range_match.group(1)) if range_match else DEFAULT_RAW_MIN
        raw_max = int(range_match.group(2)) if range_match else DEFAULT_RAW_MAX
        if not value_match:
            raise MixerError(f"amixer returned no level for {control_name!r}.")
        raw_value = max(raw_min, min(raw_max, int(value_match.group(1))))
        raw_span = max(1, raw_max - raw_min)
        return {
            "rawValue": raw_value,
            "rawMin": raw_min,
            "rawMax": raw_max,
            "level": round(((raw_value - raw_min) / raw_span) * 100),
        }

    def _channel_status(self, channel: dict[str, str]) -> dict[str, Any]:
        control_name = channel["alsa_control"]
        parsed = self._parse_level(self._run("cget", f"name={control_name}"), control_name)
        return {**channel, **parsed}

    def status(self) -> dict[str, Any]:
        return {
            "card": self.card(),
            "channels": [self._channel_status(channel) for channel in CHANNELS],
        }

    def set_level(self, channel_id: str, level: Any) -> dict[str, Any]:
        channel = CHANNEL_BY_ID.get(channel_id)
        if channel is None:
            raise ValueError("Unknown mixer channel")
        try:
            percent = float(level)
        except (TypeError, ValueError) as exc:
            raise ValueError("Mixer level must be a number") from exc
        percent = max(0.0, min(100.0, percent))
        control_name = channel["alsa_control"]
        current = self._parse_level(self._run("cget", f"name={control_name}"), control_name)
        raw_value = round(current["rawMin"] + (percent / 100.0) * (current["rawMax"] - current["rawMin"]))
        output = self._run("cset", f"name={control_name}", str(raw_value))
        # Some amixer variants only acknowledge the write without echoing the
        # control metadata. In that case the requested native value is exact.
        if "values=" not in output:
            applied = {**current, "rawValue": raw_value, "level": round(percent)}
        else:
            applied = self._parse_level(output, control_name)
        return {**channel, **applied, "requestedLevel": round(percent)}
