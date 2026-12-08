# SPDX-License-Identifier: AGPL-3.0-or-later
"""Isolated supervision tests for the OP3 controller launcher."""
import hashlib
import importlib.util
import os
from pathlib import Path
import signal
import socket
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('persistent_launch', Path(__file__).with_name('persistent-launch.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
real_matches = m.matches


class Child:
    def __init__(self, pid, exit_code=None):
        self.pid = pid
        self.returncode = exit_code
        self.signals = []
    def poll(self):
        return self.returncode
    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 1
        return self.returncode
    def terminate(self):
        self.returncode = -15
    def kill(self):
        self.returncode = -9
    def send_signal(self, number):
        self.signals.append(number)
        self.returncode = -number


class Launcher(unittest.TestCase):
    def setUp(self):
        self.first, self.second = Child(101), Child(202)
        self.handlers = {}
        self.events = []
        self.patches = [
            patch.object(m, 'eligible', return_value=True),
            patch.object(m, 'original', return_value=m.STOCK),
            patch.object(m, 'matches', return_value=True),
            patch.object(m.os, 'access', return_value=True),
            patch.object(m, 'notify_ready', side_effect=lambda: self.events.append('ready')),
            patch.object(m.subprocess, 'Popen', side_effect=[self.first, self.second]),
            patch.object(m.signal, 'signal', side_effect=lambda sig, fn: self.handlers.update({sig: fn})),
            patch.object(m.time, 'sleep'),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_ready_candidate_late_exit_then_ready_fallback(self):
        def owner(pid):
            self.events.append(('owner', pid))
            return True
        with patch.object(m, 'bus_owner', side_effect=owner):
            self.assertEqual(m.launch(), 1)
        self.assertEqual(self.events, [('owner', 101), 'ready', ('owner', 202), 'ready'])
        self.assertEqual(m.subprocess.Popen.call_args_list[0].args, ([str(m.ROOT / 'inputplumber-stock')],))
        self.assertEqual(m.subprocess.Popen.call_args_list[1].args, ([str(m.STOCK)],))

    def test_gyro_uses_verified_original_and_module(self):
        with patch.object(m, 'original', return_value=m.OLD_LAUNCH), \
             patch.object(m.Path, 'is_dir', return_value=True), \
             patch.object(m, 'bus_owner', return_value=True):
            m.launch()
        self.assertEqual(m.subprocess.Popen.call_args_list[0].args, ([str(m.ROOT / 'inputplumber-gyro')],))
        self.assertEqual(m.subprocess.Popen.call_args_list[1].args, ([str(m.OLD_LAUNCH)],))

    def test_missing_candidate_starts_fallback_without_premature_ready(self):
        with patch.object(m, 'matches', return_value=False), \
             patch.object(m, 'bus_owner', side_effect=lambda pid: self.events.append(('owner', pid)) or True):
            m.launch()
        self.assertEqual(self.events, [('owner', 101), 'ready'])
        self.assertEqual(m.subprocess.Popen.call_count, 1)
        self.assertEqual(m.subprocess.Popen.call_args.args, ([str(m.STOCK)],))

    def test_early_candidate_exit_only_fallback_notifies(self):
        self.first.returncode = 1
        with patch.object(m, 'bus_owner', return_value=True):
            m.launch()
        self.assertEqual(self.events, ['ready'])
        self.assertEqual(m.subprocess.Popen.call_count, 2)

    def test_both_hang_and_no_notify(self):
        with patch.object(m, 'bus_owner', return_value=False), \
             patch.object(m.time, 'monotonic', side_effect=[0, 9, 10, 36]):
            self.assertEqual(m.launch(), 1)
        self.assertEqual(self.first.returncode, -15)
        self.assertEqual(self.second.returncode, -15)
        self.assertEqual(self.events, [])

    def test_sigterm_forwards_and_never_falls_back(self):
        def owner(_pid):
            self.handlers[signal.SIGTERM](signal.SIGTERM, None)
            return False
        with patch.object(m, 'bus_owner', side_effect=owner):
            self.assertEqual(m.launch(), 0)
        self.assertEqual(self.first.signals, [signal.SIGTERM])
        self.assertEqual(m.subprocess.Popen.call_count, 1)
        self.assertEqual(self.events, [])

    def test_bus_listing_requires_matching_pid(self):
        with patch.object(m.subprocess, 'check_output', return_value='org.shadowblip.InputPlumber 52 inputplumber user :1.2 unit - -\n'):
            self.assertTrue(m.bus_owner(52))
            self.assertFalse(m.bus_owner(53))

    def test_digest_rejects_missing_and_changed_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'candidate'
            digest = hashlib.sha256(b'original').hexdigest()
            self.assertFalse(real_matches(target, digest))
            target.write_bytes(b'original')
            self.assertTrue(real_matches(target, digest))
            target.write_bytes(b'changed')
            self.assertFalse(real_matches(target, digest))


class Notify(unittest.TestCase):
    def test_notify_sends_ready_to_unix_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            address = str(Path(directory) / 'notify.sock')
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
                listener.bind(address)
                listener.settimeout(1)
                with patch.dict(os.environ, {'NOTIFY_SOCKET': address}):
                    m.notify_ready()
                self.assertEqual(listener.recv(100), b'READY=1')


if __name__ == '__main__':
    unittest.main()
