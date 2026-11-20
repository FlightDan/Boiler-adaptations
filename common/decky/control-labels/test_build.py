import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("boiler_decky_labels", Path(__file__).with_name("build.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PresentationTests(unittest.TestCase):
    def test_main_list_keeps_original_click_identity(self):
        original = ('const TitleView = () => {\n'
                    'children: activePlugin.name })\n'
                    'onClick: () => setActivePlugin(name), children: [icon, SP_JSX.jsx("div", { children: name }),\n'
                    '//# sourceMappingURL=main.js.map\n')
        changed = module.transform(module.MAIN, original.encode()).decode()
        self.assertIn('onClick: () => setActivePlugin(name)', changed)
        self.assertIn('boilerDisplayName(activePlugin.name)', changed)
        self.assertIn('boilerDisplayName(name)', changed)
        self.assertNotIn('sourceMappingURL', changed)

    def test_settings_actions_keep_original_identity(self):
        original = ('const PluginListLabel = ({\nchildren: [name, version &&\n'
                    "uninstallPlugin(name, t('PluginLoader.plugin_uninstall.title', { name }), "
                    "t('PluginLoader.plugin_uninstall.desc', { name }))\n"
                    "disablePlugin(name, t('PluginLoader.plugin_disable.title', { name }), "
                    "t('PluginLoader.plugin_disable.desc', { name }))\n"
                    '//# sourceMappingURL=settings.js.map\n')
        changed = module.transform(module.SETTINGS, original.encode()).decode()
        self.assertIn('uninstallPlugin(name,', changed)
        self.assertIn('disablePlugin(name,', changed)
        self.assertEqual(changed.count('name: boilerDisplayName(name)'), 4)

    def test_unexpected_upstream_code_fails_closed(self):
        with self.assertRaises(ValueError):
            module.transform(module.MAIN, b'const TitleView = () => {}')

    def test_archive_roundtrip_and_invalid_entry(self):
        rows = {
            "one": {"plain": b"plugin", "payload": b"plugin", "compressed": 0, "kind": b"x"},
            "two": {"plain": b"settings", "payload": module.zlib.compress(b"settings"), "compressed": 1, "kind": b"x"},
        }
        cookie = (314, b"libpython3.14.so.1.0".ljust(64, b"\0"))
        archive = module.assemble(rows, cookie)
        self.assertEqual(module.read_archive(archive), (rows, cookie))
        with self.assertRaises(ValueError):
            module.read_archive(b"not an archive")


if __name__ == "__main__":
    unittest.main()
