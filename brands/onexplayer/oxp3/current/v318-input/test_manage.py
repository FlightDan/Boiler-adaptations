# SPDX-License-Identifier: AGPL-3.0-or-later
"""Temporary-file integration tests for the Linux adaptation lifecycle."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("oxp3_management", Path(__file__).with_name("manage.py"))
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


def checksums(data):
    return "".join(f"{m.sha(raw)}  {name}\n" for name, raw in sorted(data.items())).encode()


class Management(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bundle, self.installed = self.root / "bundle", self.root / "installed"
        self.units, self.input = self.root / "units", self.root / "input"
        self.units.mkdir()
        self.bundle.mkdir()
        self.input.mkdir()
        self.old = {name: ("previous " + name).encode() for name in m.RUNTIME_FILES[:-1]}
        self.old["SHA256SUMS"] = checksums(self.old)
        self.old_receipt = m.sha(self.old["SHA256SUMS"])
        m.write_files(self.input, self.old)
        self.new = {name: ("next " + name).encode() for name in m.RUNTIME_FILES[:-1]}
        self.new["SHA256SUMS"] = checksums(self.new)
        self.current = m.sha(self.new["SHA256SUMS"])
        files = {name: name.encode() for name in m.FILES if not name.startswith("input/")}
        files.update({f"input/{name}": raw for name, raw in self.new.items()})
        self.manifest = checksums(files)
        m.write_files(self.bundle, {**files, "SHA256SUMS": self.manifest})
        self.receipt = hashlib.sha256(self.manifest).hexdigest()
        self.actions = []
        self.active = self.old_receipt
        changes = dict(MANAGED=self.installed, USER_UNITS=self.units, INPUT=self.input,
                       PRIOR_RECEIPTS={self.old_receipt}, running_driver=self.running,
                       driver_install=self.install_driver, driver_restore=self.remove_driver,
                       system=self.record_system, user_manager=self.record_user, ui_action=self.steam)
        patcher = patch.multiple(m, **changes)
        patcher.start()
        self.addCleanup(patcher.stop)
        account = patch.object(m.pwd, "getpwnam")
        account.start()
        self.addCleanup(account.stop)

    def steam(self, mode):
        self.actions.append(("steam", mode))
        return 0

    def record_system(self, *args):
        self.actions.append(("system", *args))

    def record_user(self, *args):
        self.actions.append(("user", *args))

    def install_driver(self, payload):
        self.active, data = m.input_snapshot(payload)
        self.input.mkdir()
        m.write_files(self.input, data)

    def remove_driver(self, expected):
        m.input_snapshot(self.input, expected)
        for file in self.input.iterdir():
            file.unlink()
        self.input.rmdir()
        self.active = None

    def running(self, expected):
        self.assertEqual(self.active, expected)
        return "inputplumber-gyro"

    def test_install_status_remove_restores_previous_driver(self):
        self.assertEqual(m.install(self.bundle, self.receipt), 0)
        self.assertEqual(self.active, self.current)
        self.assertEqual(m.status(), 0)
        self.assertEqual(m.install(self.bundle, self.receipt), 0)
        self.assertEqual(m.remove(), 0)
        self.assertEqual(m.input_snapshot(self.input, self.old_receipt)[1], self.old)
        self.assertEqual(list(self.units.iterdir()), [])
        self.assertEqual([step for step in self.actions if step == ("steam", "apply")], [("steam", "apply")])

    def test_fresh_and_temporarily_missing_steam_asset(self):
        self.remove_driver(self.old_receipt)
        with patch.object(m, "ui_action", lambda action: 2 if action == "apply" else 0):
            self.assertEqual(m.install(self.bundle, self.receipt), 0)
            self.assertEqual(m.remove(), 0)
        self.assertFalse(self.input.exists())

    def test_tampered_package_cannot_modify_installed_driver(self):
        (self.bundle / "steam-keyboard.py").write_text("changed")
        with self.assertRaisesRegex(ValueError, "package member mismatch"):
            m.install(self.bundle, self.receipt)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.active, self.old_receipt)

    def test_failed_unit_activation_rolls_back_driver_and_files(self):
        def broken(*args):
            if args[:2] == ("--global", "enable"):
                raise OSError("test failure")
        with patch.object(m, "system", broken):
            with self.assertRaisesRegex(OSError, "test failure"):
                m.install(self.bundle, self.receipt)
        self.assertEqual(self.active, self.old_receipt)
        self.assertFalse(self.installed.exists())
        self.assertEqual(list(self.units.iterdir()), [])

    def test_failed_active_user_manager_blocks_install_and_restores(self):
        def unavailable(*args):
            if args[0] == "start":
                raise m.subprocess.CalledProcessError(1, ["systemctl", "--user", *args])
        with patch.object(m, "user_manager", unavailable):
            with self.assertRaises(m.subprocess.CalledProcessError):
                m.install(self.bundle, self.receipt)
        self.assertEqual(self.active, self.old_receipt)
        self.assertFalse(self.installed.exists())

    def test_user_unit_edit_stops_removal_before_changes(self):
        m.install(self.bundle, self.receipt)
        (self.units / m.UNITS[0]).write_text("edit")
        before = self.actions.copy()
        with self.assertRaisesRegex(ValueError, "user unit changed"):
            m.remove()
        self.assertEqual(self.actions, before)
        self.assertEqual(self.active, self.current)


if __name__ == "__main__":
    unittest.main()
