"""Regress OP3 mouse pass-through against both supported input profiles."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('pointer_passthrough', HERE / 'pointer-passthrough.py')
pointer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pointer)


class PointerProfileTests(unittest.TestCase):
    def test_pointer_is_released_while_other_sources_remain(self):
        profile = (b'source_devices:\n' + pointer.KEYBOARD +
                   b'  - group: gamepad\n    hidraw:\n      interface_num: 2\n'
                   b'  - group: keyboard\n    evdev:\n      name: HID 1a86:fe02\n'
                   b'  - group: imu\n    iio:\n      name: bmi260\n')
        expected = profile.replace(pointer.KEYBOARD, pointer.SCOPED)
        self.assertEqual(pointer.scope(profile), expected)
        self.assertEqual(pointer.scope(expected), expected)

    def test_modified_or_ambiguous_keyboard_is_left_unchanged(self):
        custom = pointer.KEYBOARD + b'      phys_path: custom\n  - group: gamepad\n'
        with self.assertRaises(ValueError):
            pointer.scope(custom)
        with self.assertRaises(ValueError):
            pointer.scope(pointer.KEYBOARD + pointer.KEYBOARD + b'  - group: gamepad\n')


    @unittest.skipUnless(hasattr(os, 'mkfifo') and hasattr(os, 'geteuid'), 'Requires Unix FIFO support')
    def test_non_regular_generated_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / pointer.NAMES[0]
            os.mkfifo(profile)
            with patch.object(pointer, 'RUNTIME', Path(directory)):
                with self.assertRaisesRegex(ValueError, 'ownership or size'):
                    pointer.main()


if __name__ == '__main__':
    unittest.main()
