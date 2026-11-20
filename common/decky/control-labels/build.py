"""Build a Decky 3.3.1 presentation derivative from the locked upstream binary."""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib

EXPECTED_SIZE = 35277600
EXPECTED_SHA256 = "7bb73b0502c49e7194f34f9ce4ddb6777764e9277d7a5e54665f66460d50c315"
MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE = struct.Struct("!8sIIII64s")
ENTRY = struct.Struct("!IIIIBc")
MAIN = "decky_loader/static/chunk-BGj5f-iz.js"
SETTINGS = "decky_loader/static/chunk-Db6iRAVt.js"
NAMES = {
    "OXP3 CPU": "Boiler CPU Control",
    "OXP3 Fan": "Boiler Fan Control",
    "OXP3 Battery": "Boiler Battery Control",
    "OXP3 Light": "Boiler Lighting Control",
}
ALIAS = (
    "const boilerDisplayName = (name) => { switch (name) { "
    "case 'OXP3 CPU': return 'Boiler CPU Control'; case 'OXP3 Fan': return 'Boiler Fan Control'; "
    "case 'OXP3 Battery': return 'Boiler Battery Control'; case 'OXP3 Light': return 'Boiler Lighting Control'; "
    "default: return name; } };\n"
)


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_archive(data):
    position = data.rfind(MAGIC)
    require(position >= 0 and position + COOKIE.size <= len(data), "CArchive cookie missing")
    magic, length, toc_offset, toc_length, version, library = COOKIE.unpack_from(data, position)
    start = position + COOKIE.size - length
    require(magic == MAGIC and start >= 0 and toc_offset + toc_length == length - COOKIE.size,
            "Unexpected CArchive bounds")
    rows = {}
    index = start + toc_offset
    end = index + toc_length
    while index < end:
        size, offset, packed, unpacked, compressed, kind = ENTRY.unpack_from(data, index)
        require(size >= ENTRY.size + 1 and index + size <= end and offset + packed <= toc_offset,
                "Invalid CArchive entry")
        name = data[index + ENTRY.size:index + size].rstrip(b"\0").decode("utf-8")
        require(name not in rows, "Duplicate CArchive entry")
        payload = data[start + offset:start + offset + packed]
        plain = zlib.decompress(payload) if compressed else payload
        require(len(plain) == unpacked, "Invalid decompressed CArchive length")
        rows[name] = dict(payload=payload, plain=plain, compressed=compressed, kind=kind)
        index += size
    require(index == end, "Invalid CArchive index")
    return rows, (version, library)


def replace_once(text, before, after):
    require(text.count(before) == 1, "Expected exactly one display location: " + before)
    return text.replace(before, after)


def transform(name, plain):
    text = plain.decode("utf-8")
    if name == MAIN:
        text = replace_once(text, "const TitleView = () => {", ALIAS + "const TitleView = () => {")
        text = replace_once(text, "children: activePlugin.name })", "children: boilerDisplayName(activePlugin.name) })")
        text = replace_once(text, 'children: [icon, SP_JSX.jsx("div", { children: name }),',
                            'children: [icon, SP_JSX.jsx("div", { children: boilerDisplayName(name) }),')
    elif name == SETTINGS:
        text = replace_once(text, "const PluginListLabel = ({", ALIAS + "const PluginListLabel = ({")
        text = replace_once(text, "children: [name, version &&", "children: [boilerDisplayName(name), version &&")
        for key in ("uninstall.title", "uninstall.desc", "disable.title", "disable.desc"):
            old = "t('PluginLoader.plugin_" + key + "', { name })"
            new = "t('PluginLoader.plugin_" + key + "', { name: boilerDisplayName(name) })"
            text = replace_once(text, old, new)
    else:
        raise ValueError("Unrecognized frontend resource")
    # The upstream source maps describe the unmodified frontend, so prevent a
    # debugger from silently presenting those maps for the revised resources.
    text, count = re.subn(r"\n?//# sourceMappingURL=[^\n]+\s*$", "\n", text)
    require(count == 1, "Expected one upstream source map reference")
    return text.encode("utf-8")


def assemble(rows, cookie):
    data = bytearray()
    toc = bytearray()
    for name, row in rows.items():
        encoded_name = name.encode("utf-8") + b"\0"
        size = (ENTRY.size + len(encoded_name) + 15) & ~15
        toc.extend(ENTRY.pack(size, len(data), len(row["payload"]), len(row["plain"]),
                              row["compressed"], row["kind"]))
        toc.extend(encoded_name)
        toc.extend(b"\0" * (size - ENTRY.size - len(encoded_name)))
        data.extend(row["payload"])
    version, library = cookie
    offset = len(data)
    data.extend(toc)
    data.extend(COOKIE.pack(MAGIC, len(data) + COOKIE.size, offset, len(toc), version, library))
    return bytes(data)


def build(source, output):
    require(not output.exists(), "Output already exists")
    original = source.read_bytes()
    require(len(original) == EXPECTED_SIZE and digest(original) == EXPECTED_SHA256,
            "Decky input differs from the locked upstream binary")
    rows, cookie = read_archive(original)
    require(MAIN in rows and SETTINGS in rows, "Locked frontend resources missing")
    patched = {key: dict(value) for key, value in rows.items()}
    for name in (MAIN, SETTINGS):
        patched[name]["plain"] = transform(name, rows[name]["plain"])
        require(rows[name]["compressed"] == 1, "Expected compressed frontend")
        patched[name]["payload"] = zlib.compress(patched[name]["plain"], 9)
    with tempfile.TemporaryDirectory(prefix="boiler-decky-", dir=output.parent) as directory:
        section = Path(directory) / "pydata"
        result = Path(directory) / "PluginLoader"
        section.write_bytes(assemble(patched, cookie))
        subprocess.run(["objcopy", "--update-section", "pydata=" + str(section),
                        str(source), str(result)], check=True)
        candidate = result.read_bytes()
        after, after_cookie = read_archive(candidate)
        require(after_cookie == cookie and set(after) == set(rows), "CArchive structure changed")
        for name in rows:
            expected = patched[name] if name in (MAIN, SETTINGS) else rows[name]
            require(after[name] == expected, "Unexpected resource change: " + name)
        output.write_bytes(candidate)
        output.chmod(source.stat().st_mode & 0o777)
    print(f"{output} {len(candidate)} {digest(candidate)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.input.resolve(strict=True), args.output.absolute())
