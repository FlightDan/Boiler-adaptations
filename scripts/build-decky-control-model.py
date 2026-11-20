"""Apply the locked Boiler Decky presentation to an explicit local model package."""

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


CHECKOUT = Path(__file__).resolve().parents[1]
LOADER = "payload/legacy/plugins/decky/PluginLoader"
INTEGRATION = "payload/legacy/integration/manifest.json"
SOURCE = "common/decky/control-labels/"
RUNTIME_LICENSES = "payload/legacy/licenses/runtime-inventory.json"
FRONTENDS = {
    "oxp3-cpu": ("OXP3-CPU", "OXP3 CPU", "common/decky/control-frontends/cpu/index.js"),
    "oxp3-fan": ("OXP3-Fan", "OXP3 Fan", "common/decky/control-frontends/fan/index.js"),
    "charging": ("OXP3-battery", "OXP3 Battery", "brands/onexplayer/common/battery/power/battery-plugin-index.js"),
    "oxp3-light": ("OXP3-Light", "OXP3 Light", "common/decky/control-frontends/light/index.js"),
}
LABELS = {
    "oxp3-cpu": {"en": "Boiler CPU Control", "zh": "Boiler 处理器控制"},
    "oxp3-fan": {"en": "Boiler Fan Control", "zh": "Boiler 风扇控制"},
    "charging": {"en": "Boiler Battery Control", "zh": "Boiler 电池控制"},
    "oxp3-light": {"en": "Boiler Lighting Control", "zh": "Boiler 灯效控制"},
}


def record(content):
    return {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def encoded(document):
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()


def source_reader(commit, confined):
    executable = os.environ.get("BOILER_GIT_EXE")
    if not executable or not Path(executable).is_file() or not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Explicit Git executable and full adaptation commit required")

    def git(*args):
        return subprocess.check_output([executable, "-C", str(CHECKOUT), *args])

    if (git("remote", "get-url", "origin").decode().strip() != "https://github.com/FlightDan/Boiler-adaptations.git"
            or git("cat-file", "-t", commit).strip() != b"commit"):
        raise ValueError("Expected a commit from the canonical adaptation checkout")

    def committed(path):
        content = git("show", commit + ":" + path)
        if confined(CHECKOUT, path).read_bytes() != content:
            raise ValueError("Source checkout differs from pinned commit: " + path)
        return content

    rows = json.loads(committed("model-source-files.json"))["files"]
    inventory = {row["path"]: row for row in rows}
    if len(inventory) != len(rows):
        raise ValueError("Duplicate canonical source path")

    def read(path):
        content = committed(path)
        if inventory[path] != dict(path=path, **record(content)):
            raise ValueError("Source inventory mismatch: " + path)
        return content

    return read


def build(base, base_manifest, loader, output, version, commit, installer_root):
    sys.path.insert(0, str(installer_root))
    from components import oxp3_full_efi_provider, x2_efi_provider
    from maintenance.updates import _version_key
    from protocol.capability_gates import assert_gates
    from protocol.manifest import confined, validate_package

    if (output.exists() or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in (output, *output.parents))
            or any(output.resolve().is_relative_to(root.resolve()) for root in (base, CHECKOUT, installer_root))):
        raise ValueError("Use a fresh unlinked output directory outside source and input roots")
    if not re.fullmatch(r"\d+(?:\.\d+){1,3}-localtest\.[A-Za-z0-9.-]+", version):
        raise ValueError("Use a local-test package version")

    manifest = validate_package(base, expected_manifest_sha256=base_manifest)
    providers = {"device:oxp3": oxp3_full_efi_provider, "device:x2-mini": x2_efi_provider}
    provider = providers[manifest["id"]]
    provider_lock = installer_root / "components" / (provider.__name__.rsplit(".", 1)[1] + ".lock.json")
    provider.verify(base, provider_lock)
    assert_gates(manifest, "base package")
    if manifest.get("trust") != {"status": "unsigned-development", "official_release": False}:
        raise ValueError("Base must be an unsigned development package")
    legacy = next(row for row in manifest["components"] if row["id"] == "oxp3:legacy-adaptation")
    if any(_version_key(version) <= _version_key(old) for old in (manifest["version"], legacy["version"])):
        raise ValueError("Candidate version must advance")

    read_source = source_reader(commit, confined)
    lock = json.loads(read_source(SOURCE + "source-lock.json"))
    def check_record(content, expected, label):
        if record(content) != {"size": expected["size"], "sha256": expected["sha256"]}:
            raise ValueError("Decky presentation input differs: " + label)
        return content

    def original(name):
        return confined(base, name).read_bytes()

    check_record(original(LOADER), lock["upstream"], LOADER)
    replacement = {
        LOADER: check_record(loader.read_bytes(), lock["output"], "derived Loader"),
    }
    upstream_source = "payload/legacy/plugins/decky/" + lock["upstream_source"]["source"]
    check_record(original(upstream_source), lock["upstream_source"], upstream_source)
    notes = {SOURCE + item["source"]: item for item in lock["corresponding_source"]}
    for path, item in notes.items():
        check_record(read_source(path), item, path)
    integration = json.loads(original(INTEGRATION))
    capabilities = {row["id"]: row for row in manifest["legacy_capabilities"]}
    selected = {}
    for group, (folder, identity, source_path) in FRONTENDS.items():
        capability = capabilities["oxp3:" + group]
        capability.update(name=LABELS[group], **LABELS[group])
        if capability["available"] is not True:
            continue
        payload = integration[group]
        target = "home/deck/homebrew/plugins/" + folder + "/"
        rows = {item["target"]: item for item in payload["files"]}
        if len(rows) != len(payload["files"]):
            raise ValueError("Duplicate integration target in " + group)
        raw_metadata = original("payload/legacy/integration/" + rows[target + "plugin.json"]["source"])
        if json.loads(raw_metadata)["name"] != identity:
            raise ValueError("Unexpected Decky identity for " + folder)

        def replace(relative, content):
            row = rows[target + relative]
            path = "payload/legacy/integration/" + row["source"]
            if path in replacement or not confined(base, path).is_file():
                raise ValueError("Unexpected integration payload: " + path)
            replacement[path] = content
            for key, value in record(content).items():
                if key in row:
                    row[key] = value
            return path

        selected[replace("dist/index.js", read_source(source_path))] = source_path
        if group == "oxp3-light":
            metadata = json.loads(raw_metadata)
            metadata["publish"]["description"] = "Control lighting zones, colors and brightness."
            replace("plugin.json", encoded(metadata))
            package_meta_path = "payload/legacy/integration/" + rows[target + "package.json"]["source"]
            package_meta = json.loads(original(package_meta_path))
            package_meta["description"] = "Boiler lighting controls for Decky."
            replace("package.json", encoded(package_meta))

    runtime_licenses = json.loads(original(RUNTIME_LICENSES))
    entries = [row for row in runtime_licenses["runtime"] if row["name"] == "Decky Loader"]
    if len(entries) != 1 or entries[0]["version"] != "3.3.1" or entries[0]["license"] != "GPL-2.0":
        raise ValueError("Missing original Decky GPL correspondence")
    entries[0]["boiler_presentation"] = {"source_commit": commit, "lock": SOURCE + "source-lock.json",
                                        "corresponding_source": list(notes)}
    replacement[RUNTIME_LICENSES] = encoded(runtime_licenses)
    replacement[INTEGRATION] = encoded(integration)
    old_rows = {row["path"]: row for row in manifest["files"]}
    if not replacement.keys() <= old_rows.keys():
        raise ValueError("Cannot add an unreviewed runtime file")
    for path in [*notes, SOURCE + "source-lock.json"]:
        replacement[path] = read_source(path)
        old_rows[path] = {"path": path}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".boiler-decky-", dir=output.parent) as scratch:
        stage = Path(scratch) / "candidate"
        package = stage / "package"
        package.mkdir(parents=True)
        for path, row in old_rows.items():
            destination = confined(package, path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if path in replacement:
                content = replacement[path]
                destination.write_bytes(content)
                row.update(record(content))
            else:
                shutil.copyfile(confined(base, path), destination)
        manifest["files"] = [old_rows[path] for path in sorted(old_rows)]
        legacy["version"] = manifest["version"] = version
        for component in manifest["components"]:
            for row in component.get("files", []):
                old = old_rows[row["source"]]
                row.update(size=old["size"], sha256=old["sha256"])
        manifest["source"]["decky_presentation"] = {
            "commit": commit, "base_manifest_sha256": base_manifest, "frontends": selected,
        }
        content = encoded(manifest)
        (package / "manifest.json").write_bytes(content)
        anchor = record(content)["sha256"]
        validate_package(package, expected_manifest_sha256=anchor)
        assert_gates(manifest, "Decky presentation package")
        if any(capabilities["oxp3:" + group]["name"] != label for group, label in LABELS.items()):
            raise ValueError("Shared control names differ from model capability labels")
        provider.verify(package, provider_lock)
        result = {"id": manifest["id"], "version": version, "source_commit": commit,
                  "manifest_sha256": anchor, "changed": sorted(replacement), "official_release": False}
        (stage / "verification.json").write_bytes(encoded(result))
        stage.rename(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--base-manifest", required=True)
    parser.add_argument("--loader", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--installer-root", required=True, type=Path)
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))
