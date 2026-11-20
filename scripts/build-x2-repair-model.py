"""Build a local X2 repair overlay from an explicitly pinned package and module.

The checkout must have a refreshed canonical source inventory. No hardware is accessed.
"""
import argparse
import importlib.util
import hashlib
import json
from pathlib import Path
import sys

spec = importlib.util.spec_from_file_location('x2_builder', Path(__file__).with_name('build-x2-complete.py'))
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
BASE = 'f8008b6cf7d557f2348c896cf8d7f6114e1f6f72fde72b7c7ccf46307a00cdaa'
VERSION = '2026.11.21.12-localtest.x2-repair'
MODULE_LOCK = 'brands/onexplayer/x2-mini/current/fan/module-lock.json'
PREFIX = 'payload/legacy/integration/'
SOURCES = {
 'var/lib/oxp3-fan/fan.py': ('oxp3-fan', 'brands/onexplayer/x2-mini/current/fan/fan.py'),
 'home/deck/homebrew/plugins/OXP3-Fan/main.py': ('oxp3-fan', 'brands/onexplayer/x2-mini/current/fan/main.py'),
 'var/lib/oxp3-battery/battery_control.py': ('charging', 'brands/onexplayer/x2-mini/current/power/battery_control.py'),
}
CORE = 'brands/onexplayer/common/battery/battery_control.py'

def build(base, module, module_sha256, fte_module, output, root, adaptations):
    base, module, root, adaptations = map(lambda x: Path(x).absolute(), (base, module, root, adaptations))
    sys.path.insert(0, str(root))
    from protocol.manifest import validate_package
    from components.x2_efi_provider import verify as verify_efi
    from maintenance.updates import _version_key
    old = validate_package(base, expected_manifest_sha256=BASE)
    b.require(old['id'] == 'device:x2-mini' and _version_key(VERSION) > _version_key(old['version']), 'Unexpected X2 base/version')
    verify_efi(base, root/'components/x2_efi_provider.lock.json')
    source_index = b.document(b.regular(adaptations, 'model-source-files.json').read_bytes())
    rows = {r['path']:r for r in source_index['files']}
    b.require(len(rows) == len(source_index['files']), 'Duplicate source inventory')
    def source(name):
        raw = b.regular(adaptations, name).read_bytes(); row = rows[name]
        b.require(len(raw) == row['size'] and b.sha(adaptations/name) == row['sha256'], 'Source inventory mismatch: '+name)
        return raw
    lock_raw = source(MODULE_LOCK)
    module_lock = b.document(lock_raw)
    b.require(module_lock.get('schema_version') == 1 and module_lock.get('kind') == 'X2FanModuleBuildInput', 'Invalid X2 module lock')
    b.require(module_lock['kernel'] == '7.2.4-valve1-1-neptune-72-g5ab4af5e2eb9' and module_sha256 == module_lock['module']['sha256'], 'Wrong module lock or requested digest')
    data = b.regular(module.parent, module.name).read_bytes()
    b.require(data.startswith(b'\x7fELF') and len(data) == module_lock['module']['size'] and hashlib.sha256(data).hexdigest() == module_sha256, 'Module pin mismatch or not ELF')
    patch = source(module_lock['patch']['path'])
    b.require(len(patch) == module_lock['patch']['size'] and hashlib.sha256(patch).hexdigest() == module_lock['patch']['sha256'], 'Patch lock mismatch')
    license_data = source(module_lock['license']['path'])
    integration_name = PREFIX+'manifest.json'
    integration = b.document(b.regular(base, integration_name).read_bytes())
    changes = {}
    for target, (group, name) in SOURCES.items():
        matches = [r for r in integration[group]['files'] if r['target'] == target]
        b.require(len(matches) == 1, 'Expected one integration target: '+target)
        changes[PREFIX+matches[0]['source']] = source(name)
    module_targets = []
    for target in ('var/lib/oxp3-fan/oxpec.ko', 'usr/lib/modules/7.2.4-valve1-1-neptune-72-g5ab4af5e2eb9/updates/oxpec.ko'):
        matches = [r for r in integration['fan-driver']['files'] if r['target'] == target]
        b.require(len(matches) == 1, 'Expected one fan module target: '+target)
        module_targets.append(matches[0])
    b.require([row['source'] for row in module_targets] == ['fan-driver/000.bin', 'fan-driver/001.bin'], 'Unexpected original module sources')
    module_targets[1]['source'] = module_targets[0]['source']
    changes[PREFIX+module_targets[0]['source']] = data
    removed = {PREFIX+'fan-driver/001.bin'}
    changes['x2-fan/evidence/module-lock.json'] = lock_raw
    changes['x2-fan/evidence/x2-mini-dmi.patch'] = patch
    changes['x2-fan/licenses/GPL-2.0.txt'] = license_data
    new_source = 'charging/x2-battery-charge-core.bin'
    b.require(not any(r['target'] == 'var/lib/oxp3-battery/battery_charge_core.py' or r['source'] == new_source for r in integration['charging']['files']), 'Battery core already present')
    integration['charging']['files'].append(dict(target='var/lib/oxp3-battery/battery_charge_core.py', source=new_source, mode=420, user=False))
    integration['charging']['version'] = VERSION
    changes[PREFIX+new_source] = source(CORE)
    changes[integration_name] = b.encoded(integration)
    fte_spec = importlib.util.spec_from_file_location('x2_fingerprint_overlay', b.regular(adaptations, 'scripts/build-fingerprint-overlay.py'))
    fte = importlib.util.module_from_spec(fte_spec); fte_spec.loader.exec_module(fte)
    payload = fte.fte3600_payload(fte_module)
    b.require(not set(payload).intersection(r['path'] for r in old['files']), 'FTE payload already present')
    changes.update({name: entry[0] for name, entry in payload.items()})
    output = b.output_path(output, (base, module.parent, root, adaptations))
    directory = output/'package'; directory.mkdir(parents=True)
    originals = {r['path']:r for r in old['files']}
    for name,row in originals.items():
        if name not in removed: b.copy_approved(b.regular(base,name), directory/name,row)
    for name, raw in changes.items():
        dest = directory/name; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(raw)
    metadata = b.document(b.encoded(old)); metadata['version'] = VERSION
    metadata['components'][0]['version'] = VERSION
    fingerprint = next(c for c in metadata['components'] if c['id'] == 'oxp3:fingerprint-unlock')
    fingerprint['version'] = VERSION
    for name, (raw, target, mode) in payload.items():
        if target is not None:
            b.require(not any(row['target'] == target for row in fingerprint['files']), 'FTE target already present')
            fingerprint['files'].append(dict(source=name, target=target, size=len(raw), sha256=hashlib.sha256(raw).hexdigest(), mode=mode))
    cap = next(c for c in metadata['legacy_capabilities'] if c['id'] == 'oxp3:charging')
    cap['targets'] = [r['target'] for r in integration['charging']['files']]
    cap['payload_version'] = VERSION
    cap['name'] = {'en':'Battery telemetry and guarded charging controls', 'zh':'电池状态与受保护充电控制'}
    cap['en'], cap['zh'] = cap['name']['en'], cap['name']['zh']
    cap['legacy_notes'] = 'Charging control requires the exact supported X2 identity, kernel and sysfs interface; hardware acceptance remains pending.'
    metadata['source']['x2_repair'] = {'base_manifest_sha256':BASE,'module_sha256':module_sha256,'source_inventory_sha256':b.sha(adaptations/'model-source-files.json')}
    inventory = b.inventory(directory); metadata['files'] = inventory; b.refresh_component_inventory(metadata, inventory)
    (directory/'manifest.json').write_bytes(b.encoded(metadata)); sha = b.sha(directory/'manifest.json')
    validate_package(directory, expected_manifest_sha256=sha); verify_efi(directory, root/'components/x2_efi_provider.lock.json')
    report = dict(kind='X2RepairOverlayVerification', version=VERSION, manifest_sha256=sha, base_manifest_sha256=BASE, module_sha256=module_sha256, changed=sorted(changes), removed=sorted(removed), hardware_acceptance=False, deployment_executed=False, official_release=False)
    (output/'verification.json').write_bytes(b.encoded(report)); return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('base','module','fte-module','output','project-root','adaptations-root'): p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--module-sha256',required=True); a=p.parse_args()
    print(json.dumps(build(a.base,a.module,a.module_sha256,a.fte_module,a.output,a.project_root,a.adaptations_root),indent=2))
if __name__ == '__main__': main()
