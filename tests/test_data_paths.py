from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import data_paths
from backend.server import BackendContext


class DataPathTests(unittest.TestCase):
    def test_silent_fresh_root_and_sparse_restored_kit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = data_paths.prepare_data_root(Path(folder))
            self.assertEqual(list((root / "samples").iterdir()), [])
            self.assertEqual(list((root / "kits").iterdir()), [])
            (root / "samples/One.wav").touch()
            kit = {"type": "Kit", "samples": [
                {"slot": 3, "path": "samples/One.wav", "note": 51},
                {"slot": 7, "path": "samples/missing.wav"},
            ]}
            (root / "kits/old.json").write_text(json.dumps(kit))
            bridge = mock.Mock()
            context = BackendContext(root, bridge, start_midi=False)
            try:
                restored = context.load_kit("old.json")
                self.assertEqual(restored["samples"][3]["note"], 51)
                bridge.command.assert_any_call("sequencer", "sample_load", [3, str(root / "samples/One.wav")])
                for i in [0, 1, 2, 4, 5, 6, 7]:
                    bridge.command.assert_any_call("sequencer", "sample_clear", [i])
                self.assertEqual(json.loads((root / "kits/old.json").read_text()), kit)
            finally:
                context.close()


    def test_browser_downloads_follow_restored_data_root_and_preserve_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "groovebox"
            profile = root / "chromium-profile"
            data_paths.configure_browser_profile(root, profile)
            preferences = profile / "Default/Preferences"
            settings = json.loads(preferences.read_text())
            self.assertEqual(settings["download"]["default_directory"], str(root / "downloads"))
            self.assertTrue((root / "downloads").is_dir())
            settings["unrelated"] = {"keep": True}
            preferences.write_text(json.dumps(settings))
            restored = Path(temporary) / "restored"
            shutil.move(root, restored)
            profile = restored / "chromium-profile"
            data_paths.configure_browser_profile(restored, profile)
            settings = json.loads((profile / "Default/Preferences").read_text())
            self.assertEqual(settings["unrelated"], {"keep": True})
            self.assertEqual(settings["download"]["default_directory"], str(restored / "downloads"))
            self.assertEqual(settings["savefile"]["default_directory"], str(restored / "downloads"))
            self.assertFalse(settings["download"]["prompt_for_download"])

    def test_storage_precedence_matches_launchpad(self) -> None:
        self.assertEqual(data_paths.data_root({"ARTEMIS_HOUSTON_ROOT": "/archive/houston"}), Path("/archive/houston/data/groovebox"))
        self.assertEqual(data_paths.data_root({"HOUSTON_DATA_DIR": "/archive/data"}), Path("/archive/data/groovebox"))
        self.assertEqual(data_paths.data_root({"GROOVEBOX_DATA_DIR": "/custom", "HOUSTON_DATA_DIR": "/archive/data"}), Path("/custom"))
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "kiosk.env"
            config.touch()
            with mock.patch.object(data_paths, "ARTEMIS_CONFIG", config):
                self.assertEqual(data_paths.data_root({}), data_paths.ARTEMIS_DATA_ROOT)
                with mock.patch("data_paths.os.path.ismount", return_value=False):
                    with self.assertRaisesRegex(RuntimeError, "not mounted"):
                        data_paths.prepare_data_root(data_paths.ARTEMIS_DATA_ROOT)

    def test_migration_preserves_user_files_and_does_not_resurrect_deleted_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, target = Path(temporary) / "old", Path(temporary) / "new"
            for root in (source, target):
                (root / "samples").mkdir(parents=True)
            (source / "samples/kick.wav").write_bytes(b"old")
            (source / "samples/snare.wav").write_bytes(b"snare")
            (source / "samples/link.wav").symlink_to(source / "samples/snare.wav")
            (target / "samples/kick.wav").write_bytes(b"newer")
            (source / "kits").mkdir()
            (source / "kits/kit.json").write_text(json.dumps({"samples": [{"path": str(source / "samples/kick.wav")}]}))
            (source / "run").mkdir()
            (source / "run/audio-stack.json").write_text('{"processes": [{"pid": 123}]}')
            data_paths.prepare_data_root(target, source)
            self.assertEqual((target / "samples/kick.wav").read_bytes(), b"newer")
            self.assertEqual((target / "samples/snare.wav").read_bytes(), b"snare")
            self.assertFalse((target / "samples/link.wav").exists())
            self.assertFalse((target / "run/audio-stack.json").exists())
            self.assertEqual(json.loads((target / "kits/kit.json").read_text())["samples"][0]["path"], "samples/kick.wav")
            (target / "samples/snare.wav").unlink()
            data_paths.prepare_data_root(target, source)
            self.assertFalse((target / "samples/snare.wav").exists())
            self.assertEqual((source / "samples/kick.wav").read_bytes(), b"old")

    def test_old_checkout_references_resolve_to_persistent_content(self) -> None:
        paths = data_paths.AssetPaths(Path("/restored/groovebox"))
        for source in (str(data_paths.REPO_ROOT / "data/samples/kick.wav"), str(data_paths.ARTEMIS_DATA_ROOT / "samples/kick.wav"), "kick.wav"):
            self.assertEqual(paths.convert({"path": source}, portable=False)["path"], "/restored/groovebox/samples/kick.wav")
        self.assertEqual(paths.convert({"patchPath": "/usr/share/surge-xt/factory.fxp"}, portable=True)["patchPath"], "/usr/share/surge-xt/factory.fxp")

    def test_saved_kit_song_scene_and_state_recall_after_data_root_moves(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root, restored = Path(temporary) / "original", Path(temporary) / "restored"
            bridge = mock.Mock()
            def export(target, command, args):
                if target == "recorder" and command == "export":
                    path = Path(args[1])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"recorded-stereo-audio")
            bridge.command.side_effect = export
            context = BackendContext(root, bridge, start_midi=False)
            try:
                sample = context.library.store("sample", "kick.wav", b"kick-audio")
                kit = context.objects.create_kit({"name": "Archive Kit", "samples": [{"path": str(sample), "note": 36}]})
                replacement = context.library.store("sample", "kick.wav", b"different-kick")
                self.assertEqual(replacement.name, "kick (1).wav")
                self.assertEqual(sample.read_bytes(), b"kick-audio")
                second_kit = context.objects.create_kit({"name": "Another Kit", "samples": [{"path": str(replacement), "note": 36}]})
                song = context.save_song({"name": "Archive Song", "tracks": [{"occupied": True, "label": "Take"}]})
                context.performance.update_component("sequencer", {"lanes": [{"path": "kick.wav", "note": 36}], "steps": [{"lane": 0, "step": 0, "velocity": 100}], "bars": 1})
                scene = context.save_scene({"name": "Archive Scene"})
                self.assertEqual(json.loads((root / "kits" / kit["id"]).read_text())["samples"][0]["path"], "samples/kick.wav")
                for folder, object_id in (("songs", song["id"]), ("scenes", scene["id"])):
                    self.assertNotIn(str(root), (root / folder / object_id).read_text())
                self.assertNotIn(str(root), (root / "state/performance.json").read_text())
            finally:
                context.close()
            shutil.copytree(root, restored)
            shutil.rmtree(root)
            bridge.reset_mock()
            context = BackendContext(restored, bridge, start_midi=False)
            try:
                self.assertEqual(context.performance.state()["components"]["sequencer"]["lanes"][0]["path"], str(restored / "samples/kick.wav"))
                context.load_kit(kit["id"])
                self.assertEqual((restored / "samples/kick.wav").read_bytes(), b"kick-audio")
                context.load_kit(second_kit["id"])
                self.assertEqual((restored / "samples/kick (1).wav").read_bytes(), b"different-kick")
                context.load_song(song["id"])
                context.load_scene(scene["id"])
                loads = [call.args for call in bridge.command.call_args_list if call.args[1] in {"sample_load", "sequence_load", "import"}]
                self.assertGreaterEqual(len(loads), 5)
                for _, _, args in loads:
                    path = Path(args[-1])
                    self.assertTrue(path.is_relative_to(restored), path)
                    self.assertTrue(path.is_file(), path)
                duplicate = context.objects.duplicate("song", song["id"])
                self.assertTrue(Path(duplicate["tracks"][0]["path"]).is_file())
            finally:
                context.close()


if __name__ == "__main__":
    unittest.main()
