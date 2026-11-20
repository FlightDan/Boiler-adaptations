"""Emit the corresponding human-readable Decky source changes."""
from pathlib import Path
import difflib
import hashlib
import sys
import zipfile

archive = Path(sys.argv[1]).read_bytes()
if len(archive) != 451142 or hashlib.sha256(archive).hexdigest() != "a2a1d3032f014316d4e3f5468fa51dd34b791b8301c8dbbc906a64596e51877e":
    raise ValueError("Wrong Decky source archive")

prefix = "decky-loader-3.3.1/frontend/src/"
members = {
    "components/PluginView.tsx": [
        ("import { useDeckyState } from './DeckyState';", "import { boilerDisplayName } from '../utils/boilerDisplayName';\nimport { useDeckyState } from './DeckyState';"),
        ("<div>{name}</div>", "<div>{boilerDisplayName(name)}</div>"),
    ],
    "components/TitleView.tsx": [
        ("import { useDeckyState } from './DeckyState';", "import { boilerDisplayName } from '../utils/boilerDisplayName';\nimport { useDeckyState } from './DeckyState';"),
        ("{activePlugin.name}</div>", "{boilerDisplayName(activePlugin.name)}</div>"),
    ],
    "components/settings/pages/plugin_list/PluginListLabel.tsx": [
        ("import { FaBan, FaEyeSlash, FaLock } from 'react-icons/fa';", "import { FaBan, FaEyeSlash, FaLock } from 'react-icons/fa';\n\nimport { boilerDisplayName } from '../../../../utils/boilerDisplayName';"),
        ("        {name}", "        {boilerDisplayName(name)}"),
    ],
    "components/settings/pages/plugin_list/index.tsx": [
        ("import { getPluginDisplayName } from '../../../../utils/pluginHelpers';", "import { boilerDisplayName } from '../../../../utils/boilerDisplayName';\nimport { getPluginDisplayName } from '../../../../utils/pluginHelpers';"),
        ("t('PluginLoader.plugin_uninstall.title', { name })", "t('PluginLoader.plugin_uninstall.title', { name: boilerDisplayName(name) })"),
        ("t('PluginLoader.plugin_uninstall.desc', { name })", "t('PluginLoader.plugin_uninstall.desc', { name: boilerDisplayName(name) })"),
        ("t('PluginLoader.plugin_disable.title', { name })", "t('PluginLoader.plugin_disable.title', { name: boilerDisplayName(name) })"),
        ("t('PluginLoader.plugin_disable.desc', { name })", "t('PluginLoader.plugin_disable.desc', { name: boilerDisplayName(name) })"),
    ],
}

patch = []
with zipfile.ZipFile(Path(sys.argv[1])) as bundle:
    for name, replacements in members.items():
        before = bundle.read(prefix + name).decode("utf-8")
        after = before
        for old, new in replacements:
            if after.count(old) != 1:
                raise ValueError("Source patch input differs: " + name)
            after = after.replace(old, new)
        path = "frontend/src/" + name
        patch.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                          fromfile="a/" + path, tofile="b/" + path))
new = """export const boilerDisplayName = (name: string): string => {
  switch (name) {
    case 'OXP3 CPU': return 'Boiler CPU Control';
    case 'OXP3 Fan': return 'Boiler Fan Control';
    case 'OXP3 Battery': return 'Boiler Battery Control';
    case 'OXP3 Light': return 'Boiler Lighting Control';
    default: return name;
  }
};
"""
patch.extend(difflib.unified_diff([], new.splitlines(True), fromfile="/dev/null",
                                  tofile="b/frontend/src/utils/boilerDisplayName.ts"))
Path(sys.argv[2]).write_text("".join(patch), encoding="utf-8", newline="\n")
