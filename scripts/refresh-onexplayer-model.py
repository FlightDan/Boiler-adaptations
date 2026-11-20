"""Refresh a pinned unsigned model package with canonical S4 and 8 W PL1 sources."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def stamp(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def build(base, anchor, checkout, commit, installer_root, output, version):
    base, checkout, installer_root, output = map(lambda p: Path(p).absolute(), (base, checkout, installer_root, output))
    sys.path.insert(0, str(installer_root))
    from protocol import validate_package
    from protocol.manifest import confined, validate_manifest
    from protocol.capability_gates import assert_gates
    from protocol.resource_pool import decoder
    from maintenance.updates import _version_key
    from components import oxp3_full_efi_provider, x2_efi_provider

    if output.exists() or any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in (output, *output.parents)):
        raise ValueError('Use a fresh unlinked output directory')
    if any(output.resolve().is_relative_to(p.resolve()) for p in (base, checkout, installer_root)):
        raise ValueError('Output must be outside source and base trees')
    if not re.fullmatch(r'[0-9a-f]{40}', commit) or not re.fullmatch(r'[0-9a-f]{64}', anchor):
        raise ValueError('Exact commit and base manifest SHA-256 are required')
    if not re.fullmatch(r'\d+(?:\.\d+){1,3}-localtest\.[A-Za-z0-9.-]+', version):
        raise ValueError('Use an explicit localtest version')
    git_exe = os.environ.get('BOILER_GIT_EXE')
    if not git_exe or not Path(git_exe).is_file():
        raise ValueError('BOILER_GIT_EXE must name the retained trusted Git executable')
    def git(*args):
        return subprocess.check_output([git_exe, '-c', 'safe.directory=' + checkout.as_posix(), '-C', str(checkout), *args], stderr=subprocess.PIPE)
    if git('remote', 'get-url', 'origin').decode().strip() != 'https://github.com/FlightDan/Boiler-adaptations.git' or git('cat-file', '-t', commit).strip() != b'commit':
        raise ValueError('Expected canonical repository and exact commit')
    def at(revision, name):
        return git('show', revision + ':' + name)
    entries = json.loads(at(commit, 'model-source-files.json'))['files']
    sources = {row['path']: row for row in entries}
    if len(sources) != len(entries):
        raise ValueError('Duplicate canonical inventory path')
    def locked(name):
        raw = at(commit, name)
        if sources[name] != dict(path=name, **stamp(raw)) or confined(checkout, name).read_bytes() != raw:
            raise ValueError('Canonical source inventory mismatch: ' + name)
        return raw
    manifest = validate_package(base, expected_manifest_sha256=anchor)
    if manifest.get('trust') != {'status': 'unsigned-development', 'official_release': False}:
        raise ValueError('Base must retain unsigned-development trust')
    if _version_key(version) <= _version_key(manifest['version']):
        raise ValueError('Candidate version must advance')
    providers = {'device:oxp3': oxp3_full_efi_provider, 'device:x2-mini': x2_efi_provider}
    if manifest['id'] not in providers:
        raise ValueError('Only OXP3 and X2 Mini are supported')
    provider = providers[manifest['id']]
    lock_file = installer_root / 'components' / (provider.__name__.rsplit('.', 1)[1] + '.lock.json')
    provider.verify(base, lock_file)
    assert_gates(manifest, 'base package')
    inventory = {row['path']: row for row in manifest['files']}
    components = {row['id']: row for row in manifest['components']}
    if len(inventory) != len(manifest['files']) or len(components) != len(manifest['components']):
        raise ValueError('Duplicate package member or component')
    legacy = components['oxp3:legacy-adaptation']
    if _version_key(version) <= _version_key(legacy['version']):
        raise ValueError('Legacy component version must advance')
    changed = {}
    model = manifest['id'].removeprefix('device:')
    guide = decoder(checkout).loads(locked('devices/onexplayer/' + model + '.toon').decode('utf-8'), strict=True)
    def choice(name):
        matches = [row for row in guide['components'] if row['id'] == name]
        if len(matches) != 1:
            raise ValueError('Expected one TOON component: ' + name)
        return matches[0]

    sleep = components['boiler:s2s4']
    fresh = json.loads(locked('common/sleep/install.json'))
    validate_manifest(fresh, 'ComponentManifest')
    selected = choice('s2s4')
    if fresh['id'] != sleep['id'] or 'common/sleep/install.json' not in selected['sources']:
        raise ValueError('TOON does not select expected S4 component')
    def bindings(rows):
        return {(row['source'], row['target'], row['mode']) for row in rows}
    if len(bindings(sleep['files'])) != len(sleep['files']) or len(bindings(fresh['files'])) != len(fresh['files']) or bindings(sleep['files']) != bindings(fresh['files']):
        raise ValueError('S4 source, target or mode bindings changed')
    for row in fresh['files']:
        name = row['source']
        if name not in selected['sources'] or name not in inventory:
            raise ValueError('S4 source is not selected by TOON: ' + name)
        raw = locked(name)
        if stamp(raw) != {key: row[key] for key in ('size', 'sha256')}:
            raise ValueError('S4 runtime differs from install manifest: ' + name)
        changed[name] = raw
    sleep['files'] = fresh['files']
    sleep['version'] = fresh['version']

    # Rebind inherited derivatives only after proving the old and new source
    # snapshots agree and the package still contains their locked outputs.
    source = manifest['source']
    enrollment = source['fingerprint_enrollment']
    old_enrollment = enrollment['commit']
    if not re.fullmatch(r'[0-9a-f]{40}', old_enrollment):
        raise ValueError('Missing enrollment producer commit')
    def unchanged(name, old):
        raw = locked(name)
        if at(old, name) != raw:
            raise ValueError('Inherited source changed: ' + name)
        return raw
    def same_package(name, raw):
        if name not in inventory or confined(base, name).read_bytes() != raw:
            raise ValueError('Inherited package bytes differ: ' + name)
    enroll_root = 'common/fingerprint/enrollment/'
    enrollment_lock = unchanged(enroll_root + 'source-lock.json', old_enrollment)
    same_package(enroll_root + 'source-lock.json', enrollment_lock)
    pins = json.loads(enrollment_lock)
    for path, name in enrollment['bridge'].items():
        data = unchanged(name, old_enrollment)
        if stamp(data) != pins['files'][Path(name).name]['output']:
            raise ValueError('Enrollment output differs from lock: ' + name)
        same_package(path, data)
    if 'native_preview' in enrollment:
        name = enrollment['native_preview']
        data = unchanged(name, old_enrollment)
        same_package(name, data)
        pin = json.loads(data)
        if stamp(confined(base, 'fingerprint/native/lib/libfprint-2.so.2').read_bytes()) != pin['output']:
            raise ValueError('Native fingerprint output differs from lock')
        for filename, expected in pin['recipe'].items():
            name = str(Path(name).parent.joinpath(filename).as_posix())
            data = unchanged(name, old_enrollment)
            if stamp(data) != expected:
                raise ValueError('Native fingerprint recipe differs')
            same_package(name, data)
    enrollment.setdefault('producer_commit', old_enrollment)
    enrollment['commit'] = commit

    decky = source['decky_presentation']
    old_decky = decky['commit']
    if not re.fullmatch(r'[0-9a-f]{40}', old_decky):
        raise ValueError('Missing Decky presentation commit')
    # Reuse the original producer's verification for runtime, notices and old frontends.
    helper_name = 'scripts/build-fingerprint-enrollment-model.py'
    locked(helper_name)
    spec = importlib.util.spec_from_file_location('boiler_enrollment_verify', confined(checkout, helper_name))
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    helper.verify_inherited_decky(base, manifest, installer_root, lambda name: at(old_decky, name), confined, commit)
    decky_lock_name = 'common/decky/control-labels/source-lock.json'
    decky_lock = json.loads(unchanged(decky_lock_name, old_decky))
    for row in decky_lock['corresponding_source']:
        unchanged(str(Path(decky_lock_name).parent.joinpath(row['source']).as_posix()), old_decky)
    cpu_front_source = 'common/decky/control-frontends/cpu/index.js'
    for path, name in decky['frontends'].items():
        if name != cpu_front_source:
            unchanged(name, old_decky)
    if cpu_front_source not in choice('oxp3-cpu')['sources']:
        raise ValueError('CPU frontend not selected by model TOON')
    cpu_front_paths = [path for path, name in decky['frontends'].items() if name == cpu_front_source]
    if len(cpu_front_paths) != 1:
        raise ValueError('Expected one CPU frontend')

    policy_name = 'brands/onexplayer/common/tdp_sources.py'
    locked(policy_name)
    spec = importlib.util.spec_from_file_location('boiler_tdp_sources', confined(checkout, policy_name))
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)
    baseline = json.loads(locked('source-lock.json'))
    if baseline['source']['commit'] != '72f864e0498c10366493c74608c5ffed62cc99ca':
        raise ValueError('Unexpected CPU baseline commit')
    baseline_rows = {row['path']: row for row in baseline['files']}
    if len(baseline_rows) != len(baseline['files']):
        raise ValueError('Duplicate CPU baseline source')
    prefix = 'payload/legacy/integration/'
    integration_path = prefix + 'manifest.json'
    integration = json.loads(confined(base, integration_path).read_bytes())
    def target_row(group, target):
        rows = [row for row in integration[group]['files'] if row['target'] == target]
        if len(rows) != 1:
            raise ValueError('Expected one integration target: ' + target)
        return rows[0]
    def replace_row(row, data):
        path = prefix + row['source']
        if path not in inventory:
            raise ValueError('Missing integration payload: ' + path)
        changed[path] = data
        for key, value in stamp(data).items():
            if key in row:
                row[key] = value
        return path
    for group, target, relative in (
        ('native-tdp', 'var/lib/oxp3-rapl/provider.py', 'rapl/provider.py'),
        ('oxp3-cpu', 'var/lib/oxp3-cpu/power_control.py', 'cpu/power_control.py'),
    ):
        base_source = policy.PREFIX + relative
        raw = locked(base_source)
        data = policy.transform(relative, raw, baseline_rows)
        row = target_row(group, target)
        if confined(base, prefix + row['source']).read_bytes() not in (raw, data):
            raise ValueError('Unexpected existing power source: ' + target)
        replace_row(row, data)
        integration[group]['version'] = version
    cpu_row = target_row('oxp3-cpu', 'home/deck/homebrew/plugins/OXP3-CPU/dist/index.js')
    if prefix + cpu_row['source'] != cpu_front_paths[0]:
        raise ValueError('CPU frontend binding differs')
    replace_row(cpu_row, locked(cpu_front_source))
    test_row = target_row('oxp3-cpu', 'var/lib/oxp3-cpu/test_power_control.py')
    test_data = confined(base, prefix + test_row['source']).read_bytes()
    if test_data.count(b'(True, 9, 41,') != 1:
        raise ValueError('Unexpected power helper test boundary')
    replace_row(test_row, test_data.replace(b'(True, 9, 41,', b'(True, 7, 41,'))
    for cap_id in ('oxp3:native-tdp', 'oxp3:oxp3-cpu'):
        caps = [row for row in manifest['legacy_capabilities'] if row['id'] == cap_id]
        if len(caps) != 1:
            raise ValueError('Expected one capability: ' + cap_id)
        caps[0]['payload_version'] = version
        if cap_id == 'oxp3:native-tdp':
            caps[0]['name'] = {'zh': '原生 TDP 8–40W 控制', 'en': 'Native TDP controls · 8–40 W'}
            caps[0]['zh'], caps[0]['en'] = caps[0]['name']['zh'], caps[0]['name']['en']
            caps[0]['legacy_notes'] = '8–40W 支持仅限精确 OXP3 与 X2 Mini；默认不改变功率。实体设备、安装及维护恢复尚待验收。'
            metadata_path = 'payload/legacy/components/catalog.json'
            metadata = json.loads(confined(base, metadata_path).read_bytes())
            entries = [row for row in metadata['components'] if row['id'] == 'native-tdp']
            if len(entries) != 1:
                raise ValueError('Expected native TDP catalog metadata')
            entries[0]['name'] = '原生 TDP 8–40W'
            entries[0]['reason'] = caps[0]['legacy_notes']
            changed[metadata_path] = encoded(metadata)
    changed[integration_path] = encoded(integration)
    legacy['version'] = manifest['version'] = version
    manifest['localization']['power_source_commit'] = commit
    manifest['power_split'] = {'repository': 'FlightDan/Boiler-adaptations', 'commit': commit, 'base_manifest_sha256': anchor}

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.refresh-model-', dir=output.parent) as temp:
        stage = Path(temp) / 'candidate'
        package = stage / 'package'
        package.mkdir(parents=True)
        for name, row in inventory.items():
            target = confined(package, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            if name in changed:
                raw = changed[name]
                target.write_bytes(raw)
                row.update(stamp(raw))
            else:
                shutil.copyfile(confined(base, name), target)
        for component in manifest['components']:
            for row in component.get('files', []):
                row.update({key: inventory[row['source']][key] for key in ('size', 'sha256')})
        manifest['files'] = list(inventory.values())
        raw = encoded(manifest)
        (package / 'manifest.json').write_bytes(raw)
        result_anchor = stamp(raw)['sha256']
        validate_package(package, expected_manifest_sha256=result_anchor)
        assert_gates(manifest, 'refreshed package')
        provider.verify(package, lock_file)
        result = {'id': manifest['id'], 'version': version, 'manifest_sha256': result_anchor,
                  'base_manifest_sha256': anchor, 'source_commit': commit, 'changed': sorted(changed),
                  'trust': 'unsigned-development', 'official_release': False,
                  'maintenance_upgrade_tested': False, 'hardware_tested': False}
        (stage / 'verification.json').write_bytes(encoded(result)
        )
        stage.rename(output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('base', 'base-manifest-sha256', 'canonical-checkout', 'source-commit', 'installer-root', 'output', 'version'):
        parser.add_argument('--' + option, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.base_manifest_sha256, args.canonical_checkout, args.source_commit, args.installer_root, args.output, args.version), ensure_ascii=False))


if __name__ == '__main__':
    main()
