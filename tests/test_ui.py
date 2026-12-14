"""The UI driven by scripted keys on a fake screen; no terminal needed."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

try:
    import curses

    from pines.ui import (ESC, KEYS, MIN_TEXT, App, LineEditor, action_rows, cell_width, clip,
                          ctrl, indentation, text_width)
except ImportError:  # e.g. Windows without the windows-curses package
    raise unittest.SkipTest("curses is not available")

from pines.actions import collect_actions
from pines.mathrender import render_math
from pines.model import Status
from pines.textfile import dumps, loads

QUIT, DISCARD = ctrl("Q"), "n"  # ^Q, then "n" to the save question


class FakeScreen:
    """The part of a curses window that App uses, recording what is drawn.

    Cells behave as on a terminal: a combining mark joins the cell before it
    and a wide character takes two cells. `encoding` is the terminal's.
    """

    encoding = "utf-8"

    def __init__(self, keys, height=12, width=60, encoding=None):
        self.keys = list(keys)  # a tuple stands for keys that arrive together
        self.arrived = []  # the rest of such a tuple
        self.no_wait = False
        self.height, self.width = height, width
        if encoding:
            self.encoding = encoding
        self.frames = []  # screen text after each refresh()
        self.full_repaints = []  # one flag for each refresh
        self._clear_requested = False
        self.erase()

    def erase(self):
        self.cells = [[" "] * self.width for _ in range(self.height)]

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, attr=0):
        assert x + text_width(text) <= self.width, f"row {y} overflows: {text!r}"
        text.encode(self.encoding)  # the app must only send what the terminal can show
        for char in text:
            width = cell_width(char)
            if width == 0:  # a combining mark: part of the previous cell
                self.cells[y][max(x - 1, 0)] += char
                continue
            self.cells[y][x] = char
            if width == 2:
                self.cells[y][x + 1] = ""  # covered by the wide character
            x += width

    def move(self, y, x):
        self.caret = (y, x)

    def clearok(self, flag):
        self._clear_requested = bool(flag)

    def refresh(self):
        self.full_repaints.append(self._clear_requested)
        self._clear_requested = False
        self.frames.append(["".join(row).rstrip() for row in self.cells])

    def nodelay(self, flag):
        self.no_wait = flag

    def get_wch(self):
        if self.arrived:
            return self.arrived.pop(0)
        if self.no_wait:
            raise curses.error("no input")
        if not self.keys:
            raise AssertionError("the test ran out of keys")
        key = self.keys.pop(0)
        if callable(key):  # a terminal resize: see resize()
            key(self)
            return curses.KEY_RESIZE
        if isinstance(key, tuple):
            key, *self.arrived = key
        return key


def resize(height, width):
    """A scripted key that resizes the fake terminal."""
    def apply(screen):
        screen.height, screen.width = height, width
    return apply


def status_lines(screen):
    return [frame[-2] for frame in screen.frames]


def run(source, keys, path="unused.txt", **size):
    tree = loads(source)
    screen = FakeScreen(keys, **size)
    app = App(screen, tree, path)
    app.run()
    return app, screen


class EditingTest(unittest.TestCase):
    def test_enter_on_an_empty_outline_starts_the_first_node(self):
        app, screen = run("", ["\n", *"hello", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "hello\n")
        self.assertIn("Empty outline", screen.frames[0][0])

    def test_escape_drops_a_new_node(self):
        app, _ = run("a\n", [ctrl("O"), *"xyz", ESC, QUIT])  # nothing changed: no question
        self.assertEqual(dumps(app.tree), "a\n")
        self.assertFalse(app.dirty)

    def test_escape_on_a_new_child_leaves_the_parent_folded(self):
        app, screen = run("a\n\tb\n", [ctrl("N"), *"x", ESC, QUIT])
        self.assertEqual(screen.frames[-1][:2], ["+ a", ""])
        self.assertFalse(app.tree.root.children[0].expanded)

    def test_escape_keeps_the_old_text(self):
        app, _ = run("a\n", ["\n", *"bc", ESC, QUIT])
        self.assertEqual(dumps(app.tree), "a\n")

    def test_an_unknown_key_sequence_does_not_cancel_an_edit(self):
        alt_backspace = (ESC, "\x7f")  # Esc and DEL arrive together
        app, _ = run("", ["\n", *"abc", alt_backspace, *"d", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "abcd\n")

    def test_line_editing_keys(self):
        keys = ["\n", curses.KEY_HOME, "X", curses.KEY_END, "\x7f", curses.KEY_LEFT, curses.KEY_DC,
                ctrl("A"), curses.KEY_RIGHT, "-", "\n", QUIT, DISCARD]
        app, _ = run("abc\n", keys)
        self.assertEqual(dumps(app.tree), "X-a\n")

    def test_add_sibling_and_child(self):
        keys = [ctrl("O"), *"b", "\n", ctrl("N"), *"c", "\n", curses.KEY_IC, *"d", "\n", QUIT, DISCARD]
        app, _ = run("a\n", keys)
        self.assertEqual(dumps(app.tree), "a\nb\n\tc\n\td\n")

    def test_right_on_a_leaf_adds_a_child(self):
        app, _ = run("a\n", [curses.KEY_RIGHT, *"b", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "a\n\tb\n")

    def test_typing_a_marker_sets_the_checkbox(self):
        app, _ = run("milk\n", ["\n", ctrl("A"), *"[x] ", "\n", QUIT, DISCARD])
        node = app.tree.root.children[0]
        self.assertEqual((node.status, node.text), (Status.DONE, "milk"))

    def test_indent_and_outdent(self):
        app, _ = run("a\nb\n", [curses.KEY_DOWN, "\t", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "a\n\tb\n")
        app, screen = run("a\nb\n", [curses.KEY_DOWN, ">", "<", curses.KEY_BTAB, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "a\nb\n")
        self.assertIn("Already at the top level.", status_lines(screen)[4])

    def test_delete_asks_before_taking_children_along(self):
        app, _ = run("a\n\tb\nc\n", [curses.KEY_DC, "n", QUIT])
        self.assertEqual(dumps(app.tree), "a\n\tb\nc\n")
        app, _ = run("a\n\tb\nc\n", [curses.KEY_DC, "y", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "c\n")

    def test_delete_a_leaf_without_asking(self):
        app, _ = run("a\nb\n", [curses.KEY_DC, curses.KEY_DC, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "")
        self.assertIsNone(app.cursor)

    def test_checkbox_keys(self):
        app, _ = run("a\n", [ctrl("T"), ctrl("D"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[x] a\n")


    def test_actions_view_jumps_to_item(self):
        source = "Work\n\t[ ] high #high\n\t[ ] urgent #urgent\n"
        app, _ = run(source, [curses.KEY_F3, curses.KEY_DOWN, "\n", QUIT])
        self.assertEqual(app.cursor.text, "high #high")

    def test_actions_view_marks_done(self):
        source = "[ ] one #urgent\n[ ] two #low\n"
        app, _ = run(source, [curses.KEY_F3, " ", ESC, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[x] one #urgent\n[ ] two #low\n")

    def test_tick_without_a_checkbox_explains(self):
        app, screen = run("a\n", [ctrl("D"), QUIT])
        self.assertIn("^T adds one", status_lines(screen)[1])
        self.assertFalse(app.dirty)

    def test_keys_that_need_a_node_do_nothing_on_an_empty_outline(self):
        keys = [curses.KEY_UP, curses.KEY_DC, "\t", "<", "+", ctrl("T"), ctrl("D"), curses.KEY_RIGHT, ESC, QUIT]
        app, _ = run("", keys)
        self.assertIsNone(app.cursor)


class NavigationTest(unittest.TestCase):
    def test_folded_branch_opens_while_the_cursor_is_inside(self):
        app, screen = run("a\n\tb\nc\n", [curses.KEY_RIGHT, curses.KEY_DOWN, QUIT])
        self.assertEqual(screen.frames[0][:3], ["+ a", "* c", ""])
        self.assertEqual(screen.frames[1][:3], ["+ a", "    * b", "* c"])  # a stays folded
        self.assertEqual(screen.frames[2][:3], ["+ a", "* c", ""])

    def test_left_goes_to_the_parent_and_plus_minus_fold(self):
        app, screen = run("a\n\tb\nc\n", [curses.KEY_RIGHT, curses.KEY_LEFT, "+", "-", QUIT])
        self.assertEqual(screen.frames[2][:3], ["+ a", "* c", ""])
        self.assertEqual(screen.frames[3][:3], ["- a", "    * b", "* c"])
        self.assertEqual(screen.frames[4][:3], ["+ a", "* c", ""])
        self.assertEqual(app.cursor.text, "a")
        self.assertFalse(app.dirty)  # folding is not a change to the file

    def test_the_terminal_cursor_marks_the_selected_bullet(self):
        _, screen = run("a\n\tb\n", [curses.KEY_RIGHT, QUIT])
        self.assertEqual(screen.caret, (1, 4))

    def test_deep_rows_stay_on_a_narrow_screen(self):
        source = "".join("\t" * depth + f"level {depth}\n" for depth in range(12))
        keys = [curses.KEY_RIGHT] * 11 + ["\n", curses.KEY_END, *"!", "\n", QUIT, DISCARD]
        app, screen = run(source, keys, width=40)
        deepest = screen.frames[11]  # after the 11th Right: levels 2 to 11 on screen
        self.assertEqual(deepest[2], " " * 16 + "+ level 4")
        self.assertEqual(deepest[3:5], [" " * 20 + "+ level 5", " " * 20 + "+ level 6"])
        self.assertEqual(deepest[9], " " * 20 + "* level 11")
        self.assertEqual(screen.caret, (9, 20))
        editing = screen.frames[12]
        self.assertEqual(editing[9], " " * 20 + "* level 11")
        self.assertEqual(app.cursor.text, "level 11!")

    def test_home_end_and_paging_keep_the_cursor_on_screen(self):
        source = "".join(f"node {i}\n" for i in range(100))
        keys = [curses.KEY_END, curses.KEY_PPAGE, curses.KEY_HOME, curses.KEY_NPAGE, QUIT]
        app, screen = run(source, keys, height=12)
        end, page_up, home, page_down = screen.frames[1:5]
        self.assertEqual(end[9], "* node 99")
        self.assertIn("* node 90", page_up)
        self.assertEqual(home[0], "* node 0")
        self.assertEqual(app.cursor.text, "node 9")
        self.assertIn("* node 9", page_down)


class ScreenTest(unittest.TestCase):
    def test_rows_show_bullets_checkboxes_and_status(self):
        source = "Groceries\n\t[ ] milk\n\t[x] bread\n\nIdeas\n"
        _, screen = run(source, ["+", QUIT], width=40)
        frame = screen.frames[1]
        self.assertEqual(frame[:5], ["- Groceries", "    * [ ] milk", "    * [X] bread", "", "* Ideas"])
        self.assertEqual(frame[-2], " unused.txt")
        self.assertTrue(frame[-1].startswith("F1 help"))

    def test_the_status_line_marks_unsaved_changes(self):
        _, screen = run("a\n", [ctrl("T"), QUIT, DISCARD])
        self.assertEqual(screen.frames[1][-2], " unused.txt [+]")

    def test_long_text_is_cut_to_the_screen_width(self):
        _, screen = run("x" * 100 + "\n", [QUIT], width=30)
        self.assertEqual(screen.frames[0][0], "* " + "x" * 27 + "…")

    def test_help_lists_the_keys(self):
        _, screen = run("a\n", ["?", "q", QUIT], height=48, width=80)
        help_text = "\n".join(screen.frames[1])
        for keys, what, _ in KEYS:
            self.assertIn(what, help_text)

    def test_every_key_calls_an_existing_method(self):
        for _, _, actions in KEYS:
            for name in actions.values():
                self.assertTrue(callable(getattr(App, name, None)), name)

    def test_unknown_key_sequences_are_ignored(self):
        alt_plus = (ESC, "+")
        app, screen = run("a\n\tb\n", [alt_plus, QUIT])
        self.assertFalse(app.cursor.expanded)
        self.assertEqual(status_lines(screen)[-1], " unused.txt")  # no "Unbound key"

    def test_unbound_keys_point_to_the_help(self):
        _, screen = run("a\n", ["z", QUIT])
        self.assertIn("press F1 or ? for help", status_lines(screen)[1])


class SaveAndQuitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "notes.txt"

    def test_save_writes_the_file(self):
        app, _ = run("a\n", [ctrl("T"), ctrl("S"), QUIT], path=str(self.path))
        self.assertEqual(self.path.read_text(), "[ ] a\n")
        self.assertFalse(app.dirty)

    def test_quit_offers_to_save(self):
        run("a\n", [ctrl("T"), QUIT, "y"], path=str(self.path))
        self.assertEqual(self.path.read_text(), "[ ] a\n")

    def test_escape_at_the_question_keeps_editing(self):
        app, _ = run("a\n", [ctrl("T"), QUIT, ESC, ctrl("D"), QUIT, DISCARD], path=str(self.path))
        self.assertEqual(dumps(app.tree), "[x] a\n")
        self.assertFalse(self.path.exists())

    def test_a_failed_save_does_not_quit(self):
        missing = self.path.parent / "no such folder" / "notes.txt"
        app, _ = run("a\n", [ctrl("T"), QUIT, "y", QUIT, DISCARD], path=str(missing))
        self.assertFalse(app.running)
        self.assertTrue(app.dirty)


class MathViewTest(unittest.TestCase):
    """$...$ shows rendered; F4 switches the whole outline to LaTeX source."""

    SOURCE = "Energy $E = mc^2$\n\tDiffusion $L_n = \\sqrt{D_n\\tau_n}$\n"

    def test_math_is_rendered_in_the_outline(self):
        _, screen = run(self.SOURCE, [curses.KEY_RIGHT, QUIT], width=80)
        self.assertEqual(screen.frames[1][:2], ["+ Energy E = mc^2", "    * Diffusion L_n = √(D_(n) τ_n)"])
        self.assertIn("F4 LaTeX", screen.frames[1][-1])

    def test_f4_shows_the_latex_source_and_back(self):
        app, screen = run(self.SOURCE, [curses.KEY_F4, curses.KEY_F4, QUIT], width=80)
        raw, rendered = screen.frames[1], screen.frames[2]
        self.assertEqual(raw[0], "+ Energy $E = mc^2$")
        self.assertTrue(raw[-2].startswith(" unused.txt [LaTeX]   Showing LaTeX source"))
        self.assertIn("F4 math", raw[-1])
        self.assertEqual(rendered[0], "+ Energy E = mc^2")
        self.assertNotIn("[LaTeX]", rendered[-2])
        self.assertFalse(app.dirty)  # QUIT needed no answer: nothing to save

    def test_switching_the_view_changes_neither_tree_nor_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "physics.txt"
            path.write_text(self.SOURCE, encoding="utf-8")
            keys = [curses.KEY_F4, curses.KEY_F4, curses.KEY_F4, curses.KEY_F2, QUIT]
            app, screen = run(self.SOURCE, keys, path=str(path))
            self.assertEqual(path.read_text(encoding="utf-8"), self.SOURCE)
        self.assertEqual(dumps(app.tree), self.SOURCE)
        self.assertNotIn("[+]", screen.frames[3][-2])  # after three F4s, before the save

    def test_the_editor_shows_the_source_and_enter_renders_the_edit(self):
        keys = ["\n", curses.KEY_LEFT, *"+b^2", "\n", QUIT, DISCARD]
        app, screen = run("$a^2$\n", keys)
        self.assertEqual(screen.frames[1][0], "* $a^2$")  # the editor opens on the source
        self.assertEqual(screen.frames[6][0], "* $a^2+b^2$")
        self.assertEqual(screen.frames[7][0], "* a^2 + b^2")  # accepted: rendered, not stale
        self.assertEqual(dumps(app.tree), "$a^2+b^2$\n")

    def test_escape_keeps_the_old_source_and_rendering(self):
        app, screen = run("$x^2$\n", ["\n", *"+1", ESC, QUIT])
        self.assertEqual(screen.frames[-1][0], "* x^2")
        self.assertEqual(dumps(app.tree), "$x^2$\n")

    def test_other_rows_stay_rendered_while_editing(self):
        _, screen = run("$x^2$\n$y^2$\n", ["\n", ESC, QUIT])
        self.assertEqual(screen.frames[1][:2], ["* $x^2$", "* y^2"])

    def test_unsupported_latex_stays_as_written(self):
        _, screen = run("Costs $5 and $10; $\\binom{n}{k}$ and $x^2$\n", [QUIT], width=70)
        self.assertEqual(screen.frames[0][0], "* Costs $5 and $10; $\\binom{n}{k}$ and x^2")

    def test_resize_and_narrow_terminals_keep_rows_in_bounds(self):
        keys = [curses.KEY_RIGHT, resize(8, 24), resize(6, 9), resize(12, 60), QUIT]
        _, screen = run(self.SOURCE, keys)  # FakeScreen asserts nothing overflows a row
        self.assertEqual(screen.frames[2][1], "    * Diffusion L_n = √…")
        self.assertEqual(screen.frames[3][0], "+ Energy…")
        self.assertEqual(screen.frames[4][1], "    * Diffusion L_n = √(D_(n) τ_n)")

    def test_clipping_keeps_combining_accents_on_their_symbol(self):
        _, screen = run("$\\vec{a}\\vec{b}\\vec{c}\\vec{d}\\vec{e}$\n", [QUIT], width=6)
        self.assertEqual(screen.frames[0][0], "* a\u20d7b\u20d7c\u20d7…")
        _, screen = run("$\\hat{H}\\hat{\\psi}xy$\n", [QUIT], width=5)
        self.assertEqual(screen.frames[0][0], "* Ĥψ\u0302…")

    def test_terminals_without_unicode_show_the_source_they_cannot_draw(self):
        source = "$E = mc^2$ and $\\alpha$\n"
        _, latin1 = run(source, [QUIT], encoding="latin-1")
        self.assertEqual(latin1.frames[0][0], "* E = mc^2 and $\\alpha$")
        _, ascii_ = run(source, [QUIT], encoding="ascii")
        self.assertEqual(ascii_.frames[0][0], "* E = mc^2 and $\\alpha$")

    def test_help_lists_f4(self):
        _, screen = run("a\n", ["?", "q", QUIT], height=48, width=80)
        self.assertIn("  F4          show $math$ rendered or as LaTeX source", screen.frames[1])


class MathWithExistingKeysTest(unittest.TestCase):
    """Dates, checkboxes, saving and the action list keep working on math nodes."""

    def test_ctrl_d_in_the_editor_inserts_today_into_the_source(self):
        app, screen = run("Due $t_0$: \n", ["\n", curses.KEY_END, ctrl("D"), "\n", QUIT, DISCARD])
        today = date.today().isoformat()
        self.assertEqual(app.cursor.text, "Due $t_0$: " + today)
        self.assertEqual(screen.frames[-2][0], "* Due t_0: " + today)

    def test_ctrl_d_in_the_outline_ticks_a_math_action(self):
        app, screen = run("[ ] Solve $\\nabla^2\\phi = 0$\n", [ctrl("D"), QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "[x] Solve $\\nabla^2\\phi = 0$\n")
        self.assertEqual(screen.frames[1][0], "* [X] Solve ∇^(2)ϕ = 0")

    def test_f2_saves_the_math_source_exactly(self):
        source = "Fields\n\t$\\nabla\\times\\mathbf{E} = -\\frac{\\partial\\mathbf{B}}{\\partial t}$  \\$5\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "em.txt"
            run(source, [curses.KEY_F4, ctrl("T"), ctrl("T"), curses.KEY_F2, QUIT], path=str(path))
            self.assertEqual(path.read_text(encoding="utf-8"), source)

    def test_the_action_list_renders_math_and_keeps_its_semantics(self):
        source = ("Device\n\t[ ] Check $L_n = \\sqrt{D_n\\tau_n}$ #high\n"
                  "\t[ ] Fit $\\mu_n(T)$ #urgent\n\t[x] Done $x$ #urgent\n")
        keys = [curses.KEY_F3, curses.KEY_F4, curses.KEY_F4, curses.KEY_DOWN, "\n", QUIT]
        app, screen = run(source, keys, width=70)
        dashboard = screen.frames[1]
        self.assertEqual(dashboard[:4], ["URGENT", "  [ ] Fit μ_n(T)  < Device", "HIGH",
                                         "  [ ] Check L_n = √(D_(n) τ_n)  < Device"])
        self.assertEqual(screen.frames[2][3], "  [ ] Check $L_n = \\sqrt{D_n\\tau_n}$  < Device")
        self.assertIn("F4 math", screen.frames[2][-2])
        self.assertEqual(screen.frames[3][3], "  [ ] Check L_n = √(D_(n) τ_n)  < Device")
        self.assertEqual(app.cursor.text, "Check $L_n = \\sqrt{D_n\\tau_n}$ #high")  # Enter jumped
        self.assertTrue(app.math)
        self.assertFalse(app.dirty)

    def test_space_in_the_action_list_completes_a_math_item(self):
        source = "[ ] Derive $E_n = \\hbar\\omega(n + \\frac{1}{2})$ #high\n[ ] other #low\n"
        app, _ = run(source, [curses.KEY_F3, " ", ESC, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree),
                         "[x] Derive $E_n = \\hbar\\omega(n + \\frac{1}{2})$ #high\n[ ] other #low\n")

    def test_math_never_spans_two_nodes_in_the_action_list(self):
        tree = loads("price $x\n\ty$ more\n\t\t[ ] task $a^2$\n")
        rows = action_rows(collect_actions(tree), render_math)
        self.assertEqual(rows[1][2], "  [ ] task a²  < price $x / y$ more")


class TextMeasureTest(unittest.TestCase):
    def test_cell_width(self):
        self.assertEqual([cell_width(c) for c in "a中\u0301😀"], [1, 2, 0, 2])

    def test_clip(self):
        self.assertEqual(clip("abcdef", 6), "abcdef")
        self.assertEqual(clip("abcdef", 4), "abc…")
        self.assertEqual(clip("中中中", 5), "中中…")
        self.assertEqual(clip("中中中", 3, mark=""), "中")
        self.assertEqual(clip("abc", 0), "")

    def test_indentation_is_capped_for_deep_rows(self):
        leaf = list(loads("".join("\t" * depth + "x\n" for depth in range(30))).walk())[-1]
        self.assertEqual(leaf.depth, 29)
        self.assertEqual(indentation(leaf, 200), 116)
        self.assertEqual(indentation(leaf, 80), 80 - MIN_TEXT)
        self.assertEqual(indentation(leaf, 10), 0)


    def test_editor_ctrl_d_inserts_today(self):
        editor = LineEditor("date: ")
        editor.handle(ctrl("D"))
        self.assertEqual(editor.text, "date: " + date.today().isoformat())

    def test_editor_types_any_character_except_controls(self):
        editor = LineEditor("")
        for key in ["a", "\u00a0", "\ue0b0", "中", "\x02", "\t", "\x1f", curses.KEY_F5]:
            editor.handle(key)
        self.assertEqual(editor.text, "a\u00a0\ue0b0中")

    def test_editor_scrolls_wide_text_by_cells(self):
        self.assertEqual(LineEditor("中" * 10).view(7), ("中中中", 6))

    def test_editor_opens_a_long_line_quickly(self):
        editor = LineEditor("x" * 200_000)  # the caret starts at the end
        self.assertEqual(editor.view(50), ("x" * 49, 49))
        editor.handle(curses.KEY_HOME)
        self.assertEqual(editor.view(50), ("x" * 50, 0))

    def test_editor_scrolls_to_keep_the_caret_in_view(self):
        editor = LineEditor("0123456789abcdefghij")
        shown, column = editor.view(8)
        self.assertEqual((shown, column), ("defghij", 7))
        for _ in range(20):
            editor.handle(curses.KEY_LEFT)
        self.assertEqual(editor.view(8), ("01234567", 0))


if __name__ == "__main__":
    unittest.main()
