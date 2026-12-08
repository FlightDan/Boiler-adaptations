# SPDX-License-Identifier: AGPL-3.0-or-later
"""Isolated tests for the temporary OP3 diagnostic."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('boot_test', Path(__file__).with_name('boot-test.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


def sums(data):
    return ''.join(f'{b.m.sha(raw)}  {name}\n' for name, raw in sorted(data.items())).encode()


class BootTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.bundle = root / 'bundle'
        self.bundle.mkdir()
        self.runtime = root / 'run/boiler-oxp3-input-boot-test'
        self.drop = root / 'run/systemd/system/inputplumber.service.d/zzz-boiler-oxp3-v318-boot-test.conf'
        self.managed = root / 'managed'
        payload = {name: name.encode() for name in b.FILES if name != 'input/SHA256SUMS'}
        payload['input/SHA256SUMS'] = sums({name: payload['input/' + name] for name in b.m.RUNTIME_FILES[:-1]})
        manifest = sums(payload)
        b.m.write_files(self.bundle, {**payload, 'SHA256SUMS': manifest})
        self.receipt = b.m.sha(manifest)
        self.calls = []
        patcher = patch.multiple(b, RUNTIME=self.runtime, DROP=self.drop,
                                 baseline=lambda: 'stock', ready=lambda flavor: self.calls.append(('ready', flavor)),
                                 restart=lambda: self.calls.append(('restart',)))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(b.m, 'MANAGED', self.managed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_install_remove_stays_in_run(self):
        self.assertEqual(b.install(self.bundle, self.receipt), 0)
        self.assertEqual(self.drop.read_bytes(), b.drop_bytes('stock'))
        self.assertEqual(b.status(), 0)
        self.assertEqual(b.remove(), 0)
        self.assertFalse(self.drop.exists())
        self.assertFalse(self.runtime.exists())
        self.assertEqual(self.calls, [('restart',), ('ready', 'stock'), ('ready', 'stock'), ('restart',)])

    def test_restart_failure_removes_override_and_restarts_original(self):
        def restart():
            self.calls.append(('restart', self.drop.exists()))
            if self.drop.exists():
                raise RuntimeError('restart failed')
        with patch.object(b, 'restart', restart):
            with self.assertRaisesRegex(RuntimeError, 'restart failed'):
                b.install(self.bundle, self.receipt)
        self.assertEqual(self.calls, [('restart', True), ('restart', False)])
        self.assertFalse(self.drop.exists())
        self.assertFalse(self.runtime.exists())

    def test_readiness_failure_rolls_back(self):
        with patch.object(b, 'ready', side_effect=ValueError('not ready')):
            with self.assertRaisesRegex(ValueError, 'not ready'):
                b.install(self.bundle, self.receipt)
        self.assertEqual(self.calls, [('restart',), ('restart',)])
        self.assertFalse(self.drop.exists())
        self.assertFalse(self.runtime.exists())

    def test_unknown_old_install_is_untouched(self):
        self.managed.mkdir()
        (self.managed / 'SHA256SUMS').write_bytes(b'unknown')
        with patch.object(b.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'unknown installed'):
                b.install(self.bundle, self.receipt)
            with self.assertRaisesRegex(ValueError, 'unknown installed'):
                b.remove()
            run.assert_not_called()
        self.assertFalse(self.drop.exists())
        self.assertFalse(self.runtime.exists())

    def test_exact_old_manifest_still_requires_complete_verified_ownership(self):
        self.managed.mkdir()
        (self.managed / 'SHA256SUMS').write_bytes(b'exact receipt fixture')
        with patch.object(b, 'OLD_RECEIPT', b.m.sha(b'exact receipt fixture')):
            with patch.object(b.subprocess, 'run') as run:
                with self.assertRaises((ValueError, FileNotFoundError)):
                    b.remove()
                run.assert_not_called()

    def test_exact_old_cleanup_uses_helper_without_reacquiring_lock(self):
        self.managed.mkdir()
        manifest = b'known fixture'
        (self.managed / 'SHA256SUMS').write_bytes(manifest)
        helper = b.m.read_regular(b.HERE / 'manage.py')
        content = {'manage.py': helper}
        state = {'current': 'runtime receipt'}
        with patch.object(b, 'OLD_RECEIPT', b.m.sha(manifest)), \
             patch.object(b.m, 'collect', return_value=(content, manifest)), \
             patch.object(b.m, 'installed_content', return_value=(content, state)), \
             patch.object(b.m, 'check_units'), \
             patch.object(b.m, 'input_snapshot') as snapshot, \
             patch.object(b.m, 'remove') as remove, \
             patch.object(b.subprocess, 'run') as run:
            self.assertTrue(b.old_cleanup())
            snapshot.assert_called_once_with(b.m.INPUT, state['current'])
            remove.assert_called_once_with()
            run.assert_not_called()

    def test_changed_old_helper_stops_cleanup(self):
        self.managed.mkdir()
        manifest = b'known fixture'
        (self.managed / 'SHA256SUMS').write_bytes(manifest)
        content = {'manage.py': b'different old helper'}
        state = {'current': 'runtime receipt'}
        with patch.object(b, 'OLD_RECEIPT', b.m.sha(manifest)), \
             patch.object(b.m, 'collect', return_value=(content, manifest)), \
             patch.object(b.m, 'installed_content', return_value=(content, state)), \
             patch.object(b.m, 'check_units'), \
             patch.object(b.m, 'input_snapshot'), \
             patch.object(b.m, 'remove') as remove:
            with self.assertRaisesRegex(ValueError, 'old manager differs'):
                b.old_cleanup()
            remove.assert_not_called()

    def test_tampered_manifest_member_never_changes_system(self):
        (self.bundle / 'input/inputplumber-stock').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'member mismatch'):
            b.install(self.bundle, self.receipt)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.runtime.exists())


if __name__ == '__main__':
    unittest.main()
