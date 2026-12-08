#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Temporarily test the OP3 InputPlumber build until the next reboot."""
import argparse
import importlib.util
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import time

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('oxp3_manage', HERE / 'manage.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
FILES = ('boot-test.py', 'manage.py', 'input/deploy.py', 'input/launch.sh',
         'input/inputplumber-stock', 'input/inputplumber-gyro', 'input/SHA256SUMS')
OLD_RECEIPT = '987eadf4c8c3b0057b980134d6c977b09fd8766a8083480554537d0253a3ed9f'
RUNTIME = Path('/run/boiler-oxp3-input-boot-test')
DROP = Path('/run/systemd/system/inputplumber.service.d/zzz-boiler-oxp3-v318-boot-test.conf')
STOCK = Path('/usr/bin/inputplumber')
GYRO = Path('/var/lib/oxp3-gyro-v1/inputplumber')
OLD_DROP = Path('/etc/systemd/system/inputplumber.service.d/oxp3-gyro-v1.conf')
OLD_LAUNCH = Path('/var/lib/oxp3-gyro-v1/launch.sh')
BMI = Path('/sys/module/oxp3_bmi260')
STOCK_HASH = '246c9df39be0d375f4fb80a4ab0c737672d2ed26f872c9d3486e8b129feefdd1'
GYRO_HASH = '1107d95c34863c7865cac64183673135098d77265a32763c22fc7efbc1893aa3'
LAUNCH_HASH = '57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95'
DROP_HASH = '7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e'


def collect(source, receipt):
    sums = m.read_regular(source / 'SHA256SUMS', 8192)
    if m.sha(sums) != receipt:
        raise ValueError('diagnostic manifest mismatch')
    hashes = m.inventory(sums, FILES)
    data = {name: m.read_regular(source / name) for name in FILES}
    for name, digest in hashes.items():
        if m.sha(data[name]) != digest:
            raise ValueError('diagnostic member mismatch: ' + name)
    nested = m.inventory(data['input/SHA256SUMS'], m.RUNTIME_FILES[:-1])
    for name, digest in nested.items():
        if m.sha(data['input/' + name]) != digest:
            raise ValueError('input member mismatch: ' + name)
    return data


def old_cleanup():
    if not os.path.lexists(m.MANAGED):
        return False
    sums = m.read_regular(m.MANAGED / 'SHA256SUMS', 8192)
    if m.sha(sums) != OLD_RECEIPT:
        raise ValueError('unknown installed keyboard package; no changes made')
    content, _ = m.collect(m.MANAGED, OLD_RECEIPT)
    checked, state = m.installed_content()
    if checked != content:
        raise ValueError('old package changed')
    m.check_units(content)
    m.input_snapshot(m.INPUT, state['current'])
    if m.read_regular(HERE / 'manage.py') != content['manage.py']:
        raise ValueError('old manager differs from diagnostic helper')
    m.remove()
    return True


def baseline():
    if m.sha(m.read_regular(STOCK)) != STOCK_HASH:
        raise ValueError('unrecognized stock InputPlumber')
    command = str(STOCK)
    flavor = 'stock'
    if os.path.lexists(OLD_DROP):
        for path, expected in ((OLD_DROP, DROP_HASH), (OLD_LAUNCH, LAUNCH_HASH), (GYRO, GYRO_HASH)):
            if m.sha(m.read_regular(path)) != expected:
                raise ValueError('unrecognized gyro setup: ' + str(path))
        command = str(OLD_LAUNCH)
        if BMI.is_dir():
            flavor = 'gyro'
    managed_drop = Path('/etc/systemd/system/inputplumber.service.d/zz-boiler-oxp3-v318-input.conf')
    if os.path.lexists(m.INPUT) or os.path.lexists(managed_drop):
        receipt, _ = m.input_snapshot(m.INPUT)
        if receipt not in m.PRIOR_RECEIPTS:
            raise ValueError('unrecognized existing InputPlumber runtime')
        spec = importlib.util.spec_from_file_location('verified_oxp3_deploy', m.INPUT / 'deploy.py')
        deploy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deploy)
        deploy.verify_files(m.INPUT)
        if m.read_regular(managed_drop, 4096) != deploy.drop_bytes(m.INPUT):
            raise ValueError('existing InputPlumber override differs')
        if m.read_regular(m.INPUT / 'restore', 4096).decode() != deploy.RESTORE:
            raise ValueError('existing InputPlumber restore metadata differs')
        if {p.name for p in m.INPUT.iterdir()} != set(m.RUNTIME_FILES) | {'restore'}:
            raise ValueError('unexpected existing InputPlumber runtime files')
        command = str(m.INPUT / 'launch.sh')
    result = subprocess.check_output([*m.SYSTEM, 'show', 'inputplumber.service', '--property=ExecStart', '--value'], text=True, timeout=5)
    if f'path={command} ; argv[]={command} ;' not in result:
        raise ValueError('unrecognized effective InputPlumber configuration')
    return flavor


def drop_bytes(flavor):
    return f'[Service]\nExecStart=\nExecStart={RUNTIME}/inputplumber-{flavor}\n'.encode()


def restart():
    subprocess.run([*m.SYSTEM, 'daemon-reload'], check=True, timeout=15)
    subprocess.run([*m.SYSTEM, 'restart', 'inputplumber.service'], check=True, timeout=15)


def ready(flavor):
    target = RUNTIME / ('inputplumber-' + flavor)
    deadline = time.monotonic() + 8
    previous = None
    while time.monotonic() < deadline:
        try:
            pid = subprocess.check_output([*m.SYSTEM, 'show', '-p', 'MainPID', '--value', 'inputplumber.service'], text=True, timeout=3).strip()
            active = subprocess.run([*m.SYSTEM, 'is-active', '--quiet', 'inputplumber.service'], timeout=3).returncode == 0
            bus = subprocess.check_output(['/usr/bin/busctl', '--system', '--no-pager', '--no-legend', 'list'], text=True, timeout=3)
            owners = [line.split() for line in bus.splitlines() if line.split() and line.split()[0] == 'org.shadowblip.InputPlumber']
            if active and pid.isdecimal() and pid != '0' and any(len(row) > 1 and row[1] == pid for row in owners):
                proc = Path('/proc') / pid / 'exe'
                if proc.resolve(strict=True) == target:
                    with proc.open('rb') as stream:
                        running_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
                    if running_hash == m.sha(m.read_regular(target)):
                        if previous == pid:
                            return
                        previous = pid
                        time.sleep(0.3)
                        continue
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        previous = None
        time.sleep(0.2)
    raise ValueError('temporary InputPlumber did not become ready')


def owned():
    if not os.path.lexists(DROP):
        if os.path.lexists(RUNTIME):
            raise ValueError('orphaned diagnostic runtime; inspect before removal')
        return None
    raw = m.read_regular(DROP, 4096)
    for flavor in ('stock', 'gyro'):
        if raw == drop_bytes(flavor):
            if not RUNTIME.is_dir() or RUNTIME.is_symlink():
                raise ValueError('diagnostic runtime missing or changed')
            if {p.name for p in RUNTIME.iterdir()} != {'inputplumber-stock', 'inputplumber-gyro'}:
                raise ValueError('unexpected diagnostic runtime files')
            return flavor
    raise ValueError('diagnostic override is not recognized')


def cleanup():
    DROP.unlink()
    try:
        restart()
    finally:
        shutil.rmtree(RUNTIME)


def install(source, receipt):
    data = collect(source, receipt)
    if os.path.lexists(DROP) or os.path.lexists(RUNTIME):
        raise ValueError('diagnostic runtime already exists; remove it first')
    old_cleanup()
    flavor = baseline()
    DROP.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME.mkdir(mode=0o755)
    installed = False
    try:
        for name in ('inputplumber-stock', 'inputplumber-gyro'):
            target = RUNTIME / name
            with target.open('xb') as stream:
                stream.write(data['input/' + name])
            target.chmod(0o755)
        with DROP.open('xb') as stream:
            installed = True
            stream.write(drop_bytes(flavor))
        restart()
        ready(flavor)
    except Exception:
        if installed:
            cleanup()
        else:
            shutil.rmtree(RUNTIME)
        raise
    print('Temporary diagnostic running:', flavor, flush=True)
    return 0


def remove():
    flavor = owned()
    if flavor is not None:
        cleanup()
        print('Temporary diagnostic removed')
    elif not old_cleanup():
        print('No recognized diagnostic or previous keyboard package installed')
    return 0


def status():
    flavor = owned()
    if flavor is None:
        print('Temporary diagnostic is not installed')
    else:
        ready(flavor)
        print('Temporary diagnostic running:', flavor)
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest='action', required=True)
    setup = modes.add_parser('install')
    setup.add_argument('manifest_sha256')
    modes.add_parser('remove')
    modes.add_parser('status')
    args = cli.parse_args()
    m.require_device()
    os.umask(0o022)
    with m.locked():
        if args.action == 'install':
            m.require_profile()
            return install(HERE, args.manifest_sha256)
        return {'remove': remove, 'status': status}[args.action]()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise SystemExit(f'OP3 boot test: {error}')
