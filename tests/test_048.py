"""Regression tests for the Windows terminal encoding selection."""

import unittest
from unittest.mock import patch

from pines import textfile
from pines.ui import _start
from tests.test_ui import FakeScreen, QUIT, curses


FORMULA = r'$E=mc^2 \times \pi$'


class WindowsEncodingTest(unittest.TestCase):
    def start(self, platform, source, keys=None, encoding='cp1252'):
        screen = FakeScreen(keys or [QUIT], width=80, encoding=encoding)
        tree = textfile.loads(source)
        with patch('pines.ui.sys.platform', platform), \
             patch('pines.ui.curses.raw'), \
             patch('pines.ui.curses.use_default_colors'), \
             patch('pines.ui.settings_path', return_value=None):
            _start(screen, tree, 'unused.txt')
        self.assertEqual(textfile.dumps(tree), source)
        return screen

    def test_windows_legacy_codepage_renders_math(self):
        screen = self.start('win32', FORMULA + '\n')
        self.assertEqual(screen.encoding, 'utf-8')
        self.assertEqual(screen.frames[0][0], '* E = mc^2 × π')

    def test_windows_compact_and_raw_toggle(self):
        screen = self.start('win32', FORMULA + '\n',
                            [curses.KEY_F5, curses.KEY_F4, curses.KEY_F4, QUIT])
        self.assertEqual(screen.frames[1][0], '* E = mc² × π')
        self.assertEqual(screen.frames[2][0], '* ' + FORMULA)
        self.assertEqual(screen.frames[3][0], '* E = mc² × π')

    def test_windows_other_unicode_survives(self):
        source = 'Quantum ψ → energy\n'
        screen = self.start('win32', source, encoding='cp850')
        self.assertEqual(screen.frames[0][0], '* Quantum ψ → energy')

    def test_windows_utf8_already_enabled(self):
        screen = self.start('win32', FORMULA + '\n', encoding='utf-8')
        self.assertEqual(screen.frames[0][0], '* E = mc^2 × π')

    def test_posix_legacy_fallback_preserved(self):
        for platform in ('linux', 'darwin'):
            with self.subTest(platform=platform):
                screen = self.start(platform, FORMULA + '\n')
                self.assertEqual(screen.encoding, 'cp1252')
                self.assertEqual(screen.frames[0][0], '* ' + FORMULA)

    def test_posix_utf8_preserved(self):
        screen = self.start('linux', FORMULA + '\n', encoding='utf-8')
        self.assertEqual(screen.encoding, 'utf-8')
        self.assertEqual(screen.frames[0][0], '* E = mc^2 × π')


if __name__ == '__main__':
    unittest.main()
