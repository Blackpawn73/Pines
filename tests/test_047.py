"""Sibling reordering, terminal input compatibility and undo/redo."""

import curses
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pines.model import Node, Status
from pines.textfile import dumps, loads
from pines.ui import App, CTRL_UP, CTRL_DOWN, ctrl
from tests.test_ui import FakeScreen, QUIT, DISCARD, ESC, run

UP, DOWN, RIGHT = curses.KEY_UP, curses.KEY_DOWN, curses.KEY_RIGHT
CTRL_UP_SEQ = (ESC, *"[1;5A")
CTRL_DOWN_SEQ = (ESC, *"[1;5B")
SOURCE = "[ ] A ^anchor-a\n\tA child\n\t\tGrandchild\n[x] B\nC\n"
SWAPPED = "[x] B\n[ ] A ^anchor-a\n\tA child\n\t\tGrandchild\nC\n"


class MoveSiblingModelTests(unittest.TestCase):
    def test_move_branch_preserves_identity_and_metadata(self):
        tree = loads(SOURCE)
        a, b, c = tree.root.children
        child = a.children[0]
        grandchild = child.children[0]
        a.expanded = False
        self.assertTrue(tree.move_sibling(a, 1))
        self.assertEqual(tree.root.children, [b, a, c])
        self.assertEqual(a.children, [child])
        self.assertIs(child.parent, a)
        self.assertIs(grandchild.parent, child)
        self.assertIs(a.parent, tree.root)
        self.assertFalse(a.expanded)
        self.assertIs(a.status, Status.TODO)
        self.assertEqual(a.text, 'A ^anchor-a')
        self.assertEqual(dumps(tree), SWAPPED)
        self.assertTrue(tree.move_sibling(a, -1))
        self.assertEqual(dumps(tree), SOURCE)

    def test_nested_move_never_crosses_parent_boundary(self):
        tree = loads('A\n\tOne\n\tTwo\n\t\tThree\nB\n\tFour\n')
        a, b = tree.root.children
        one, two = a.children
        four = b.children[0]
        self.assertTrue(tree.move_sibling(two, -1))
        self.assertEqual(a.children, [two, one])
        self.assertFalse(tree.move_sibling(two, -1))
        self.assertFalse(tree.move_sibling(one, 1))
        self.assertFalse(tree.move_sibling(four, -1))
        self.assertFalse(tree.move_sibling(four, 1))
        self.assertEqual(dumps(tree), 'A\n\tTwo\n\t\tThree\n\tOne\nB\n\tFour\n')

    def test_root_detached_and_bounds(self):
        tree = loads('A\nB\n')
        self.assertFalse(tree.move_sibling(tree.root, 1))
        self.assertFalse(tree.move_sibling(Node(), -1))
        self.assertFalse(tree.move_sibling(tree.root.children[0], -1))
        self.assertFalse(tree.move_sibling(tree.root.children[-1], 1))
        self.assertEqual(dumps(tree), 'A\nB\n')

    def test_invalid_direction(self):
        tree = loads('A\nB\n')
        for direction in (0, -2, 2):
            with self.assertRaises(ValueError):
                tree.move_sibling(tree.root.children[0], direction)


class MoveSiblingUITests(unittest.TestCase):
    def test_single_key_move_selection_follows_branch(self):
        app, _ = run(SOURCE, ['j', QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), SWAPPED)
        self.assertIs(app.cursor, app.tree.root.children[1])
        self.assertTrue(app.dirty)
        self.assertEqual(len(app.history.undo_stack), 1)

    def test_raw_ctrl_arrows(self):
        app, _ = run(SOURCE, [CTRL_DOWN_SEQ, CTRL_UP_SEQ, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), SOURCE)
        self.assertEqual(len(app.history.undo_stack), 2)
        self.assertIs(app.cursor, app.tree.root.children[0])

    def test_known_escape_does_not_consume_following_key(self):
        # Both modifier sequences arrive in one input batch.
        sequence = CTRL_DOWN_SEQ + CTRL_DOWN_SEQ
        app, _ = run('A\nB\nC\n', [sequence, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'B\nC\nA\n')
        self.assertEqual(len(app.history.undo_stack), 2)

    def test_decoded_extended_ctrl_arrows(self):
        app = App(FakeScreen([600, 601]), loads('A\nB\n'), 'unused.txt')
        with patch('pines.ui.curses.keyname', side_effect=[b'kUP5', b'kDN5']):
            self.assertEqual(app.read_key(), CTRL_UP)
            self.assertEqual(app.read_key(), CTRL_DOWN)

    def test_decoded_pdcurses_constants(self):
        app = App(FakeScreen([600, 601]), loads('A\nB\n'), 'unused.txt')
        with patch('pines.ui.curses.CTL_UP', 600, create=True), patch('pines.ui.curses.CTL_DOWN', 601, create=True):
            self.assertEqual(app.read_key(), CTRL_UP)
            self.assertEqual(app.read_key(), CTRL_DOWN)

    @unittest.skipUnless(hasattr(curses, "KEY_SUSPEND") and hasattr(curses, "tigetstr"),
                         "terminfo suspend key unavailable")
    def test_linux_console_suspend_code_preserves_undo(self):
        app = App(FakeScreen([curses.KEY_SUSPEND, curses.KEY_SUSPEND]),
                  loads(SOURCE), 'unused.txt')
        with patch('pines.ui.curses.tigetstr', side_effect=[b'\x1a', b'other']):
            self.assertEqual(app.read_key(), ctrl('Z'))
            self.assertEqual(app.read_key(), curses.KEY_SUSPEND)

    def test_unknown_extended_key_not_reorder(self):
        app = App(FakeScreen([600]), loads('A\nB\n'), 'unused.txt')
        with patch('pines.ui.curses.keyname', return_value=b'kUP6'):
            self.assertEqual(app.read_key(), 600)

    def test_ordinary_arrows_only_navigate(self):
        app, _ = run(SOURCE, [DOWN, UP, QUIT])
        self.assertEqual(dumps(app.tree), SOURCE)
        self.assertIs(app.cursor, app.tree.root.children[0])
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_move_boundary_no_dirty_no_history(self):
        app, _ = run('A\nB\n', ['k', DOWN, 'j', QUIT])
        self.assertEqual(dumps(app.tree), 'A\nB\n')
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_empty_outline_noop(self):
        app, _ = run('', ['k', 'j', CTRL_DOWN_SEQ, QUIT])
        self.assertIsNone(app.cursor)
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_nested_ui_move(self):
        app, _ = run('Parent\n\tA\n\tB\nOther\n', [RIGHT, 'j', QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'Parent\n\tB\n\tA\nOther\n')
        self.assertEqual(app.cursor.text, 'A')
        self.assertEqual(app.cursor.depth, 1)

    def test_undo_redo_preserves_node_identity(self):
        tree = loads(SOURCE)
        a = tree.root.children[0]
        app = App(FakeScreen([]), tree, 'unused.txt')
        app.move_down()
        self.assertEqual(dumps(tree), SWAPPED)
        app.undo()
        self.assertEqual(dumps(tree), SOURCE)
        self.assertFalse(app.dirty)
        self.assertIs(app.cursor, a)
        app.move_up()  # no-op must not invalidate redo
        self.assertEqual(len(app.history.redo_stack), 1)
        app.redo()
        self.assertEqual(dumps(tree), SWAPPED)
        self.assertTrue(app.dirty)
        self.assertIs(app.cursor, a)

    def test_editing_letters_and_ctrl_arrows_do_not_move_or_insert_codes(self):
        app, _ = run('A\nB\n', ['\n', 'j', 'k', CTRL_UP_SEQ, CTRL_DOWN_SEQ,
                                  '\n', QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'Ajk\nB\n')
        self.assertEqual(len(app.history.undo_stack), 1)

    def test_mindmap_uses_same_model_and_history(self):
        app, _ = run('A\nB\n', [curses.KEY_F7, 'j', ESC, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'B\nA\n')
        self.assertEqual(len(app.history.undo_stack), 1)
        self.assertIs(app.cursor, app.tree.root.children[1])

    def test_move_save_undo_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / 'note.txt'
            note.write_text(SOURCE, encoding='utf-8')
            app = App(FakeScreen([]), loads(SOURCE), str(note))
            app.move_down()
            self.assertTrue(app.save())
            self.assertEqual(note.read_text(encoding='utf-8'), SWAPPED)
            app.undo()
            self.assertTrue(app.save())
            self.assertEqual(note.read_text(encoding='utf-8'), SOURCE)
            app.redo()
            self.assertTrue(app.save())
            self.assertEqual(note.read_text(encoding='utf-8'), SWAPPED)
