#!/usr/bin/env python3
"""Apply or reverse the OXP3 Steam dashboard keyboard guard.

Exit 0: handled or no owned patch to restore; 2: absent, unsupported, or
changed during processing; 1: operational error. Steam is not restarted.
"""
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ASSET = Path.home() / ".local/share/Steam/steamui/sp.js"
START = b"OnModalKeyboardMessage(Zt){"
END = b"}OnDismissKeyboardMessage(Zt){"
OLD = b"if(Zt.nAppID!=Wr.sc&&sr.MainRunningAppID!=Zt.nAppID)return;"
NEW = b"if(Zt.nAppID!=Wr.sc&&sr.MainRunningAppID!=Zt.nAppID&&!(Zt.bChordInvoked&&Zt.nAppID===769&&sr.MainRunningAppID==null&&sr.IsMainGamepadUIWindow()&&(0,pe.j3)(!0).IN_GAMESCOPE))return;"
CONTEXT = b"(0,pe.j3)(!0).IN_GAMESCOPE"
IDENT = rb"[$A-Za-z_][$A-Za-z_0-9]*"
HANDLER = re.compile(rb"OnModalKeyboardMessage\((?P<msg>" + IDENT + rb")\)\{")
DISMISS = re.compile(rb"\}OnDismissKeyboardMessage\(" + IDENT + rb"\)\{")
GETTER = re.compile(rb"\(0," + IDENT + rb"\." + IDENT + rb"\)\(!0\)\.IN_GAMESCOPE")
GUARD = re.compile(
    rb"if\((?P<msg>" + IDENT + rb")\.nAppID!=(?P<const>" + IDENT + rb")\.(?P<field>" + IDENT +
    rb")&&(?P<window>" + IDENT + rb")\.MainRunningAppID!=(?P=msg)\.nAppID"
    rb"(?P<patch>&&!\((?P=msg)\.bChordInvoked&&(?P=msg)\.nAppID===769&&"
    rb"(?P=window)\.MainRunningAppID==null&&(?P=window)\.IsMainGamepadUIWindow\(\)&&"
    rb"(?P<getter>\(0," + IDENT + rb"\." + IDENT + rb"\)\(!0\)\.IN_GAMESCOPE)\))?\)return;"
)


def transform(data, action):
    """Return (status, bytes); never edit an unrecognized handler."""
    starts, ends = list(HANDLER.finditer(data)), list(DISMISS.finditer(data))
    if len(starts) != 1 or len(ends) != 1:
        return "unsupported keyboard handler", data
    start, end = starts[0].start(), ends[0].start()
    if end <= start:
        return "unsupported keyboard handler", data
    body = data[start:end]
    guards = list(GUARD.finditer(body))
    if len(guards) != 1 or guards[0].group("msg") != starts[0].group("msg"):
        return "unsupported keyboard guard", data
    guard = guards[0]
    context = body[:guard.start()] + body[guard.end():]
    getters = set(GETTER.findall(context))
    if (b"bChordInvoked" not in context or
            b"SetVirtualKeyboardVisible" not in context or len(getters) != 1 or
            (guard.group("getter") is not None and guard.group("getter") not in getters)):
        return "unsupported keyboard guard", data
    msg, window = guard.group("msg"), guard.group("window")
    old_guard = (b"if(" + msg + b".nAppID!=" + guard.group("const") + b"." + guard.group("field") +
                 b"&&" + window + b".MainRunningAppID!=" + msg + b".nAppID)return;")
    new_guard = (old_guard[:-len(b")return;")] + b"&&!(" + msg + b".bChordInvoked&&" + msg +
                 b".nAppID===769&&" + window + b".MainRunningAppID==null&&" + window +
                 b".IsMainGamepadUIWindow()&&" + next(iter(getters)) + b"))return;")
    new = guard.group("patch") is not None
    if action == "check":
        return ("patched guard" if new else "original guard"), data
    if action == "apply" and not new:
        return "applied", data[:start + guard.start()] + new_guard + data[start + guard.end():]
    if action == "restore" and new:
        return "restored", data[:start + guard.start()] + old_guard + data[start + guard.end():]
    return ("already patched" if new else "already original"), data


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_snapshot(path):
    with path.open("rb") as source:
        before = os.fstat(source.fileno())
        data = source.read()
        if fingerprint(before) != fingerprint(os.fstat(source.fileno())):
            return None, None
    return data, before


def write_atomic(path, data, original):
    mode = stat.S_IMODE(original.st_mode)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".boiler-steam-", delete=False) as out:
            name = out.name
            os.fchmod(out.fileno(), mode)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        try:
            if fingerprint(path.stat()) != fingerprint(original):
                return False
        except FileNotFoundError:
            return False
        os.replace(name, path)
        name = None
        return True
    finally:
        if name is not None:
            os.unlink(name)


def main(argv):
    if len(argv) != 1 or argv[0] not in ("apply", "check", "restore"):
        print("usage: steam-keyboard.py {apply|check|restore}", file=sys.stderr)
        return 1
    if os.geteuid() == 0:
        print("run as the Steam user's non-root UID", file=sys.stderr)
        return 1
    try:
        data, original = read_snapshot(ASSET)
        if data is None:
            print("Steam asset changed during read; retry later")
            return 2
        status, result = transform(data, argv[0])
        if status.startswith("unsupported"):
            if argv[0] == "restore" and not any(m.group("patch") for m in GUARD.finditer(data)):
                print("no owned guard to restore")
                return 0
            print(status)
            return 2
        if result != data:
            if not write_atomic(ASSET, result, original):
                print("Steam asset changed during update; retry later")
                return 2
        print(status)
        return 0
    except FileNotFoundError:
        print("Steam asset absent")
        return 0 if argv[0] == "restore" else 2
    except OSError as exc:
        print("Steam asset error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
