#!/usr/bin/env python3
"""Build the OXP3 input hotfix on x86_64 Linux using the locked Cargo dependencies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
PATCH = "inputplumber-0.78.0-oxp3-v318.patch"


def require_file(path, lock):
    with path.open("rb") as handle:
        checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    if path.stat().st_size != lock["size"] or checksum != lock["sha256"]:
        raise ValueError(f"input differs from the source lock: {path}")


def build(archive, gyro_patch, work, output, jobs):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("requires x86_64 Linux")
    lock = json.loads((HERE / "source.json").read_bytes())
    require_file(archive, lock["upstream"])
    require_file(gyro_patch, lock["gyro_patch"])
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()) or any(output.iterdir()):
        raise ValueError("use empty, separate work and output directories")
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", work / "target")).resolve()
    env = dict(os.environ, CARGO_TARGET_DIR=str(target_dir))
    for variant in ("gyro", "stock"):
        tree = work / variant
        with tarfile.open(archive) as source:
            source.extractall(tree, filter="data")
        checkout, = tree.iterdir()
        for patch in ([gyro_patch] if variant == "gyro" else []) + [HERE / PATCH]:
            with patch.open("rb") as input_file:
                subprocess.run(["patch", "--fuzz=0", "-p1"], cwd=checkout, stdin=input_file, check=True)
        for command in ("test", "build"):
            subprocess.run(["cargo", command, "--release", "--locked", "--offline", "-j", str(jobs),
                            "--bin", "inputplumber"], cwd=checkout, env=env, check=True)
        shutil.copy2(target_dir / "release" / "inputplumber", output / f"inputplumber-{variant}")
    for name in ("deploy.py", "launch.sh"):
        shutil.copy2(HERE / name, output / name)
    with (output / "SHA256SUMS").open("x", newline="\n") as manifest:
        for file in sorted(output.iterdir()):
            if file.name == "SHA256SUMS":
                continue
            with file.open("rb") as handle:
                checksum = hashlib.file_digest(handle, "sha256").hexdigest()
            manifest.write(f"{checksum}  {file.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("upstream_tar", "gyro_patch", "work", "output"):
        parser.add_argument(name, type=lambda value: Path(value).resolve())
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    build(args.upstream_tar, args.gyro_patch, args.work, args.output, args.jobs)
