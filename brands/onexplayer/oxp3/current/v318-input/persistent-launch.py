#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the OP3 controller adaptation, falling back to the original service."""
import hashlib
import os
from pathlib import Path
import signal
import socket
import subprocess
import time

ROOT = Path('/var/lib/boiler/oxp3/controller-input/input')
STOCK = Path('/usr/bin/inputplumber')
OLD_DROP = Path('/etc/systemd/system/inputplumber.service.d/oxp3-gyro-v1.conf')
OLD_LAUNCH = Path('/var/lib/oxp3-gyro-v1/launch.sh')
OLD_GYRO = Path('/var/lib/oxp3-gyro-v1/inputplumber')
BMI = Path('/sys/module/oxp3_bmi260')
DMI = Path('/sys/class/dmi/id')
OS_RELEASE = Path('/etc/os-release')
BUSCTL = '/usr/bin/busctl'
BUS_NAME = 'org.shadowblip.InputPlumber'
STOCK_HASH = '246c9df39be0d375f4fb80a4ab0c737672d2ed26f872c9d3486e8b129feefdd1'
OLD_DROP_HASH = '7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e'
OLD_LAUNCH_HASH = '57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95'
OLD_GYRO_HASH = '1107d95c34863c7865cac64183673135098d77265a32763c22fc7efbc1893aa3'
PATCH_HASHES = {
    'stock': 'e7349c9d387b5cceb8dd9c4fc187de00cc5d245cee300e505b6641e4bc64f83a',
    'gyro': '92bccb53f155c14415de18f165848ef0c35a474dd14f41057586a079eb312805',
}
START_TIMEOUT = 8


def matches(path, expected):
    try:
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest() == expected
    except OSError:
        return False


def original():
    if (matches(OLD_DROP, OLD_DROP_HASH) and matches(OLD_LAUNCH, OLD_LAUNCH_HASH)
            and matches(OLD_GYRO, OLD_GYRO_HASH) and os.access(OLD_LAUNCH, os.X_OK)):
        return OLD_LAUNCH
    return STOCK


def eligible():
    try:
        return (os.uname().machine == 'x86_64'
                and (DMI / 'sys_vendor').read_text().strip() == 'ONE-NETBOOK'
                and (DMI / 'product_name').read_text().strip() == 'ONEXPLAYER 3'
                and any(line.strip() in {'ID=steamos', 'ID="steamos"'}
                        for line in OS_RELEASE.read_text().splitlines())
                and matches(STOCK, STOCK_HASH))
    except OSError:
        return False


def bus_owner(pid):
    try:
        output = subprocess.check_output([BUSCTL, '--system', '--no-pager', '--no-legend', 'list'],
                                         text=True, timeout=1, stderr=subprocess.DEVNULL)
        return any(len(row) > 1 and row[0] == BUS_NAME and row[1] == str(pid)
                   for row in (line.split() for line in output.splitlines()))
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


def notify_ready():
    address = os.environ.get('NOTIFY_SOCKET')
    if not address:
        raise RuntimeError('systemd notification socket is unavailable')
    if address.startswith('@'):
        address = '\0' + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.connect(address)
        channel.sendall(b'READY=1')


def launch():
    fallback = original()
    flavor = 'gyro' if fallback == OLD_LAUNCH and BMI.is_dir() else 'stock'
    candidate = ROOT / ('inputplumber-' + flavor)
    use_candidate = eligible() and matches(candidate, PATCH_HASHES[flavor]) and os.access(candidate, os.X_OK)
    stopping = False
    stop_signal = signal.SIGTERM
    child = None

    def stop(signum, _frame):
        nonlocal stopping, stop_signal
        stopping = True
        stop_signal = signum
        if child is not None and child.poll() is None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def terminate():
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def run(program, label, timeout):
        nonlocal child
        try:
            child = subprocess.Popen([str(program)])
        except OSError as error:
            print(f'OP3 controller {label} launch failed: {error}', flush=True)
            return False
        if stopping and child.poll() is None:
            child.send_signal(stop_signal)
        deadline = time.monotonic() + timeout
        while not stopping and child.poll() is None and time.monotonic() < deadline:
            if bus_owner(child.pid) and not stopping and child.poll() is None:
                try:
                    notify_ready()
                except (OSError, RuntimeError) as error:
                    print(f'OP3 controller notification failed: {error}', flush=True)
                    terminate()
                    return False
                print(f'OP3 controller {label} pid={child.pid}', flush=True)
                child.wait()
                return True
            time.sleep(0.2)
        if not stopping:
            terminate()
        else:
            child.wait()
        return False

    if use_candidate:
        run(candidate, flavor, START_TIMEOUT)
    if stopping:
        return 0
    print('OP3 controller starting original InputPlumber', flush=True)
    run(fallback, 'original', 25)
    return 0 if stopping else 1


if __name__ == '__main__':
    raise SystemExit(launch())
