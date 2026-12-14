"""Pines 0.3.2 acceptance tests: internal clipboard, timestamps, math fallback."""

import curses
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from pines.mathrender import render_math
from pines.model import Node, Status, Tree
from pines.textfile import dumps, load, save
from pines.ui import ctrl, format_timestamp
from tests.test_ui import DISCARD, QUIT, run


class ClipboardTest(unittest.TestCase):
    def test_copy_does_not_change_or_dirty_original(self):
        source = "Parent\n\t[ ] Child #high\n"
        app, screen = run(source, [ctrl("C"), QUIT])
        self.assertFalse(app.dirty)
        self.assertEqual(dumps(app.tree), source)
        self.assertEqual(app.clipboard.text, "Parent")
        self.assertEqual(app.clipboard.children[0].status, Status.TODO)

    def test_copy_paste_inserts_same_level_entire_subtree(self):
        source = "Parent\n\t[x] Done\n\t\tGrandchild $E=mc^2$\nNext\n"
        app, _ = run(source, [ctrl("C"), curses.KEY_DOWN, ctrl("V"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), source + "Parent\n\t[x] Done\n\t\tGrandchild $E=mc^2$\n")
        copied = app.tree.root.children[2]
        original = app.tree.root.children[0]
        self.assertIsNot(copied, original)
        self.assertIsNot(copied.children[0], original.children[0])
        self.assertIs(copied.children[0].parent, copied)
        self.assertIs(copied.children[0].children[0].parent, copied.children[0])
        self.assertEqual(copied.children[0].status, Status.DONE)

    def test_snapshot_is_immutable_and_repeat_pastes_are_independent(self):
        source = "Root\n\tChild\n"
        app, _ = run(source, [ctrl("C"), ctrl("V"), ctrl("V"), QUIT, DISCARD])
        first, second, third = app.tree.root.children
        self.assertEqual(dumps(app.tree), source * 3)
        first.children[0].text = "CHANGED"
        self.assertEqual(second.children[0].text, "Child")
        second.children[0].text = "OTHER"
        self.assertEqual(third.children[0].text, "Child")
        self.assertEqual(app.clipboard.children[0].text, "Child")

    def test_copy_paste_keeps_current_outline_level(self):
        source = "Parent\n\tFirst\n\tSecond\n"
        app, _ = run(source, [curses.KEY_RIGHT, ctrl("C"), curses.KEY_DOWN,
                              ctrl("V"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Parent\n\tFirst\n\tSecond\n\tFirst\n")

    def test_paste_without_copy_reports_message_and_is_not_dirty(self):
        app, screen = run("A\n", [ctrl("V"), QUIT])
        self.assertFalse(app.dirty)
        self.assertIn("Nothing to paste", screen.frames[1][-2])

    def test_copy_empty_outline_and_paste_after_deleting_everything(self):
        app, _ = run("A\n", [ctrl("C"), curses.KEY_DC, ctrl("V"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "A\n")

    def test_copy_works_with_single_letter_shortcuts(self):
        app, _ = run("A\n", ["y", "p", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "A\nA\n")

    def test_copies_whole_line_when_editing_and_pastes_at_caret(self):
        app, _ = run("Alpha\nBeta\n", ["\n", ctrl("C"), "\n", curses.KEY_DOWN,
                                         "\n", ctrl("V"), "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Alpha\nBetaAlpha\n")
        self.assertEqual(app.clipboard_text, "Alpha")

    def test_source_tex_text_pastes_not_rendered_equation(self):
        source = "Formula $N_c N_v$\nPaste here\n"
        app, _ = run(source, [ctrl("C"), curses.KEY_DOWN, "\n", ctrl("V"), "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), source.replace("Paste here", "Paste hereFormula $N_c N_v$"))

    def test_copy_line_then_paste_as_new_bullet_in_outline(self):
        app, _ = run("One\n", ["\n", ctrl("C"), "\n", ctrl("V"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "One\nOne\n")

    def test_clone_is_detached_preserves_status_expansion_and_deep_hierarchy(self):
        # Avoid Python's recursion limit and accidental copying of the parent
        # chain back to the entire original document.
        original = Node("a", Status.TODO, expanded=True)
        cursor = original
        for index in range(1100):
            cursor = cursor.append(Node(str(index), Status.DONE, expanded=index % 2 == 0))
        tree = Tree([original])
        copied = original.clone()
        self.assertIsNone(copied.parent)
        self.assertEqual(copied.status, Status.TODO)
        self.assertTrue(copied.expanded)
        count = 0
        cursor = copied
        while cursor.children:
            child = cursor.children[0]
            self.assertIs(child.parent, cursor)
            self.assertIsNot(child, next(iter(tree.walk())))
            count += 1
            cursor = child
        self.assertEqual(count, 1100)

    def test_save_reload_preserves_copied_subtrees(self):
        app, _ = run("Parent\n\t[x] Task #urgent\n", [ctrl("C"), ctrl("V"), QUIT, DISCARD])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "notes.txt"
            save(app.tree, file)
            self.assertEqual(dumps(load(file)), dumps(app.tree))


class TimestampTest(unittest.TestCase):
    def test_required_format_and_iso_week(self):
        self.assertEqual(format_timestamp(datetime(2026, 12, 3, 22, 10)),
                         "3-Dec-2026 22:10 (wk.49)")

    def test_first_week_padding_and_year_boundary(self):
        self.assertEqual(format_timestamp(datetime(2027, 1, 4, 0, 5)),
                         "4-Jan-2027 00:05 (wk.01)")
        self.assertEqual(format_timestamp(datetime(2021, 1, 1, 1, 1)),
                         "1-Jan-2021 01:01 (wk.53)")

    def test_ctrl_t_in_edit_mode_inserts_timestamp_and_keeps_source(self):
        moment = datetime(2026, 12, 3, 22, 10)
        with mock.patch("pines.ui.datetime") as mocked:
            mocked.now.return_value.astimezone.return_value = moment
            app, _ = run("Meeting\n", ["\n", ctrl("T"), "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Meeting 3-Dec-2026 22:10 (wk.49)\n")

    def test_ctrl_t_on_empty_node_inserts_exact_timestamp(self):
        moment = datetime(2026, 12, 3, 22, 10)
        with mock.patch("pines.ui.datetime") as mocked:
            mocked.now.return_value.astimezone.return_value = moment
            app, _ = run("\n", ["\n", ctrl("T"), "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "3-Dec-2026 22:10 (wk.49)\n")

    def test_ctrl_t_mid_line_inserts_spaces_without_touching_existing_text(self):
        moment = datetime(2026, 12, 3, 22, 10)
        with mock.patch("pines.ui.datetime") as mocked:
            mocked.now.return_value.astimezone.return_value = moment
            app, _ = run("ABCXYZ\n", ["\n", curses.KEY_HOME, curses.KEY_RIGHT,
                                        curses.KEY_RIGHT, curses.KEY_RIGHT, ctrl("T"),
                                        "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "ABC 3-Dec-2026 22:10 (wk.49) XYZ\n")

    def test_ctrl_t_in_outline_retains_checkbox_toggle(self):
        app, _ = run("Meeting\n", [ctrl("T"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[ ] Meeting\n")

    def test_ctrl_d_in_editing_still_inserts_iso_date(self):
        with mock.patch("pines.ui.date") as fake_date:
            fake_date.today.return_value.isoformat.return_value = "2026-12-03"
            app, _ = run("Note\n", ["\n", ctrl("D"), "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "Note2026-12-03\n")

    def test_format_timestamp_does_not_rely_on_system_locale(self):
        self.assertEqual(format_timestamp(datetime(2026, 3, 1, 9, 8)),
                         "1-Mar-2026 09:08 (wk.09)")


class CompactMathFallbackTest(unittest.TestCase):
    SOURCE = r"$n_i^2 = N_c N_v e^{-E_g/kT}$"

    def test_requested_formula_has_clear_factors_in_compact_mode(self):
        self.assertEqual(render_math(self.SOURCE, style="compact"),
                         "nᵢ² = N_c Nᵥ e^(−E_g/kT)")

    def test_readable_mode_remains_available(self):
        self.assertEqual(render_math(self.SOURCE, style="readable"),
                         "n_i^2 = N_(c) N_(v) e^(−E_(g)/kT)")

    def test_single_unsupported_scripts_fallback_to_full_height(self):
        self.assertEqual(render_math(r"$N_c+E_g+N_v$", style="compact"),
                         "N_c + E_g + Nᵥ")
        self.assertEqual(render_math(r"$x_{ij}$", style="compact"), "x_(ij)")

    def test_separates_scripted_adjacent_factors(self):
        self.assertEqual(render_math(r"$D_n\tau_n$", style="compact"), "Dₙ τₙ")
        self.assertEqual(render_math(r"$x_i y_j$", style="compact"), "xᵢ y_j")

    def test_math_source_is_unchanged_after_copy_paste_and_save(self):
        source = f"Science\n\t{self.SOURCE}\n"
        app, _ = run(source, [curses.KEY_RIGHT, ctrl("C"), ctrl("V"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), source + "\t" + self.SOURCE + "\n")


if __name__ == "__main__":
    unittest.main()
