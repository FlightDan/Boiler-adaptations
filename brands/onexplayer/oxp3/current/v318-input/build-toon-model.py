"""Build the committed OXP3 controller update into an unsigned local model ZIP."""
from __future__ import annotations

import argparse
import copy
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

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[4]
GUIDE = 'devices/onexplayer/oxp3.toon'
IDENTITY = 'oxp3:controller-input'
PREFIX = 'payload/oxp3/controller-input/'


def require(condition, message):
    if not condition:
        raise ValueError(message)


STARTUP_TARGETS = {
    'etc/systemd/system/inputplumber.service.d/zzzz-boiler-oxp3-controller-input.conf': 0o644,
    'etc/systemd/system/multi-user.target.d/97-boiler-oxp3-controller-input.conf': 0o644,
    'etc/systemd/user/boiler-oxp3-steam-keyboard.service.d/zzzz-boiler-oxp3-controller-input.conf': 0o644,
    'var/lib/boiler/oxp3/controller-input/persistent-launch.py': 0o644,
    'var/lib/boiler/oxp3/controller-input/pointer-passthrough.py': 0o644,
    'var/lib/boiler/oxp3/controller-input/input/inputplumber-stock': 0o755,
    'var/lib/boiler/oxp3/controller-input/input/inputplumber-gyro': 0o755,
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def build(installer_root, base_brand, runtime, upstream, output, git, *, checkout=CHECKOUT):
    installer_root, checkout = Path(installer_root).resolve(), Path(checkout).resolve()
    sys.path.insert(0, str(installer_root))
    from protocol.brand_bundle import import_bundled_brand
    from protocol.manifest import confined, relative_path, validate_manifest, validate_package, verify_file
    from protocol.resource_pool import decoder, json_document
    from scripts.trusted_git import _validate_executable, read_commit_blobs

    git = _validate_executable(str(git), '--git')
    def git_run(*args):
        return subprocess.check_output([git, '-C', str(checkout), *args], stderr=subprocess.PIPE).decode('utf-8').strip()
    require(Path(git_run('rev-parse', '--show-toplevel')).resolve() == checkout, 'Expected checkout root')
    require(not git_run('status', '--porcelain', '--untracked-files=all'), 'Canonical checkout must be clean')
    require(git_run('remote', 'get-url', 'origin') in (
        'https://github.com/FlightDan/Boiler-adaptations.git',
        'https://github.com/FlightDan/Boiler-adaptations',
        'git@github.com:FlightDan/Boiler-adaptations.git'), 'Canonical Git origin required')
    commit = git_run('rev-parse', 'HEAD')
    require(re.fullmatch('[0-9a-f]{40}', commit), 'Invalid source commit')
    root = 'brands/onexplayer/oxp3/current/v318-input/'
    lock_name, definition_name = root + 'model-package-lock.json', root + 'model-install.json'
    blobs = read_commit_blobs(checkout, commit, [GUIDE, lock_name, definition_name], git_exe=git)
    guide = decoder().loads(blobs[GUIDE].decode('utf-8'), strict=True)
    definitions = guide['package']['definitions']
    selected = [row for row in definitions if row['id'] == IDENTITY]
    require(len(selected) == 1, 'TOON must select exactly one controller update definition')
    row = selected[0]
    def resolve_ref(value):
        return root + value if '/' not in value else value.removeprefix('adaptations/')
    require(resolve_ref(row['source']) == definition_name and resolve_ref(row['lock']) == lock_name
            and row['sha256'] == digest(blobs[lock_name]), 'TOON definition lock mismatch')
    lock, component = json_document(blobs[lock_name]), json_document(blobs[definition_name])
    require(lock.get('schema_version') == 1 and lock.get('kind') == 'Oxp3ControllerInputModelLock', 'Invalid controller model lock')
    require(component.get('id') == IDENTITY and component.get('default') is True
            and component.get('optional') is True and not component.get('hooks')
            and component.get('requires') == ['oxp3:legacy-adaptation'] and not component.get('conflicts'), 'Invalid controller component')
    validate_manifest(component, 'ComponentManifest')
    records = lock['inputs']
    require(isinstance(records, list) and records, 'Input records required')
    destinations = set()
    for item in records:
        require(set(item) == {'origin', 'path', 'source', 'size', 'sha256'}, 'Invalid input record')
        relative_path(item['path']); relative_path(item['source'])
        require(item['origin'] in ('canonical', 'runtime', 'upstream') and item['source'].startswith(PREFIX)
                and item['source'] not in destinations and type(item['size']) is int and item['size'] >= 0
                and isinstance(item['sha256'], str) and re.fullmatch('[0-9a-f]{64}', item['sha256']), 'Invalid locked input')
        destinations.add(item['source'])
    files = component.get('files', [])
    require(len(files) == len(records) and {x['source'] for x in files} == destinations, 'Component files differ from locked inputs')
    by_source = {x['source']: x for x in records}
    require(all((f['size'], f['sha256']) == (by_source[f['source']]['size'], by_source[f['source']]['sha256'])
                and (f['target'] in STARTUP_TARGETS or f['target'].startswith('var/lib/boiler/oxp3/controller-input/'))
                for f in files), 'Component input metadata mismatch')
    modes = {f['target']: f.get('mode', 0o644) for f in files}
    require(all(modes.get(target) == mode for target, mode in STARTUP_TARGETS.items()), 'Missing persistent controller startup files')
    canon = [item['path'] for item in records if item['origin'] == 'canonical']
    canonical = read_commit_blobs(checkout, commit, canon, git_exe=git)
    base = lock['base_brand']
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.oxp3-model-', dir=output.parent) as temporary:
        package = Path(temporary) / 'base'
        result = import_bundled_brand(dict(path=str(base_brand), size=base['size'], sha256=base['sha256']),
            package, 'device:oxp3', base['manifest_sha256'], base['manifest_size'], base['files'], base['version'])
        manifest = result['package']
        declared_base = set(guide['package']['inherited_components'])
        declared_base.update(ref['id'] for ref in definitions if ref['id'] != IDENTITY)
        require(declared_base <= {c['id'] for c in manifest['components']}, 'Base is missing a TOON-requested component')
        require({c['id'] for c in manifest.get('legacy_capabilities', [])} == set(guide['package']['inherited_legacy_capabilities']), 'Base legacy capabilities differ from TOON')
        base_input = [c for c in manifest['legacy_capabilities'] if c['id'] == 'oxp3:input']
        require(len(base_input) == 1 and base_input[0]['default'] and base_input[0]['available'],
                'Base OP3 controller configuration must remain selected by default')
        require(IDENTITY not in {c['id'] for c in manifest['components']}, 'Controller update already exists in base')
        inventory = {x['path'] for x in manifest['files']}
        for item in records:
            require(item['source'] not in inventory, 'Input collides with base package')
            dest = confined(package, item['source'])
            dest.parent.mkdir(parents=True, exist_ok=True)
            if item['origin'] == 'canonical':
                dest.write_bytes(canonical[item['path']])
            else:
                source = confined(runtime, item['path']) if item['origin'] == 'runtime' else Path(upstream)
                require(source.is_file() and not source.is_symlink(), 'Missing locked input')
                shutil.copyfile(source, dest)
            verify_file(dest, item)
            manifest['files'].append(dict(path=item['source'], size=item['size'], sha256=item['sha256']))
        manifest['components'].append(component)
        manifest['version'] = lock['version']
        base_source = copy.deepcopy(manifest['source'])
        manifest['source'] = dict(base_source, kind='github', repository='FlightDan/Boiler-adaptations',
                                  commit=commit, base_source=base_source)
        manifest['trust'] = dict(status='index-signature-required', official_release=False)
        (package / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        validate_package(package, allow_unsigned=True)
        spec = importlib.util.spec_from_file_location('device_package_builder', installer_root / 'scripts/build-device-package.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        return module.build(package, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('installer-root', 'base-brand', 'runtime', 'upstream', 'output', 'git'):
        parser.add_argument('--' + argument, required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.installer_root, args.base_brand, args.runtime, args.upstream, args.output, args.git), ensure_ascii=False, indent=2))
