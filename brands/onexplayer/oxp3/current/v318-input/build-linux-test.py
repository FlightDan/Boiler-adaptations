#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Package the TOON-selected OP3 input adaptation for company SteamOS testing."""
import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
VERSION = "2026.12.04.1"
BOOT_TEST_VERSION = "2026.12.08.1"
MODEL = "devices/onexplayer/oxp3.toon"


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    tool = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(tool)
    finally:
        sys.path.pop(0)
    return tool


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def checked_source(name, source_inventory):
    path, = (row for row in source_inventory if row["path"] == name)
    member = ROOT / name
    raw = member.read_bytes()
    if member.is_symlink() or len(raw) != path["size"] or checksum(raw) != path["sha256"]:
        raise ValueError(f"source differs from canonical inventory: {name}")
    return raw


def add(tar, bundle, name, raw):
    entry = tarfile.TarInfo(f"{bundle}/{name}")
    entry.mode = 0o644
    entry.size = len(raw)
    tar.addfile(entry, io.BytesIO(raw))


def checksums(content):
    return "".join(f"{checksum(raw)}  {name}\n" for name, raw in sorted(content.items())).encode()


def build(runtime, upstream, output, *, boot_test=False):
    version = BOOT_TEST_VERSION if boot_test else VERSION
    bundle = f"boiler-oxp3-input-{version}-linux-x86_64"
    manager = module(HERE / "manage.py", "oxp3_keyboard_manager")
    codec = module(ROOT / "scripts/common-device-sources.py", "canonical_model_codec")
    codec.validate_codec()
    inv = json.loads((ROOT / "model-source-files.json").read_bytes())["files"]
    model_data = checked_source(MODEL, inv)
    model = codec.toon_format.loads(model_data.decode(), strict=True)
    if model.get("canonical_id") != "device:onexplayer-oxp3":
        raise ValueError("expected the canonical OP3 model")
    component, = [row for row in model["components"] if row["id"] == "input"]
    prefix = HERE.relative_to(ROOT).as_posix() + "/"
    selected = {
        name.removeprefix(prefix): checked_source(name, inv)
        for name in component["sources"] if name.startswith(prefix)
    }
    runtime_manifest, members = manager.input_snapshot(runtime)
    for name in ("deploy.py", "launch.sh"):
        if selected[name] != members[name]:
            raise ValueError(f"runtime was built from different model source: {name}")
    for name in ("inputplumber-stock", "inputplumber-gyro"):
        if not members[name].startswith(b"\x7fELF\x02\x01") or members[name][18:20] != b"\x3e\x00":
            raise ValueError(f"expected x86_64 Linux ELF: {name}")
    entrypoints = ("boot-test.py", "manage.py") if boot_test else tuple(
        name for name in manager.FILES if not name.startswith("input/")
    )
    payload = {name: selected[name] for name in entrypoints}
    payload.update({f"input/{name}": raw for name, raw in members.items()})
    payload["SHA256SUMS"] = checksums(payload)

    source_lock = json.loads(selected["source.json"])
    source = {
        "InputPlumber-v0.78.0.tar.gz": upstream.read_bytes(),
        "inputplumber-0.78.0-oxp3-gyro.patch": checked_source(source_lock["gyro_patch"]["path"], inv),
        "LICENSE-AGPL-3.0": (ROOT / "LICENSE").read_bytes(),
    }
    for member, key in (("InputPlumber-v0.78.0.tar.gz", "upstream"),
                        ("inputplumber-0.78.0-oxp3-gyro.patch", "gyro_patch")):
        if (len(source[member]), checksum(source[member])) != (source_lock[key]["size"], source_lock[key]["sha256"]):
            raise ValueError(f"corresponding source differs from lock: {member}")
    boot_sources = {"BOOT-TEST.md", "boot-test.py", "boot-test-menu.sh.in"}
    excluded = {"LINUX-TEST.md"} if boot_test else {"LINUX-TEST.md"} | boot_sources
    source.update({name: raw for name, raw in selected.items() if name not in excluded})
    payload.update({f"source/{name}": raw for name, raw in source.items()})
    manifest_sha = checksum(payload["SHA256SUMS"])
    documentation = "BOOT-TEST.md" if boot_test else "LINUX-TEST.md"
    instructions = selected[documentation].decode().replace("@MANIFEST_SHA256@", manifest_sha)
    instructions = instructions.replace("@BUNDLE@", bundle)
    payload["README.md"] = instructions.encode()
    scope = "OP3 current-boot InputPlumber test" if boot_test else "unsigned local Linux OP3 adaptation test"
    receipt = {"version": version, "model": model["canonical_id"], "component": component["id"],
               "source_model_sha256": checksum(model_data), "runtime_manifest_sha256": runtime_manifest,
               "installer_manifest_sha256": manifest_sha, "scope": scope}
    payload["build-receipt.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    payload["FILES.sha256"] = checksums(payload)
    output.mkdir(exist_ok=False, parents=True)
    archive = output / f"{bundle}.tar.gz"
    with tarfile.open(archive, "x:gz", compresslevel=6) as tar:
        for name, raw in sorted(payload.items()):
            add(tar, bundle, name, raw)
    with tarfile.open(archive, "r:gz") as tar:
        verified = {}
        for item in tar.getmembers():
            name = item.name.removeprefix(f"{bundle}/")
            if not item.isfile() or name not in payload or name in verified:
                raise ValueError("unexpected archive member")
            verified[name] = tar.extractfile(item).read()
        if verified != payload:
            raise ValueError("archive round-trip differs from the inspected inputs")
    archive_sha = checksum(archive.read_bytes())
    (output / "SHA256SUMS").write_text(f"{archive_sha}  {archive.name}\n", encoding="ascii")
    receipt.update(archive=archive.name, bytes=archive.stat().st_size, sha256=archive_sha)
    if boot_test:
        contents = selected["boot-test-menu.sh.in"].decode()
        contents = contents.replace("@BUNDLE@", bundle).replace("@ARCHIVE_SHA256@", archive_sha)
        menu = output / "op3-input-menu.sh"
        menu.write_text(contents.replace("@MANIFEST_SHA256@", manifest_sha), encoding="utf-8", newline="\n")
        menu.chmod(0o755)
        instructions_file = output / "使用说明.md"
        instructions_file.write_text(instructions, encoding="utf-8", newline="\n")
        complete = output / f"{bundle}-complete.zip"
        with zipfile.ZipFile(complete, "x") as archive_zip:
            for path in (archive, menu, instructions_file):
                archive_zip.write(path, path.name)
        with zipfile.ZipFile(complete) as archive_zip:
            expected = {path.name: path.read_bytes() for path in (archive, menu, instructions_file)}
            if archive_zip.namelist() != list(expected) or any(
                archive_zip.read(name) != raw for name, raw in expected.items()
            ):
                raise ValueError("complete ZIP differs from diagnostic package")
        receipt["complete_zip"] = {"name": complete.name, "size": complete.stat().st_size,
                                   "sha256": checksum(complete.read_bytes())}
    (output / "release-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "upstream", "output"):
        cli.add_argument(name, type=lambda value: Path(value).resolve())
    cli.add_argument("--boot-test", action="store_true", help="build the temporary boot diagnosis bundle")
    args = cli.parse_args()
    print(json.dumps(build(args.runtime, args.upstream, args.output, boot_test=args.boot_test), indent=2))
