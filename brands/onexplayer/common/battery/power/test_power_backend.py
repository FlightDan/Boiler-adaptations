import asyncio
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
X2 = HERE.parents[2] / 'x2-mini' / 'current' / 'power' / 'battery_control.py'

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class PowerBackendTests(unittest.TestCase):
    def test_x2_telemetry_and_denied_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            module = self.stage_x2(Path(directory))
            battery = module.ROOT / 'BAT0'; battery.mkdir()
            for name, value in {'type': 'Battery', 'capacity': '82', 'status': 'Charging', 'power_now': '12300000'}.items():
                (battery / name).write_text(value)
            ac = module.ROOT / 'AC'; ac.mkdir(); (ac / 'online').write_text('1')
            result = module.status()
            self.assertEqual((result['capacity'], result['status'], result['power_now'], result['ac']), ('82', 'Charging', '12300000', True))
            self.assertFalse(result['charge_control_available'])
            self.assertIsNone(result['energy_now'])
            with self.assertRaisesRegex(RuntimeError, 'Charge control is not enabled') as error:
                module.set_value('charge_behaviour', 'auto')
            self.assertNotIn('sleep', str(error.exception))

    def stage_x2(self, directory):
        backend = directory / 'battery_control.py'
        shutil.copyfile(X2, backend)
        shutil.copyfile(HERE.parent / 'battery_control.py', directory / 'battery_charge_core.py')
        module = load(backend, 'x2_battery_test')
        module.ROOT = directory / 'power_supply'
        module.ROOT.mkdir()
        module.charge.BAT = module.ROOT / 'BAT0'
        module.DMI = directory / 'dmi'
        module.DMI.mkdir()
        return module

    def test_exact_x2_with_available_kernel_interfaces(self):
        with tempfile.TemporaryDirectory() as directory:
            module = self.stage_x2(Path(directory))
            (module.DMI / 'board_vendor').write_text('ONE-NETBOOK')
            (module.DMI / 'board_name').write_text('ONEXPLAYER X2Mini')
            battery = module.charge.BAT
            battery.mkdir()
            (battery / 'type').write_text('Battery')
            with patch.object(module.os, 'uname') as uname:
                uname.return_value.release = module.KERNEL
                self.assertFalse(module.status()['charge_control_available'])
                with self.assertRaisesRegex(RuntimeError, 'interfaces are unavailable'):
                    module.set_value('charge_control_end_threshold', 75)
                threshold = battery / 'charge_control_end_threshold'
                threshold.write_text('100')
                (battery / 'charge_behaviour').write_text('[auto] inhibit-charge')
                real_open = open
                def fixture_open(name, *args, **kwargs):
                    return real_open(Path(directory) / 'charge.lock', *args, **kwargs)
                with patch.object(module.charge, 'open', fixture_open, create=True):
                    self.assertTrue(module.status()['charge_control_available'])
                    self.assertEqual(module.set_value('charge_control_end_threshold', 75)['limit'], 75)
                    self.assertEqual(threshold.read_text().strip(), '75')
                    with self.assertRaises(ValueError):
                        module.set_value('charge_behaviour', 'inhibit-charge-awake')
                    uname.return_value.release = 'unmatched'
                    self.assertFalse(module.status()['charge_control_available'])
                    with self.assertRaisesRegex(RuntimeError, 'not enabled'):
                        module.set_value('charge_control_end_threshold', 70)
                    self.assertEqual(threshold.read_text().strip(), '75')

    def test_plugin_exposes_only_power_operations(self):
        class Battery:
            def status(self): return {'capacity': '82'}
            def set_value(self, name, value): return (name, value)
        class Loader:
            def exec_module(self, module):
                module.status = Battery().status
                module.set_value = Battery().set_value
        class Spec: loader = Loader()
        import types
        with patch('importlib.util.spec_from_file_location', return_value=Spec()), patch('importlib.util.module_from_spec', side_effect=lambda spec: types.ModuleType('battery')):
            plugin = load_plugin_without_loader_patch_conflict()
        async def verify():
            self.assertEqual(await plugin.get_status(), {'capacity': '82'})
            self.assertEqual(await plugin.set_limit(75), ('charge_control_end_threshold', 75))
            self.assertEqual(await plugin.set_mode('auto'), ('charge_behaviour', 'auto'))
            self.assertFalse(hasattr(plugin, 'get_sleep_status'))
            self.assertFalse(hasattr(plugin, 'set_sleep_policy'))
        asyncio.run(verify())

def load_plugin_without_loader_patch_conflict():
    namespace = {}
    exec(compile((HERE / 'battery-plugin-main.py').read_text(), 'battery-plugin-main.py', 'exec'), namespace)
    return namespace['Plugin']()

if __name__ == '__main__': unittest.main()
