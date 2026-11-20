"""Refresh the shared Opti2XMX payload in a reviewed local ONEXPLAYER package."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZipFile

SOURCE = "common/graphics/intel/opti2xmx/local-candidate-lock.json"
BASE = "payload/legacy/"
INTEGRATION = BASE + "integration/"
PLUGIN_TARGET = "home/deck/homebrew/plugins/opti2xmx/"
RUNTIME_TARGET = "home/deck/.local/share/opti2xmx/runtime.json"


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def file_hash(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_file(path, expected, safe_path):
    path = safe_path(path)
    if path.stat().st_size != expected["size"] or file_hash(path) != expected["sha256"]:
        raise ValueError(f"Opti input differs from canonical lock: {path.name}")
    return path


def build(project, base, anchor, plugin_zip, runtime_tar, output, version):
    sys.path.insert(0, str(project.resolve()))
    from components import oxp3_full_efi_provider, x2_efi_provider
    from maintenance.updates import _version_key
    from protocol.capability_gates import assert_gates
    from protocol.manifest import confined, validate_package
    from protocol.local import _safe_path
    from protocol.resource_pool import decoder
    from scripts.resources.model_source import onexplayer_source, sources

    project, base, output = map(_safe_path, (project, base, output))
    if output.exists() or output.is_relative_to(base) or output.is_relative_to(project):
        raise ValueError("Use a fresh output directory outside sources and the base package")
    manifest = validate_package(base, expected_manifest_sha256=anchor)
    if manifest.get("trust") != {"status": "unsigned-development", "official_release": False}:
        raise ValueError("Expected an unsigned local-test base")
    assert_gates(manifest, "Opti base")
    model = manifest["id"].removeprefix("device:")
    if model not in ("oxp3", "x2-mini") or "-localtest." not in version or _version_key(version) <= _version_key(manifest["version"]):
        raise ValueError("Expected ONEXPLAYER identity and increasing local-test version")
    provider = oxp3_full_efi_provider if model == "oxp3" else x2_efi_provider
    lock_name = "oxp3_full_efi_provider.lock.json" if model == "oxp3" else "x2_efi_provider.lock.json"
    provider_lock = provider.lock_for(manifest, project / "components" / lock_name)
    provider.verify(base, provider_lock)

    snapshot = project / "adaptations"
    names = {name.removeprefix("adaptations/") for name in sources(project)}
    toon_path = onexplayer_source(names, model)
    toon = decoder(snapshot).loads(confined(snapshot, toon_path).read_text(encoding="utf-8"), strict=True)
    row = next(item for item in toon["components"] if item["id"] == "opti2xmx")
    snapshot_inventory = json.loads(confined(snapshot, "model-source-files.json").read_bytes())
    if SOURCE not in row["sources"] or SOURCE not in {entry["path"] for entry in snapshot_inventory["files"]}:
        raise ValueError("The model TOON must select the reviewed shared Opti lock")
    lock_bytes = confined(snapshot, SOURCE).read_bytes()
    lock = json.loads(lock_bytes)
    if (lock["kind"], lock["schema_version"], lock["repository"]) != ("BoilerOptiModelInputs", 1, "FlightDan/Opti2XMX"):
        raise ValueError("Invalid canonical Opti input lock")
    plugin = lock["plugin"]
    runtime = lock["runtime"]
    plugin_zip = check_file(plugin_zip, plugin, _safe_path)
    runtime_tar = check_file(runtime_tar, runtime, _safe_path)
    with ZipFile(plugin_zip) as archive:
        expected = {"opti2xmx/" + name for name in plugin["files"]}
        if set(archive.namelist()) != expected or len(archive.infolist()) != len(expected):
            raise ValueError("Unexpected Opti ZIP members")
        members = {name: archive.read("opti2xmx/" + name) for name in plugin["files"]}
    if {name: sha256(data).hexdigest() for name, data in members.items()} != plugin["files"]:
        raise ValueError("Opti ZIP members differ from the canonical lock")

    descriptor = dict(schema=1, version=runtime["version"], size_bytes=runtime["size"], sha256=runtime["sha256"],
                      published=True, url=runtime["url"])
    if json.loads(members["package.json"])["version"] != plugin["version"] or json.loads(members["runtime-source.json"]) != descriptor:
        raise ValueError("Opti version or runtime provenance differs from the canonical lock")
    if json.loads(members["fsr-source.json"])["distribution"] != "user-provided-local-import":
        raise ValueError("Unexpected FSR distribution policy")

    integration_path = INTEGRATION + "manifest.json"
    integration = json.loads(confined(base, integration_path).read_bytes())
    group = integration["opti2xmx"]
    by_target = {item["target"]: item for item in group["files"]}
    if len(by_target) != len(group["files"]) or {t.removeprefix(PLUGIN_TARGET) for t in by_target if t.startswith(PLUGIN_TARGET)} != members.keys():
        raise ValueError("Opti plugin target set differs from reviewed package ownership")
    replacements = {INTEGRATION + by_target[PLUGIN_TARGET + name]["source"]: data for name, data in members.items()}
    runtime_config = INTEGRATION + by_target[RUNTIME_TARGET]["source"]
    config = json.loads(confined(base, runtime_config).read_bytes())
    # The hash-locked legacy installer expands this archive under its original
    # prefix. Keep the transaction targets and record the actual runtime version.
    expected_config = {"package": "/opt/oxp3-opti2xmx/20261005/runtime",
                       "sr": "/opt/oxp3-opti2xmx/20261005/sdk/libxess.dll"}
    if any(config.get(key) != value for key, value in expected_config.items()):
        raise ValueError("Unexpected pre-existing Opti runtime layout")
    replacements[runtime_config] = encoded(dict(expected_config, version=runtime["version"], sha256=runtime["sha256"]))
    runtime_path = INTEGRATION + group["runtime_archive"]
    if runtime_path != INTEGRATION + "opti2xmx/runtime.tar.gz":
        raise ValueError("Unexpected legacy Opti runtime archive")
    for item in group["files"]:
        raw = replacements.get(INTEGRATION + item["source"])
        if raw is not None:
            if "size" in item:
                item["size"] = len(raw)
            if "sha256" in item:
                item["sha256"] = sha256(raw).hexdigest()
    group["version"] = plugin["version"]
    replacements[integration_path] = encoded(integration)
    for name in ("LICENSE", "opti-archive-files.json"):
        replacements[BASE + "components/opti2xmx/" + name] = members[name]
    path = BASE + "components/opti2xmx/deployment.json"
    deployment = json.loads(confined(base, path).read_bytes())
    if deployment["schema"] != 1 or deployment["contains_game_state"] is not False:
        raise ValueError("Unexpected legacy Opti deployment contract")
    deployment.update(plugin_version=plugin["version"], plugin_sha256=plugin["sha256"],
                      runtime=descriptor, files=plugin["files"])
    replacements[path] = encoded(deployment)

    capability = next(item for item in manifest["legacy_capabilities"] if item["id"] == "oxp3:opti2xmx")
    if not capability["available"] or set(capability["targets"]) != by_target.keys():
        raise ValueError("Unexpected Opti selection or ownership metadata")
    capability["payload_version"] = plugin["version"]
    catalog_path = BASE + "components/catalog.json"
    catalog = json.loads(confined(base, catalog_path).read_bytes())
    catalog_entry = next(item for item in catalog["components"] if item["id"] == "opti2xmx")
    _, separator, label = catalog_entry["name"].partition(" XMX")
    if not separator:
        raise ValueError("Unexpected Opti catalog label")
    catalog_entry.update(name=f"Opti2XMX {plugin['version']} · XMX{label}", version=plugin["version"],
                         default=row["default"])
    replacements[catalog_path] = encoded(catalog)
    update = next(item for item in manifest["payload_updates"] if item["kind"] == "local-test-opti-offline-v1")
    if update["file_count"] != len(by_target) or update["contains_game_state"] is not False:
        raise ValueError("Unexpected Opti payload update metadata")
    update["plugin"] = dict(version=plugin["version"], filename=plugin["name"], size_bytes=plugin["size"],
                            sha256=plugin["sha256"],
                            url="https://github.com/FlightDan/Opti2XMX/tree/" + lock["source_commit"])
    update["retained_runtime"] = descriptor
    manifest["version"] = version
    manifest["source"]["opti_model_refresh"] = {
        "base_manifest_sha256": anchor,
        "source_commit": lock["source_commit"],
        "lock_sha256": sha256(lock_bytes).hexdigest(),
    }
    legacy = next(item for item in manifest["components"] if item["id"] == "oxp3:legacy-adaptation")
    legacy["version"] = version
    inventory = {item["path"]: item for item in manifest["files"]}
    if not {*replacements, runtime_path} <= inventory.keys():
        raise ValueError("Opti refresh targets unowned package files")
    for name, raw in replacements.items():
        inventory[name].update(size=len(raw), sha256=sha256(raw).hexdigest())
    inventory[runtime_path].update(size=runtime["size"], sha256=runtime["sha256"])

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".opti-model-", dir=output.parent) as temporary:
        stage = Path(temporary) / "stage"
        package = stage / "package"
        package.mkdir(parents=True)
        for name in sorted(inventory):
            file = confined(package, name)
            file.parent.mkdir(parents=True, exist_ok=True)
            if name in replacements:
                file.write_bytes(replacements[name])
            else:
                shutil.copyfile(runtime_tar if name == runtime_path else confined(base, name), file)
        raw = encoded(manifest)
        (package / "manifest.json").write_bytes(raw)
        result = {"id": manifest["id"], "version": version, "manifest_sha256": sha256(raw).hexdigest(),
                  "plugin_version": plugin["version"], "runtime_version": runtime["version"]}
        validate_package(package, expected_manifest_sha256=result["manifest_sha256"])
        provider.verify(package, provider_lock)
        assert_gates(manifest, "Opti candidate")
        (stage / "verification.json").write_bytes(encoded(result))
        stage.rename(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("project", "base", "plugin-zip", "runtime-tar", "output"):
        parser.add_argument("--" + argument, type=Path, required=True)
    parser.add_argument("--anchor", required=True)
    parser.add_argument("--version", required=True)
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))
