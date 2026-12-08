#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Install or remove the OP3 SteamOS keyboard adaptation."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import stat
import subprocess
import time

VERSION = "2026.12.04.1"
MANAGED = Path("/var/lib/boiler-oxp3-v318-osk")
INPUT = Path("/var/lib/boiler-oxp3-v318-input")
USER_UNITS = Path("/etc/systemd/user")
UNIT = "boiler-oxp3-steam-keyboard"
UNITS = tuple(f"{UNIT}.{kind}" for kind in ("service", "path", "timer"))
TRIGGERS = UNITS[1:]
RUNTIME_FILES = ("deploy.py", "launch.sh", "inputplumber-stock", "inputplumber-gyro", "SHA256SUMS")
FILES = ("manage.py", "steam-keyboard.py", *UNITS, *(f"input/{name}" for name in RUNTIME_FILES))
PRIOR_RECEIPTS = {
    "e1ca10662c372332706f46caf160ee3d0c7d09508d9f6e7e8b40b5a4e41748d9",
    "17b31b4f53d24fd64e29ee167a2ad72d93dda2026ea679932d44639a14987df8",
    "3eb67a1fed76c792f6cced89c85878749225b094cb9d00f74cdba1dfeccba67d",
    "8ccacfb73d6d1eab98e83f6bf0dedf00b14f68941dbf3708485fbde237a0cf63",
}
SYSTEM = ["/usr/bin/systemctl"]
PYTHON = ["/usr/bin/python3", "-I", "-B"]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_regular(path, limit=24 * 1024 * 1024):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError(f"invalid package member: {path}")
        raw = stream.read(limit + 1)
    if len(raw) != info.st_size:
        raise ValueError(f"package member changed: {path}")
    return raw


def inventory(raw, expected_names):
    hashes = {}
    for line in raw.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        if not re.fullmatch("[0-9a-f]{64}", digest) or name not in expected_names or name in hashes:
            raise ValueError("invalid checksum manifest")
        hashes[name] = digest
    if hashes.keys() != set(expected_names):
        raise ValueError("incomplete checksum manifest")
    return hashes


def collect(source, receipt):
    sums = read_regular(source / "SHA256SUMS", 8192)
    if sha(sums) != receipt:
        raise ValueError("package checksum manifest mismatch")
    content = {name: read_regular(source / name) for name in FILES}
    for name, digest in inventory(sums, FILES).items():
        if sha(content[name]) != digest:
            raise ValueError(f"package member mismatch: {name}")
    return content, sums


def system(*arguments, check=True):
    return subprocess.run([*SYSTEM, *arguments], check=check, text=True)


def require_device():
    if os.geteuid() != 0:
        raise ValueError("run the installation command with sudo")
    dmi = Path("/sys/class/dmi/id")
    identity = tuple((dmi / key).read_text().strip() for key in ("sys_vendor", "product_name"))
    if platform.machine() != "x86_64" or identity != ("ONE-NETBOOK", "ONEXPLAYER 3"):
        raise ValueError("this package requires an x86_64 ONEXPLAYER 3")
    if not any(line.strip() in {"ID=steamos", 'ID="steamos"'} for line in Path("/etc/os-release").read_text().splitlines()):
        raise ValueError("this package requires SteamOS")


def require_profile():
    names = ("49-onexplayer_3-gyro.yaml", "50-onexplayer_3.yaml")
    directories = (Path("/etc/inputplumber/devices.d"), Path("/usr/share/inputplumber/devices"))
    for folder in directories:
        for name in names:
            profile = folder / name
            if profile.is_file():
                text = profile.read_text().lower()
                if all(field in text for field in ("0x1a86", "0xfe00", "interface_num: 2", "deck-uhid")):
                    return
    raise ValueError("install the OP3 base controller profile with the MCU interface and the Steam Deck target first")


@contextmanager
def locked():
    with Path("/run/lock/boiler-oxp3-v318-osk.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def input_snapshot(directory, expected=None):
    sums = read_regular(directory / "SHA256SUMS", 8192)
    receipt = sha(sums)
    if expected is not None and receipt != expected:
        raise ValueError("InputPlumber version changed")
    content = {"SHA256SUMS": sums}
    for name, digest in inventory(sums, RUNTIME_FILES[:-1]).items():
        raw = read_regular(directory / name)
        if sha(raw) != digest:
            raise ValueError(f"InputPlumber file changed: {name}")
        content[name] = raw
    return receipt, content


def write_files(root, files):
    for name, raw in files.items():
        target = root / name
        target.parent.mkdir(mode=0o755, exist_ok=True, parents=True)
        with target.open("xb") as stream:
            stream.write(raw)


def driver_install(payload):
    receipt, _ = input_snapshot(payload)
    subprocess.run([*PYTHON, str(payload / "deploy.py"), "install", str(payload), receipt], check=True)


def driver_restore(expected):
    input_snapshot(INPUT, expected)
    subprocess.run([*PYTHON, str(INPUT / "deploy.py"), "restore"], check=True)


def running_driver(expected):
    input_snapshot(INPUT, expected)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        pid = subprocess.check_output([*SYSTEM, "show", "-p", "MainPID", "--value", "inputplumber.service"], text=True).strip()
        if pid.isdecimal() and pid != "0":
            process = Path("/proc") / pid / "exe"
            try:
                exe = process.resolve(strict=True)
                if exe.parent == INPUT and exe.name in RUNTIME_FILES[2:4]:
                    with process.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    if digest != sha(read_regular(exe)):
                        raise ValueError("running InputPlumber differs from the installed executable")
                    return exe.name
            except FileNotFoundError:
                pass
        time.sleep(0.2)
    raise ValueError("the managed InputPlumber executable did not start")


def deck_command(*args, user_systemd=False, check=True):
    account = pwd.getpwnam("deck")
    runtime = f"/run/user/{account.pw_uid}"
    if user_systemd and not (Path(runtime) / "bus").exists():
        return None
    return subprocess.run(["/usr/bin/runuser", "-u", account.pw_name, "--", "/usr/bin/env",
                           f"HOME={account.pw_dir}", f"XDG_RUNTIME_DIR={runtime}", *args], check=check)


def ui_action(action):
    return deck_command(*PYTHON, str(MANAGED / "steam-keyboard.py"), action, check=False).returncode


def user_manager(*args):
    return deck_command(*SYSTEM, "--user", *args, user_systemd=True)


def turn_on_units():
    system("--global", "enable", *TRIGGERS)
    user_manager("daemon-reload")
    user_manager("start", *TRIGGERS)


def turn_off_units():
    user_manager("stop", *TRIGGERS, UNITS[0])
    system("--global", "disable", *TRIGGERS)


def check_units(managed):
    for name in UNITS:
        if read_regular(USER_UNITS / name, 8192) != managed[name]:
            raise ValueError(f"user unit changed: {name}")


def install(source, receipt):
    content, sums = collect(source, receipt)
    if MANAGED.exists():
        previous = (MANAGED / "SHA256SUMS").read_bytes()
        if previous != sums:
            raise ValueError("a different keyboard package is installed; remove it first")
        return status()
    if any(os.path.lexists(USER_UNITS / name) for name in UNITS):
        raise ValueError("the keyboard user service names are already in use")
    pwd.getpwnam("deck")
    prior = {}
    prior_receipt = None
    if INPUT.exists():
        prior_receipt, prior = input_snapshot(INPUT)
        if prior_receipt not in PRIOR_RECEIPTS:
            raise ValueError("existing InputPlumber hotfix is not recognized")
        running_driver(prior_receipt)

    MANAGED.mkdir(mode=0o755)
    install_units = []
    prior_removed = False
    new_installed = False
    try:
        write_files(MANAGED, {**content, "SHA256SUMS": sums,
                              **{f"prior/{name}": data for name, data in prior.items()}})
        current_receipt = sha(content["input/SHA256SUMS"])
        (MANAGED / "state.json").write_text(json.dumps({"previous": prior_receipt, "current": current_receipt}) + "\n")
        if prior:
            driver_restore(prior_receipt)
            prior_removed = True
        driver_install(MANAGED / "input")
        new_installed = True
        flavor = running_driver(current_receipt)
        USER_UNITS.mkdir(exist_ok=True, parents=True)
        for name in UNITS:
            with (USER_UNITS / name).open("xb") as handle:
                install_units.append(name)
                handle.write(content[name])
        turn_on_units()
    except Exception:
        if install_units:
            if len(install_units) == len(UNITS):
                turn_off_units()
            for name in install_units:
                (USER_UNITS / name).unlink()
            user_manager("daemon-reload")
        if new_installed:
            driver_restore(current_receipt)
        if prior_removed:
            driver_install(MANAGED / "prior")
        shutil.rmtree(MANAGED)
        raise
    print(f"installed {VERSION}, running {flavor}", flush=True)
    result = ui_action("apply")
    if result == 2:
        print("Steam keyboard fix is pending; the user service will check again")
        return 0
    return result


def status():
    content, state = installed_content()
    check_units(content)
    flavor = running_driver(state["current"])
    print(f"installed {VERSION}, running {flavor}", flush=True)
    system("--global", "is-enabled", *TRIGGERS)
    for name in TRIGGERS:
        user_manager("is-active", name)
    return ui_action("check")


def installed_content():
    receipt = sha(read_regular(MANAGED / "SHA256SUMS", 8192))
    content, _ = collect(MANAGED, receipt)
    state = json.loads(read_regular(MANAGED / "state.json", 4096))
    if state["current"] != sha(content["input/SHA256SUMS"]):
        raise ValueError("installation state differs from the installed bundle")
    if state["previous"] is not None:
        if state["previous"] not in PRIOR_RECEIPTS:
            raise ValueError("unrecognized previous runtime receipt")
        input_snapshot(MANAGED / "prior", state["previous"])
    return content, state


def remove():
    content, state = installed_content()
    check_units(content)
    input_snapshot(INPUT, state["current"])
    turn_off_units()
    try:
        result = ui_action("restore")
        if result != 0:
            raise RuntimeError("Steam client patch was not safely restored")
        driver_restore(state["current"])
        try:
            if state["previous"] is not None:
                driver_install(MANAGED / "prior")
        except Exception:
            driver_install(MANAGED / "input")
            raise
    except Exception:
        turn_on_units()
        raise
    for name in UNITS:
        (USER_UNITS / name).unlink()
    user_manager("daemon-reload")
    shutil.rmtree(MANAGED)
    print("OP3 keyboard package removed")
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="action", required=True)
    setup = modes.add_parser("install")
    setup.add_argument("manifest_sha256")
    modes.add_parser("status")
    modes.add_parser("remove")
    args = cli.parse_args()
    require_device()
    os.umask(0o022)
    with locked():
        if args.action == "install":
            require_profile()
            return install(Path(__file__).resolve().parent, args.manifest_sha256)
        return {"status": status, "remove": remove}[args.action]()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"OP3 keyboard: {error}")
