#!/usr/bin/env python3
"""Install or restore the ONEXPLAYER 3 InputPlumber service override."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path("/")
BASE = "var/lib/boiler-oxp3-v318-input"
DROP = "etc/systemd/system/inputplumber.service.d/zz-boiler-oxp3-v318-input.conf"
OLD = "etc/systemd/system/inputplumber.service.d/oxp3-gyro-v1.conf"
LAUNCH = "var/lib/oxp3-gyro-v1/launch.sh"
STOCK = "usr/bin/inputplumber"
GYRO = "var/lib/oxp3-gyro-v1/inputplumber"
EXPECTED_STOCK = "246c9df39be0d375f4fb80a4ab0c737672d2ed26f872c9d3486e8b129feefdd1"
EXPECTED_GYRO = "1107d95c34863c7865cac64183673135098d77265a32763c22fc7efbc1893aa3"
EXPECTED_LAUNCH = "57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95"
EXPECTED_DROP = "7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e"
FILES = ("deploy.py", "launch.sh", "inputplumber-stock", "inputplumber-gyro")
RESTORE = f"#!/bin/sh\nexec /usr/bin/python3 -I -B /{BASE}/deploy.py restore\n"


def path(relative):
    return ROOT / relative


def digest(file):
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def system(*args):
    subprocess.run(["systemctl", *args], check=True)


def reload_service():
    system("daemon-reload")
    system("restart", "inputplumber.service")


def require_root():
    if os.geteuid() != 0:
        raise RuntimeError("root required")


def verify_files(directory):
    entries = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        checksum, name = line.split("  ", 1)
        if name not in FILES or name in entries or len(checksum) != 64:
            raise RuntimeError("invalid inputplumber file manifest")
        entries[name] = checksum
    if set(entries) != set(FILES):
        raise RuntimeError("incomplete inputplumber file manifest")
    for name, checksum in entries.items():
        if digest(directory / name) != checksum:
            raise RuntimeError(f"managed file mismatch: {name}")


def drop_bytes(directory):
    text = f"[Service]\nExecStart=\nExecStart=/{BASE}/launch.sh\n"
    for name in ("SHA256SUMS", "restore"):
        text += f"# {name} {digest(directory / name)}\n"
    return text.encode()


def require_exec_start(command):
    effective = subprocess.check_output(
        ["systemctl", "show", "inputplumber.service", "--property=ExecStart", "--value"],
        text=True,
    )
    if f"path={command} ; argv[]={command} ;" not in effective:
        raise RuntimeError(f"inputplumber ExecStart differs from {command}")


def install(src, expected):
    require_root()
    dmi = path("sys/class/dmi/id")
    identity = [(dmi / attribute).read_text().strip() for attribute in ("sys_vendor", "product_name")]
    if identity != ["ONE-NETBOOK", "ONEXPLAYER 3"]:
        raise RuntimeError("requires ONE-NETBOOK ONEXPLAYER 3")
    if digest(src / "SHA256SUMS") != expected:
        raise RuntimeError("staging receipt differs from SHA256SUMS")
    verify_files(src)
    if digest(path(STOCK)) != EXPECTED_STOCK:
        raise RuntimeError("unrecognized stock InputPlumber")
    dest, drop = path(BASE), path(DROP)
    if dest.exists() or drop.exists():
        raise RuntimeError("managed paths already exist; inspect or restore first")
    if path(OLD).exists():
        for name, checksum in ((OLD, EXPECTED_DROP), (LAUNCH, EXPECTED_LAUNCH), (GYRO, EXPECTED_GYRO)):
            if digest(path(name)) != checksum:
                raise RuntimeError(f"unrecognized gyro setup: {name}")
        require_exec_start("/" + LAUNCH)
    else:
        require_exec_start("/" + STOCK)

    drop.parent.mkdir(parents=True, exist_ok=True)
    dest.mkdir(mode=0o755)
    installed_drop = False
    try:
        for name in FILES:
            shutil.copyfile(src / name, dest / name)
            (dest / name).chmod(0o755)
        shutil.copyfile(src / "SHA256SUMS", dest / "SHA256SUMS")
        verify_files(dest)
        (dest / "restore").write_text(RESTORE)
        (dest / "restore").chmod(0o755)
        with drop.open("xb") as handle:
            installed_drop = True
            handle.write(drop_bytes(dest))
        system("daemon-reload")
        require_exec_start(f"/{BASE}/launch.sh")
        system("restart", "inputplumber.service")
    except Exception:
        if installed_drop:
            drop.unlink()
            reload_service()
        shutil.rmtree(dest)
        raise


def restore():
    require_root()
    dest, drop = path(BASE), path(DROP)
    managed_drop = drop_bytes(dest)
    if drop.read_bytes() != managed_drop or (dest / "restore").read_text() != RESTORE:
        raise RuntimeError("managed drop-in or restore metadata changed")
    verify_files(dest)
    if {file.name for file in dest.iterdir()} != set(FILES) | {"SHA256SUMS", "restore"}:
        raise RuntimeError("unexpected files in managed directory")
    drop.unlink()
    try:
        reload_service()
    except Exception:
        drop.write_bytes(managed_drop)
        reload_service()
        raise
    shutil.rmtree(dest)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "install":
            install(Path(sys.argv[2]), sys.argv[3])
        elif sys.argv[1:] == ["restore"]:
            restore()
        else:
            raise RuntimeError("usage: deploy.py install STAGED_DIR EXPECTED_SHA256SUMS_DIGEST | restore")
    except Exception as exc:
        sys.exit(f"boiler-oxp3: {exc}")
