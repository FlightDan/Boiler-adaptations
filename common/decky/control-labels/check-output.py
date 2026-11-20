import importlib.util
from pathlib import Path
import struct
import sys

module_path = Path(sys.argv[1])
source = Path(sys.argv[2])
output = Path(sys.argv[3])
destination = Path(sys.argv[4])
spec = importlib.util.spec_from_file_location("boiler_decky_labels", module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

before = source.read_bytes()
after = output.read_bytes()
old_rows, old_cookie = module.read_archive(before)
new_rows, new_cookie = module.read_archive(after)
assert old_cookie == new_cookie and old_rows.keys() == new_rows.keys()
changed = []
for name in old_rows:
    old, new = old_rows[name], new_rows[name]
    if old != new:
        changed.append(name)
        assert name in (module.MAIN, module.SETTINGS)
        assert new["plain"] == module.transform(name, old["plain"])
        (destination / (name.rsplit("/", 1)[1] + ".mjs")).write_bytes(new["plain"])
assert set(changed) == {module.MAIN, module.SETTINGS}

def load_segments(data):
    header = struct.unpack_from("<16sHHIQQQIHHHHHH", data)
    assert header[0].startswith(b"\x7fELF\x02\x01")
    offset, entry_size, count = header[5], header[9], header[10]
    result = []
    for i in range(count):
        kind, flags, start, vaddr, physical, size, memory, align = struct.unpack_from("<IIQQQQQQ", data, offset + i * entry_size)
        if kind == 1:
            contents = bytearray(data[start:start + size])
            if start == 0:
                # objcopy relocates the ELF section-header table, which is
                # referenced in the first load segment's ELF header.
                contents[40:48] = b"\0" * 8
            result.append((flags, vaddr, physical, memory, align, bytes(contents)))
    return result

assert load_segments(before) == load_segments(after), "ELF loadable segments differ"
print(f"verified {len(old_rows)} archive members and all ELF load segments")
