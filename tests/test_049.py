"""Screen refresh regressions: simulate a backend with stale physical cells.

The fake backend illustrates the failure mode, not the actual Windows bug.
The real PDCurses/Windows Terminal behavior needs native testing.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pines import textfile
from pines.ui import App, ctrl
from tests.test_ui import FakeScreen, QUIT, ESC, curses, resize


class StaleScreen(FakeScreen):
    """An out-of-sync physical screen may retain a glyph the cache thinks blank."""
    def __init__(self, keys, **size):
        super().__init__(keys, **size)
        self.physical = []
        self.ghost = False

    def refresh(self):
        forced = self._clear_requested
        super().refresh()
        if forced:
            self.ghost = False
        frame = list(self.frames[-1])
        if self.ghost:
            frame[6] = frame[6].ljust(31) + ')'
        self.physical.append(frame)


def corrupt(screen):
    screen.ghost = True


class RepaintTest(unittest.TestCase):
    SOURCE = 'Quantum mechanics\n\t' + r'$\hat{H}\psi=E\psi$' + '\nOptics\n'

    def launch(self, platform, keys, screen_type=FakeScreen, source=None, width=80):
        if source is None:
            source = self.SOURCE
        tree = textfile.loads(source)
        screen = screen_type(keys, height=16, width=width)
        with tempfile.TemporaryDirectory() as directory:
            with patch('pines.ui.sys.platform', platform):
                app = App(screen, tree, str(Path(directory) / 'notes.txt'))
                app.run()
        return app, screen

    def test_windows_repaints_after_math_toggle_and_fold(self):
        app, screen = self.launch('win32', ['+', curses.KEY_F5, '-', curses.KEY_F4, curses.KEY_F4, QUIT])
        self.assertTrue(all(screen.full_repaints))
        self.assertEqual(screen.frames[2][1], '    * Ĥψ = Eψ')
        self.assertEqual(screen.frames[3][2], '')
        self.assertEqual(textfile.dumps(app.tree), self.SOURCE)
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_windows_repaints_modal_views_and_editing(self):
        source = '[ ] task @research\nPhysics\n\tTopic\n'
        keys = [curses.KEY_F3, ESC, '/', ESC, 't', ESC, curses.KEY_F6, ESC,
                curses.KEY_F7, ESC, curses.KEY_F1, 'q', '\n', ESC, ESC, QUIT]
        app, screen = self.launch('win32', keys, source=source)
        self.assertTrue(all(screen.full_repaints))
        self.assertEqual(textfile.dumps(app.tree), source)

    def test_posix_stays_incremental_on_normal_keys(self):
        for platform in ('linux', 'darwin'):
            with self.subTest(platform=platform):
                _, screen = self.launch(platform, ['+', '-', curses.KEY_DOWN, QUIT])
                self.assertFalse(any(screen.full_repaints))

    def test_manual_redraw_is_one_shot(self):
        app, screen = self.launch('linux', [ctrl('R'), curses.KEY_DOWN, QUIT])
        self.assertEqual(screen.full_repaints, [False, True, False])
        self.assertEqual(screen.frames[0], screen.frames[1])
        self.assertEqual(app.cursor.text, 'Optics')
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_resize_forces_repaint(self):
        _, screen = self.launch('linux', [resize(9, 40), QUIT])
        self.assertEqual(screen.full_repaints, [False, True])
        self.assertEqual(len(screen.frames[-1]), 9)

    def test_redraw_during_edit_keeps_text_and_caret(self):
        app, screen = self.launch('linux', ['\n', 'x', curses.KEY_LEFT, ctrl('R'), 'y', '\n', QUIT, 'n'], source='abc\n')
        self.assertEqual(textfile.dumps(app.tree), 'abcyx\n')
        self.assertEqual(sum(screen.full_repaints), 1)
        i = screen.full_repaints.index(True)
        self.assertEqual(screen.frames[i], screen.frames[i - 1])
        self.assertEqual(len(app.history.undo_stack), 1)

    def test_redraw_inside_search_preserves_query(self):
        app, screen = self.launch('linux', ['/', *'Optics', ctrl('R'), '\n', QUIT])
        self.assertEqual(sum(screen.full_repaints), 1)
        i = screen.full_repaints.index(True)
        self.assertEqual(screen.frames[i], screen.frames[i - 1])
        self.assertEqual(app.cursor.text, 'Optics')
        self.assertFalse(app.dirty)

    def test_simulated_stale_physical_cell_clears_on_manual_request(self):
        # Simulate screen corruption while reading a key (return KEY_RESIZE
        # would itself force refresh, so inject it immediately before a key).
        screen = StaleScreen([QUIT])
        tree = textfile.loads(self.SOURCE)
        with patch('pines.ui.sys.platform', 'linux'):
            app = App(screen, tree, 'unused.txt')
            app.draw()
            corrupt(screen)
            app.draw()
            self.assertEqual(screen.physical[-1][6][-1], ')')
            app.request_redraw()
            app.draw()
            self.assertEqual(screen.physical[-1], screen.frames[-1])
        self.assertFalse(app.dirty)

    def test_simulated_stale_physical_cell_clears_on_windows(self):
        screen = StaleScreen([QUIT])
        with patch('pines.ui.sys.platform', 'win32'):
            app = App(screen, textfile.loads(self.SOURCE), 'unused.txt')
            app.draw()
            corrupt(screen)
            app.draw()
            self.assertEqual(screen.physical[-1], screen.frames[-1])
        self.assertTrue(all(screen.full_repaints))


if __name__ == '__main__':
    unittest.main()
