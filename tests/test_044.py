"""Pines 0.4.4 regression tests for undo/redo and empty-child Left."""

import curses
import tempfile
import unittest
from pathlib import Path

from pines.history import History, capture, difference
from pines.model import Node, Tree, Status
from pines.textfile import dumps, loads
from pines.ui import App, LineEditor
from tests.test_ui import FakeScreen, QUIT, DISCARD, ESC, ctrl, run

Z, Y = ctrl("Z"), ctrl("Y")


class EmptyChildLeftTest(unittest.TestCase):
    def test_right_left_on_leaf_cancels_child_and_restores_fold(self):
        app, _ = run("Parent\n", [curses.KEY_RIGHT, curses.KEY_LEFT, QUIT])
        self.assertEqual(dumps(app.tree), "Parent\n")
        self.assertEqual(app.cursor.text, "Parent")
        self.assertFalse(app.cursor.expanded)
        self.assertFalse(app.dirty)
        self.assertFalse(app.history.undo_stack)

    def test_right_left_does_not_remove_existing_child(self):
        app, _ = run("Parent\n\tOld child\n", [curses.KEY_RIGHT,
                       curses.KEY_LEFT, QUIT])
        self.assertEqual(dumps(app.tree), "Parent\n\tOld child\n")
        self.assertEqual(app.cursor.text, "Parent")

    def test_ctrl_n_left_cancels_todo_child_without_dirty_flag(self):
        app, _ = run("[ ] Task\n", [ctrl("N"), curses.KEY_LEFT, QUIT])
        self.assertEqual(dumps(app.tree), "[ ] Task\n")
        self.assertFalse(app.dirty)

    def test_typed_child_left_moves_caret_instead_of_cancelling(self):
        app, _ = run("Parent\n", [curses.KEY_RIGHT, *"abc", curses.KEY_LEFT,
                        "x", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Parent\n\tabxc\n")
        self.assertTrue(app.history.undo_stack)

    def test_child_cleared_again_before_left_can_cancel(self):
        app, _ = run("Parent\n", [curses.KEY_RIGHT, "a", "\x7f",
                       curses.KEY_LEFT, QUIT])
        self.assertEqual(dumps(app.tree), "Parent\n")
        self.assertFalse(app.history.undo_stack)

    def test_left_on_existing_empty_bullet_stays_in_editor(self):
        app, _ = run("\n", ["\n", curses.KEY_LEFT, "x", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "x\n")


class UndoRedoTest(unittest.TestCase):
    def test_edit_line_undo_redo_and_saved_flag(self):
        app, _ = run("Original\n", ["\n", *" new", "\n", Z, Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Original new\n")
        self.assertEqual(len(app.history.undo_stack), 1)
        self.assertEqual(len(app.history.redo_stack), 0)
        self.assertTrue(app.dirty)

    def test_grouped_edit_commits_as_one_undo(self):
        app, _ = run("A\n", ["\n", *"BCD", "\n", Z, QUIT])
        self.assertEqual(dumps(app.tree), "A\n")
        self.assertFalse(app.dirty)
        self.assertEqual(len(app.history.redo_stack), 1)

    def test_undo_new_sibling_and_redo_preserves_same_object(self):
        app, _ = run("A\n", ["o", *"B", "\n", Z, Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "A\nB\n")
        self.assertEqual(len(app.history.undo_stack), 1)
        self.assertEqual(app.cursor.text, "B")
        self.assertIs(app.cursor.parent, app.tree.root)

    def test_undo_new_empty_child_and_redo(self):
        app, _ = run("A\n", [curses.KEY_RIGHT, "\n", Z, Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "A\n\t\n")
        self.assertEqual(app.cursor.depth, 1)

    def test_undo_and_redo_deleted_subtree_restore_identity(self):
        tree = loads("A\n\tB ^b\n\t\tC\nD\n")
        a, b = tree.root.children[0], tree.root.children[0].children[0]
        app = App(FakeScreen(["y"]), tree, "unused.txt")
        app.delete()  # confirmation for the two descendants
        self.assertEqual(dumps(tree), "D\n")
        app.undo()
        self.assertEqual(dumps(tree), "A\n\tB ^b\n\t\tC\nD\n")
        self.assertIs(tree.root.children[0], a)
        self.assertIs(tree.root.children[0].children[0], b)
        self.assertIs(b.parent, a)
        app.redo()
        self.assertEqual(dumps(tree), "D\n")

    def test_undo_indent_and_outdent(self):
        app, _ = run("A\nB\n", [curses.KEY_DOWN, ">", Z, Y, Z, QUIT])
        self.assertEqual(dumps(app.tree), "A\nB\n")
        self.assertFalse(app.dirty)

    def test_todo_actions_and_paste_are_undoable(self):
        app, _ = run("A\n", [ctrl("T"), ctrl("D"), "y", "p",
                       Z, Z, Z, Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[ ] A\n")
        self.assertEqual(len(app.history.undo_stack), 1)
        self.assertEqual(len(app.history.redo_stack), 2)

    def test_new_action_invalidates_redo(self):
        app, _ = run("A\n", [ctrl("T"), Z, "o", "B", "\n", Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "A\nB\n")
        self.assertEqual(len(app.history.redo_stack), 0)

    def test_undo_after_save_marks_page_dirty_then_save_persists(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.txt"
            path.write_text("A\n", encoding="utf-8")
            app, _ = run("A\n", [ctrl("T"), ctrl("S"), Z, ctrl("S"), QUIT], path=str(path))
            self.assertEqual(path.read_text(encoding="utf-8"), "A\n")
            self.assertFalse(app.dirty)
            self.assertEqual(len(app.history.redo_stack), 1)

    def test_noop_does_not_consume_history_or_clear_redo(self):
        app, _ = run("A\n", [ctrl("T"), Z, "<", Y, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[ ] A\n")
        self.assertEqual(len(app.history.undo_stack), 1)

    def test_two_pages_share_one_chronological_undo_history(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("[[b.txt]]\n", encoding="utf-8")
            b.write_text("B\n", encoding="utf-8")
            app, _ = run(a.read_text(), [ctrl("T"), ctrl("L"), ctrl("T"), Z, Z,
                      QUIT, DISCARD], path=str(a))
            self.assertEqual(app.document_key, str(a.resolve()))
            self.assertEqual(dumps(app.tree), "[[b.txt]]\n")
            self.assertEqual(a.read_text(), "[ ] [[b.txt]]\n")
            self.assertTrue(app.dirty)  # undo does not overwrite previously saved a.txt

    def test_anchor_assignment_undo_and_redo(self):
        app, _ = run("Hamiltonian\n", [curses.KEY_F9, Z, Y, QUIT, DISCARD])
        self.assertIn("^hamiltonian", dumps(app.tree))
        self.assertEqual(len(app.history.undo_stack), 1)

    def test_create_missing_bullet_can_be_undone(self):
        app, _ = run("Related [[New idea]]\n", [ctrl("L"), "b", Z, QUIT])
        self.assertEqual(dumps(app.tree), "Related [[New idea]]\n")
        self.assertFalse(app.dirty)

    def test_create_linked_page_undoes_source_rewrite_not_created_file(self):
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / "index.txt"
            index.write_text("See [[New idea]]\n", encoding="utf-8")
            app, _ = run(index.read_text(), [ctrl("L"), "p", Z, ctrl("S"), QUIT],
                         path=str(index))
            self.assertEqual(index.read_text(), "See [[New idea]]\n")
            self.assertTrue((Path(folder) / "new-idea.txt").exists())

    def test_undo_inside_action_dashboard_returns_to_source(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Home\n", encoding="utf-8")
            b.write_text("[ ] Task #urgent\n", encoding="utf-8")
            app, _ = run(a.read_text(), [curses.KEY_F3, " ", Z, QUIT, DISCARD],
                         path=str(a))
            self.assertEqual(app.document_key, str(b.resolve()))
            self.assertEqual(dumps(app.tree), "[ ] Task #urgent\n")

    def test_undo_across_f3_foreign_task_jumps_to_origin(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Home\n", encoding="utf-8")
            b.write_text("[ ] Task #urgent\n", encoding="utf-8")
            app, _ = run(a.read_text(), [curses.KEY_F3, " ", Z, QUIT, DISCARD],
                         path=str(a))
            self.assertEqual(app.document_key, str(b.resolve()))
            self.assertEqual(dumps(app.tree), "[ ] Task #urgent\n")
            self.assertTrue(app.dirty)
            self.assertEqual(b.read_text(), "[x] Task #urgent\n")

    def test_undo_foreign_task_then_save_reverts_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Home\n", encoding="utf-8")
            b.write_text("[ ] Task #urgent\n", encoding="utf-8")
            app, _ = run(a.read_text(), [curses.KEY_F3, " ", Z, ctrl("S"), QUIT],
                         path=str(a))
            self.assertEqual(b.read_text(), "[ ] Task #urgent\n")
            self.assertFalse(app.dirty)

    def test_undo_foreign_task_refuses_switch_if_external_file_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Home\n", encoding="utf-8")
            b.write_text("[ ] Task #urgent\n", encoding="utf-8")
            app = App(FakeScreen([" "]), loads(a.read_text()), str(a))
            app.actions_view()
            self.assertEqual(len(app.history.undo_stack), 1)
            b.write_text("Externally revised\n", encoding="utf-8")
            app.undo()
            self.assertIn("changed on disk", app.message)
            self.assertEqual(len(app.history.undo_stack), 1)
            self.assertEqual(b.read_text(), "Externally revised\n")


class LineEditHistoryTest(unittest.TestCase):
    def test_group_typed_characters_as_single_step(self):
        editor = LineEditor("A")
        for char in "BCDE":
            editor.handle(char)
        editor.handle(Z)
        self.assertEqual(editor.text, "A")
        editor.handle(Y)
        self.assertEqual(editor.text, "ABCDE")

    def test_moving_caret_starts_new_typing_group(self):
        editor = LineEditor("")
        for char in "abc":
            editor.handle(char)
        editor.handle(curses.KEY_LEFT)
        editor.handle("X")
        editor.handle(Z)
        self.assertEqual(editor.text, "abc")
        editor.handle(Z)
        self.assertEqual(editor.text, "")

    def test_paste_is_one_undo_step(self):
        editor = LineEditor("A")
        editor.insert(" pasted text")
        editor.handle(Z)
        self.assertEqual(editor.text, "A")
        editor.handle(Y)
        self.assertEqual(editor.text, "A pasted text")

    def test_backspace_then_undo(self):
        editor = LineEditor("abcd")
        editor.handle("\x7f")
        editor.handle("\x7f")
        editor.handle(Z)
        self.assertEqual(editor.text, "abcd")


class HistoryStorageTest(unittest.TestCase):
    def test_history_is_bounded_and_restores_tree_links(self):
        history = History(limit=2)
        tree = Tree([Node("old")])
        before = capture(tree)
        tree.root.children[0].text = "one"
        history.record(difference("a", before, capture(tree), None, None, "edit"))
        before = capture(tree)
        tree.root.children[0].text = "two"
        history.record(difference("a", before, capture(tree), None, None, "edit"))
        before = capture(tree)
        tree.root.children[0].text = "three"
        history.record(difference("a", before, capture(tree), None, None, "edit"))
        self.assertEqual(len(history.undo_stack), 2)


if __name__ == "__main__":
    unittest.main()
