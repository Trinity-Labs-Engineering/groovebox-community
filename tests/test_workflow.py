from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkflowTests(unittest.TestCase):
    def test_main_help_lists_readme_commands(self) -> None:
        result = subprocess.run([ROOT / "main.sh", "help"], text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0)
        for command in ("build", "run", "kill"):
            self.assertIn(command, result.stdout)

    def test_unknown_main_command_is_rejected(self) -> None:
        result = subprocess.run([ROOT / "main.sh", "definitely-not-a-command"], capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)

    def test_kill_dry_run_reads_only_manifest_pids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ui_manifest = root / "ui.json"
            audio_manifest = root / "audio.json"
            backend_manifest = root / "backend.json"
            ui_manifest.write_text(json.dumps({"processes": [{"name": "ui", "pid": 123}]}))
            backend_manifest.write_text(json.dumps({"processes": [{"name": "backend", "pid": 234}]}))
            audio_manifest.write_text(json.dumps({"processes": [{"name": "audio", "pid": 456}]}))
            environment = {
                **os.environ,
                "GROOVEBOX_KILL_DRY_RUN": "1",
                "GROOVEBOX_UI_PID_FILE": str(ui_manifest),
                "GROOVEBOX_BACKEND_PID_FILE": str(backend_manifest),
                "GROOVEBOX_AUDIO_PID_FILE": str(audio_manifest),
            }
            result = subprocess.run([ROOT / "bin/kill.sh"], env=environment, text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout.splitlines(), ["123", "234", "456"])


if __name__ == "__main__":
    unittest.main()
