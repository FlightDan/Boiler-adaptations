"""Keep the generated OP3 keyboard source separate from its mouse interface."""
import os
import stat
from pathlib import Path
import tempfile

RUNTIME = Path('/run/oxp3-input/rootfs/usr/share/inputplumber/devices')
NAMES = ('49-onexplayer_3-gyro.yaml', '50-onexplayer_3.yaml')
KEYBOARD = (b'  - group: keyboard\n'
            b'    unique: false\n'
            b'    evdev:\n'
            b'      name: HID 1a86:fe00\n'
            b'      handler: event*\n')
SCOPED = KEYBOARD + b'      phys_path: "*/input0"\n'


def scope(data):
    if data.count(SCOPED) == 1 and data.count(KEYBOARD) == 1:
        return data
    if data.count(KEYBOARD) != 1 or data.count(b'      name: HID 1a86:fe00\n') != 1:
        raise ValueError('Unrecognized OP3 keyboard source')
    if not data.split(KEYBOARD, 1)[1].startswith(b'  - group:'):
        raise ValueError('Unexpected OP3 source fields')
    return data.replace(KEYBOARD, SCOPED, 1)


def main():
    for name in NAMES:
        path = RUNTIME / name
        if not path.exists():
            continue
        details = path.lstat()
        if (not stat.S_ISREG(details.st_mode) or details.st_uid != 0
                or details.st_mode & 0o022 or details.st_size > 512 * 1024):
            raise ValueError('Unexpected generated profile ownership or size')
        original = path.read_bytes()
        updated = scope(original)
        if updated == original:
            continue
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.boiler-op3-pointer-', delete=False) as output:
            temporary = Path(output.name)
            try:
                os.fchmod(output.fileno(), 0o644)
                output.write(updated)
                output.close()
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        print(f'OP3 USB mouse passthrough: {name}', flush=True)


if __name__ == '__main__':
    main()
