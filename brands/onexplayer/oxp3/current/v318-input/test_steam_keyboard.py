import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("steam_keyboard", Path(__file__).with_name("steam-keyboard.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture(guard=module.OLD):
    return b"unrelated-prefix" + module.START + b"before" + guard + module.CONTEXT + b"Zt.bChordInvoked;sr.MainRunningAppID;SetVirtualKeyboardVisible" + module.END + b"unrelated-suffix"


class SteamKeyboardTests(unittest.TestCase):
    def test_apply_check_restore_and_repeat_preserve_other_bytes(self):
        original = fixture()
        status, patched = module.transform(original, "apply")
        self.assertEqual(status, "applied")
        self.assertEqual(patched, original.replace(module.OLD, module.NEW))
        self.assertEqual(module.transform(patched, "check"), ("patched guard", patched))
        self.assertEqual(module.transform(patched, "apply"), ("already patched", patched))
        self.assertEqual(module.transform(patched, "restore"), ("restored", original))
        self.assertEqual(module.transform(original, "restore"), ("already original", original))

    def test_updated_unrelated_bytes_and_existing_private_hotfix(self):
        existing = fixture(module.NEW) + b"Steam update and independent D-pad changes"
        self.assertEqual(module.transform(existing, "apply"), ("already patched", existing))
        self.assertEqual(module.transform(existing, "restore")[1], existing.replace(module.NEW, module.OLD))
        updated = fixture() + b"updated unrelated Steam bytes"
        self.assertEqual(module.transform(updated, "apply")[1], updated.replace(module.OLD, module.NEW))

    def test_renamed_minifier_identifiers(self):
        original = fixture().replace(b"Zt", b"$message").replace(b"Wr.sc", b"Apps.id").replace(b"sr.", b"ui.").replace(b"pe.j3", b"env.g")
        status, patched = module.transform(original, "apply")
        self.assertEqual(status, "applied")
        self.assertIn(b"$message.bChordInvoked&&$message.nAppID===769&&ui.MainRunningAppID==null", patched)
        self.assertEqual(module.transform(patched, "apply"), ("already patched", patched))
        self.assertEqual(module.transform(patched, "restore"), ("restored", original))

    def test_unknown_or_ambiguous_handler_never_changes(self):
        cases = [b"new official behavior", fixture(b"if (official_new_guard) return;"),
                 fixture(module.OLD + module.OLD), fixture() + module.START,
                 fixture().replace(module.CONTEXT, b"other context"),
                 fixture().replace(b"SetVirtualKeyboardVisible", b"unknown"),
                 fixture(module.OLD.replace(b"!=Wr.sc", b"==Wr.sc"))]
        for data in cases:
            for action in ("check", "apply", "restore"):
                with self.subTest(data=data, action=action):
                    status, result = module.transform(data, action)
                    self.assertTrue(status.startswith("unsupported"))
                    self.assertEqual(result, data)

    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sp.js"
            path.write_bytes(fixture())
            data, original = module.read_snapshot(path)
            self.assertTrue(module.write_atomic(path, module.transform(data, "apply")[1], original))
            self.assertEqual(path.read_bytes(), fixture().replace(module.OLD, module.NEW))
            self.assertEqual([p.name for p in path.parent.iterdir()], ["sp.js"])

    def test_steam_update_before_replace_is_not_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sp.js"
            path.write_bytes(fixture())
            data, original = module.read_snapshot(path)
            updated = b"new Steam version"
            replacement = Path(directory) / "replacement"
            replacement.write_bytes(updated)
            real_fsync = module.os.fsync
            def update_during_write(fd):
                real_fsync(fd)
                replacement.replace(path)
            with mock.patch.object(module.os, "fsync", side_effect=update_during_write):
                self.assertFalse(module.write_atomic(path, module.transform(data, "apply")[1], original))
            self.assertEqual(path.read_bytes(), updated)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["sp.js"])

    def test_restore_absent_and_unknown_without_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sp.js"
            with mock.patch.object(module, "ASSET", path), mock.patch.object(module.os, "geteuid", return_value=1000):
                self.assertEqual(module.main(["restore"]), 0)
                path.write_bytes(b"unknown official update")
                self.assertEqual(module.main(["restore"]), 0)
                path.write_bytes(b"unknown handler " + module.NEW)
                self.assertEqual(module.main(["restore"]), 2)


if __name__ == "__main__":
    unittest.main()
