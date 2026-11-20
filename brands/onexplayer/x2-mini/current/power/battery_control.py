"""X2 battery telemetry and guarded access to the standard charge controls."""
import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location('battery_charge_core', Path(__file__).with_name('battery_charge_core.py'))
charge = module_from_spec(spec)
spec.loader.exec_module(charge)

ROOT = Path('/sys/class/power_supply')
DMI = Path('/sys/class/dmi/id')
KERNEL = '7.2.4-valve1-1-neptune-72-g5ab4af5e2eb9'


def device_matches():
    try:
        return (os.uname().release == KERNEL
                and (DMI / 'board_vendor').read_text().strip() == 'ONE-NETBOOK'
                and (DMI / 'board_name').read_text().strip() == 'ONEXPLAYER X2Mini')
    except OSError:
        return False


def status():
    if device_matches():
        try:
            return dict(charge.status(), charge_control_available=True)
        except (OSError, RuntimeError, ValueError):
            pass
    batteries = [path for path in sorted(ROOT.glob('*'))
                 if (path / 'type').is_file() and (path / 'type').read_text().strip() == 'Battery']
    bat = batteries[0] if batteries else ROOT / 'BAT0'
    result = {'charge_control_available': False, 'limit': 100, 'mode': 'auto'}
    for name in ('capacity', 'status', 'power_now', 'energy_now', 'energy_full'):
        try:
            result[name] = (bat / name).read_text().strip()
        except OSError:
            result[name] = None
    result['ac'] = any(path.read_text().strip() == '1' for path in ROOT.glob('*/online'))
    return result


def set_value(name, value):
    if not device_matches():
        raise RuntimeError('Charge control is not enabled for this X2 model')
    return dict(charge.set_value(name, value), charge_control_available=True)
