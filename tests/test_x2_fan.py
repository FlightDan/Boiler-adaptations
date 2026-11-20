"""Regression tests for X2 fan telemetry when the RPM sensor is absent."""
import asyncio
import importlib.util
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FAN = ROOT/'brands/onexplayer/x2-mini/current/fan'

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value

class X2FanTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(sys.modules, {'fcntl': types.ModuleType('fcntl')}):
            self.fan = load('x2_fan_fixture', FAN/'fan.py')

    def test_missing_and_zero_rpm(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertIsNone(self.fan.rpm(path))
            (path/'fan1_input').write_text('0')
            self.assertEqual(self.fan.rpm(path), 0)
            (path/'fan1_input').write_text('bad')
            self.assertIsNone(self.fan.rpm(path))

    def test_unavailable_service_returns_coretemp(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.fan.CONFIG = Path(tmp)/'config.json'; self.fan.CONFIG.write_text('{"mode":"auto"}')
            self.fan.STATUS = Path(tmp)/'missing.json'; self.fan.temperature = lambda: 54.5
            fake_spec = types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=lambda _: None))
            spec = importlib.util.spec_from_file_location('x2_fan_plugin_fixture', FAN/'main.py')
            plugin = importlib.util.module_from_spec(spec)
            with mock.patch('importlib.util.spec_from_file_location', return_value=fake_spec), mock.patch('importlib.util.module_from_spec', return_value=self.fan):
                spec.loader.exec_module(plugin)
            result = asyncio.run(plugin.Plugin().get_status())
            self.assertEqual(result['status']['temperature'], 54.5)
            self.assertIn('error', result['status'])

if __name__ == '__main__': unittest.main()
