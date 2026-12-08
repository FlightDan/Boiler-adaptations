"""The diagnostic builder must bind its inputs to a clean canonical commit."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ['BOILER_INSTALLER_ROOT']).resolve()
sys.path.insert(0, str(ROOT))
from protocol.resource_pool import decoder
from scripts.trusted_git import resolve_git_executable

spec = importlib.util.spec_from_file_location('input_model_builder', Path(__file__).with_name('build-toon-model.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        self.git = resolve_git_executable()
        def git(*args):
            subprocess.check_call([self.git, '-C', str(self.repo), *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.git_run = git
        git('init', '-q')
        git('config', 'user.name', 'Synthetic test')
        git('config', 'user.email', 'test@example.invalid')
        git('remote', 'add', 'origin', 'https://github.com/FlightDan/Boiler-adaptations.git')
        folder = self.repo / 'brands/onexplayer/oxp3/current/v318-input'
        folder.mkdir(parents=True)
        raw = b'synthetic input\n'
        sha = hashlib.sha256(raw).hexdigest()
        files = []
        inputs = []
        for index, (target, mode) in enumerate(builder.STARTUP_TARGETS.items()):
            source = builder.PREFIX + str(index)
            files.append(dict(source=source, target=target, size=len(raw), sha256=sha, mode=mode))
            inputs.append(dict(origin='canonical', path='test-input', source=source, size=len(raw), sha256=sha))
        lock = dict(schema_version=1, kind='Oxp3ControllerInputModelLock', version='2026.12.08.2-localtest.controller-input',
            base_brand={}, inputs=inputs)
        lock_raw = json.dumps(lock).encode()
        (folder / 'model-package-lock.json').write_bytes(lock_raw)
        component = dict(schema_version=1, kind='ComponentManifest', id=builder.IDENTITY, version='1.0.0',
            default=True, optional=True, requires=['oxp3:legacy-adaptation'], conflicts=[], hooks={},
            files=files)
        (folder / 'model-install.json').write_text(json.dumps(component))
        (self.repo / 'test-input').write_bytes(raw)
        guide = dict(package=dict(definitions=[dict(id=builder.IDENTITY, source='adaptations/brands/onexplayer/oxp3/current/v318-input/model-install.json',
            lock='adaptations/brands/onexplayer/oxp3/current/v318-input/model-package-lock.json', sha256=hashlib.sha256(lock_raw).hexdigest())]))
        (self.repo / 'devices/onexplayer').mkdir(parents=True)
        (self.repo / builder.GUIDE).write_text(decoder().dumps(guide), encoding='utf-8')
        git('add', '.')
        git('commit', '-qm', 'Synthetic fixture')

    def call(self):
        return builder.build(ROOT, self.repo / 'brand.zip', self.repo, self.repo / 'upstream.tar',
            Path(self.tmp.name) / 'out.zip', self.git, checkout=self.repo)

    def test_clean_committed_definition_reaches_base_import(self):
        # A deliberately invalid base shows that TOON, lock and component passed first.
        with self.assertRaises(KeyError):
            self.call()

    def test_uncommitted_input_is_rejected(self):
        (self.repo / 'test-input').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checkout must be clean'):
            self.call()

    def test_changed_lock_without_updated_toon_is_rejected(self):
        path = self.repo / 'brands/onexplayer/oxp3/current/v318-input/model-package-lock.json'
        path.write_bytes(path.read_bytes() + b' ')
        self.git_run('add', '.')
        self.git_run('commit', '-qm', 'Alter lock without TOON')
        with self.assertRaisesRegex(ValueError, 'TOON definition lock mismatch'):
            self.call()


if __name__ == '__main__':
    unittest.main()
