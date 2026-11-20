"""Build an explicitly pinned local enrollment correction on top of a model package."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

CHECKOUT = Path(__file__).resolve().parents[1]
BRIDGE = "common/fingerprint/enrollment/"
FTE = "common/fingerprint/model/FTE3600/enrollment/"
NATIVE = "fingerprint/native/lib/libfprint-2.so.2"
VERSION = "2026.11.21.19-localtest.enrollment"
DECKY_LOCK = "common/decky/control-labels/source-lock.json"
DECKY_INTEGRATION = "payload/legacy/integration/"
DECKY_FRONTENDS = {
    "oxp3-cpu": ("OXP3-CPU", "common/decky/control-frontends/cpu/index.js"),
    "oxp3-fan": ("OXP3-Fan", "common/decky/control-frontends/fan/index.js"),
    "charging": ("OXP3-battery", "brands/onexplayer/common/battery/power/battery-plugin-index.js"),
    "oxp3-light": ("OXP3-Light", "common/decky/control-frontends/light/index.js"),
}


def stamp(raw):
    return {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def verify_inherited_decky(base, manifest, installer, read, confined, commit):
    """Bind the unchanged Decky runtime to the new snapshot while retaining its origin."""
    presentation = manifest["source"]["decky_presentation"]
    producer = presentation.get("producer_commit", presentation["commit"])
    if not re.fullmatch("[a-f0-9]{40}", producer):
        raise ValueError("Missing inherited Decky producer commit")
    lock_raw = read(DECKY_LOCK)
    lock = json.loads(lock_raw)
    official = json.loads((installer / "components/locks/decky.json").read_bytes())

    def checked(path, expected):
        record = {"size": expected["size"], "sha256": expected["sha256"]}
        if stamp(confined(base, path).read_bytes()) != record:
            raise ValueError("Inherited Decky payload differs: " + path)

    if (lock["kind"] != "BoilerDeckyPresentationDerivative" or lock["schema_version"] != 1
            or lock["upstream"] != {key: official["file"][key] for key in ("size", "sha256")}
            or not any(all(row[key] == value for key, value in lock["upstream_source"].items())
                       for row in official["notices"])):
        raise ValueError("Inherited Decky source lock differs from the approved upstream")
    checked(DECKY_LOCK, stamp(lock_raw))
    checked("payload/legacy/plugins/decky/PluginLoader", lock["output"])
    checked("payload/legacy/plugins/decky/" + lock["upstream_source"]["source"], lock["upstream_source"])
    notices = []
    for entry in lock["corresponding_source"]:
        path = str(Path(DECKY_LOCK).parent.joinpath(entry["source"]).as_posix())
        raw = read(path)
        if stamp(raw) != {key: entry[key] for key in ("size", "sha256")}:
            raise ValueError("Inherited Decky corresponding source differs: " + path)
        checked(path, entry)
        notices.append(path)

    runtime = json.loads(confined(base, "payload/legacy/licenses/runtime-inventory.json").read_bytes())
    licenses = [row for row in runtime["runtime"] if row["name"] == "Decky Loader"]
    expected = {"source_commit": producer, "lock": DECKY_LOCK, "corresponding_source": notices}
    if (len(licenses) != 1 or licenses[0]["version"] != official["version"]
            or licenses[0]["license"] != lock["license"] or licenses[0]["boiler_presentation"] != expected):
        raise ValueError("Inherited Decky correspondence provenance differs")

    integration = json.loads(confined(base, DECKY_INTEGRATION + "manifest.json").read_bytes())
    frontends = {}
    for group, (folder, source) in DECKY_FRONTENDS.items():
        target = "home/deck/homebrew/plugins/" + folder + "/dist/index.js"
        matches = [row["source"] for row in integration[group]["files"] if row["target"] == target]
        if len(matches) != 1:
            raise ValueError("Missing inherited Decky frontend: " + target)
        path = DECKY_INTEGRATION + matches[0]
        checked(path, stamp(read(source)))
        frontends[path] = source
    if presentation["frontends"] != frontends:
        raise ValueError("Inherited Decky frontend provenance differs")
    presentation.update(commit=commit, producer_commit=producer)



def build(base, anchor, installer, commit, output, library):
    sys.path.insert(0, str(installer))
    from components import oxp3_full_efi_provider, x2_efi_provider
    from maintenance.updates import _version_key
    from protocol.manifest import confined, validate_package
    from protocol.capability_gates import assert_gates

    git = os.environ.get("BOILER_GIT_EXE")
    if not git or not Path(git).is_file() or not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Explicit Git executable and full source commit required")
    if (subprocess.check_output([git, "-C", str(CHECKOUT), "remote", "get-url", "origin"]).strip()
            != b"https://github.com/FlightDan/Boiler-adaptations.git"):
        raise ValueError("Expected canonical adaptations checkout")

    def committed(name):
        return subprocess.check_output([git, "-C", str(CHECKOUT), "show", commit + ":" + name])

    entries = json.loads(committed("model-source-files.json"))["files"]
    sources = {row["path"]: row for row in entries}
    if len(sources) != len(entries):
        raise ValueError("Duplicate source inventory")

    def read(name):
        data = committed(name)
        if sources[name] != dict(path=name, **stamp(data)) or confined(CHECKOUT, name).read_bytes() != data:
            raise ValueError("Canonical source differs: " + name)
        return data

    if (output.exists() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in (output, *output.parents))
            or any(output.resolve().is_relative_to(root.resolve()) for root in (base, CHECKOUT, installer))):
        raise ValueError("Use a fresh output outside source and input directories")
    manifest = validate_package(base, expected_manifest_sha256=anchor)
    if manifest.get("trust") != {"status": "unsigned-development", "official_release": False}:
        raise ValueError("Requires an explicit local test base")
    identity = manifest["id"]
    provider = {"device:oxp3": oxp3_full_efi_provider, "device:x2-mini": x2_efi_provider}[identity]
    lock_file = installer / "components" / (provider.__name__.rsplit(".", 1)[1] + ".lock.json")
    provider.verify(base, lock_file)
    assert_gates(manifest, "base")
    verify_inherited_decky(base, manifest, installer, read, confined, commit)
    component = next(row for row in manifest["components"] if row["id"] == "oxp3:fingerprint-unlock")
    if any(_version_key(VERSION) <= _version_key(old) for old in (manifest["version"], component["version"])):
        raise ValueError("Candidate version must increase")
    rows = {row["path"]: row for row in manifest["files"]}
    component_rows = {row["source"]: row for row in component["files"]}
    replacements, used = {}, {}

    def replace(logical, original, data):
        if stamp(confined(base, logical).read_bytes()) != original or logical not in component_rows:
            raise ValueError("Unexpected enrollment component preimage: " + logical)
        replacements[logical] = data
        row = component_rows[logical]
        row.update(stamp(data))

    bridge_lock_name = BRIDGE + "source-lock.json"
    bridge_lock_bytes = read(bridge_lock_name)
    bridge_lock = json.loads(bridge_lock_bytes)
    if bridge_lock["upstream_commit"] != "8be889082ebf4e8df6ad706857d2f59bd701d070":
        raise ValueError("Unexpected public bridge base")
    for name in ("main.py", "index.js"):
        source = BRIDGE + name
        data = read(source)
        pin = bridge_lock["files"][name]
        if stamp(data) != pin["output"]:
            raise ValueError("Enrollment result differs from reviewed source: " + source)
        logical = "fingerprint/profile/common/fingerprint/bridge/" + name
        replace(logical, pin["base"], data)
        used[logical] = source
    replacements[bridge_lock_name] = bridge_lock_bytes

    if identity == "device:x2-mini":
        if library is None:
            raise ValueError("Supply the independently retained FT9365 retry library")
        native_lock_name = FTE + "source-lock.json"
        native_bytes = read(native_lock_name)
        pin = json.loads(native_bytes)
        runtime = library.read_bytes()
        if stamp(runtime) != pin["output"] or not runtime.startswith(b"\x7fELF"):
            raise ValueError("Unexpected FT9365 preview library")
        replace(NATIVE, pin["base"], runtime)
        replacements[native_lock_name] = native_bytes
        for name, expected in pin["recipe"].items():
            source = FTE + name
            data = read(source)
            if stamp(data) != expected:
                raise ValueError("FT9365 build recipe differs: " + source)
            replacements[source] = data
    elif library is not None:
        raise ValueError("The native preview is for X2 Mini only")

    metadata = {"commit": commit, "base_manifest_sha256": anchor, "bridge": used}
    if library is not None:
        metadata["native_preview"] = FTE + "source-lock.json"
    manifest["source"]["fingerprint_enrollment"] = metadata
    manifest["version"] = component["version"] = VERSION
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".boiler-enrollment-", dir=output.parent) as tmp:
        work = Path(tmp) / "candidate"
        package = work / "package"
        package.mkdir(parents=True)
        for name in sorted(rows.keys() | replacements.keys()):
            destination = confined(package, name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if name in replacements:
                raw = replacements[name]
                destination.write_bytes(raw)
                rows[name] = dict(path=name, **stamp(raw))
            else:
                shutil.copyfile(confined(base, name), destination)
        manifest["files"] = [rows[name] for name in sorted(rows)]
        raw = encode(manifest)
        (package / "manifest.json").write_bytes(raw)
        manifest_anchor = stamp(raw)["sha256"]
        validate_package(package, expected_manifest_sha256=manifest_anchor)
        provider.verify(package, lock_file)
        assert_gates(manifest, "enrollment candidate")
        with zipfile.ZipFile(work / "fingerprint-component.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("component.json", encode(component))
            for row in component["files"]:
                archive.write(confined(package, row["source"]), row["source"])
            for name in replacements.keys() - component_rows.keys():
                archive.write(confined(package, name), name)
        proof = {"model": identity, "version": VERSION, "source_commit": commit,
                 "manifest_sha256": manifest_anchor, "modified_targets": sorted(
                     component_rows[name]["target"] for name in component_rows.keys() & replacements.keys())}
        (work / "verification.json").write_bytes(encode(proof))
        work.rename(output)
        return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--anchor", required=True)
    parser.add_argument("--installer", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--library", type=Path)
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))
