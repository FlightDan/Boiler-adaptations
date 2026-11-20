# Decky control labels

This presentation derivative targets Decky Loader 3.3.1. It changes only display text in the quick-access list, plugin settings, and uninstall and disable prompts. RPC names, plugin folders, sorting, hidden state, disabled state, freeze state, and plugin actions keep their upstream identities. Unrecognized plugin names are displayed as supplied.

The binary input and corresponding GPL-2.0 source archive are the exact upstream files listed in `source-lock.json`. The supplied `decky-3.3.1-source.patch` is the equivalent human-readable change against that archive. `build.py` transforms only the two corresponding compiled frontend chunks and removes their stale source-map references. It checks that every other member in the packaged archive is byte-identical. The original source archive and its GPL-2.0 license accompany redistribution.

Build on Linux with Python 3 and GNU objcopy, using a fresh output path.

```sh
python3 build.py --input /path/to/locked/PluginLoader --output /path/to/fresh/PluginLoader
python3 test_build.py
```

The build uses zlib for the two transformed entries. `source-lock.json` records the reviewed output of the specified local toolchain. A result whose bytes differ requires review and a new lock.
