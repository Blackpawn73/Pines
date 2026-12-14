"""Pines v0.3.1 acceptance tests: legible math, insertion and themes."""

import curses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pines.mathrender import latex_to_unicode, render_math
from pines.textfile import dumps, loads
from pines.themes import (DEFAULT_THEME, MATH_STYLES, THEMES, ThemeEngine,
                          closest_index, load_settings, save_settings)
from pines.ui import CTRL_ENTER, ESC, App
from tests.test_ui import DISCARD, QUIT, FakeScreen, run

# ESC-prefixed Ctrl+Enter sequences recognized when delivered separately.
CSI_U = (ESC, *"[13;5u")
MODIFY_OTHER_KEYS = (ESC, *"[27;5;13~")


class ReadableMathTest(unittest.TestCase):
    def test_compact_api_remains_backward_compatible(self):
        self.assertEqual(render_math(r"$E=mc^2+L_n$"), "E = mc² + Lₙ")

    def test_readable_uses_full_size_scripts(self):
        self.assertEqual(render_math(r"$E=mc^2+L_n$", style="readable"),
                         "E = mc^2 + L_n")
        self.assertEqual(render_math(r"$x_{ij}+y^{n+1}$", style="readable"),
                         "x_(ij) + y^(n+1)")

    def test_readable_keeps_operator_and_greek_symbols(self):
        eq = r"$\hat{H}\psi = \hbar\omega_{n+1}$"
        self.assertEqual(render_math(eq, style="readable"), "Ĥψ = ℏω_(n+1)")

    def test_both_styles_disambiguate_adjacent_roots(self):
        for style in MATH_STYLES:
            with self.subTest(style=style):
                self.assertEqual(render_math(r"$\sqrt{x}y$", style=style), "√(x)y")
                self.assertEqual(render_math(r"$\sqrt{2}3$", style=style), "√(2)3")
                self.assertEqual(render_math(r"$\frac{1}{\sqrt{x}y}$", style=style),
                                 "1/(√(x)y)")
                self.assertEqual(render_math(r"$\sqrt{x}+y$", style=style), "√x + y")

    def test_readable_scripts_are_not_ambiguous_next_to_factors(self):
        self.assertEqual(render_math(r"$e^xy$", style="readable"), "e^(x)y")
        self.assertEqual(render_math(r"$D_n\tau_n$", style="readable"), "D_(n) τ_n")
        self.assertEqual(render_math(r"$\mu_n(T)$", style="readable"), "μ_n(T)")
        self.assertEqual(render_math(r"$mc^2$", style="readable"), "mc^2")

    def test_math_style_and_theme_list_on_tiny_terminal(self):
        app, screen = run("Math $E=mc^2$\n", [curses.KEY_F6, *([curses.KEY_DOWN] * 7),
                                                     "\n", QUIT], height=8, width=35)
        self.assertEqual(app.theme.name, "Graphite")
        self.assertFalse(app.dirty)
        self.assertEqual(dumps(app.tree), "Math $E=mc^2$\n")

    def test_unknown_math_style_is_rejected(self):
        with self.assertRaises(ValueError):
            render_math("plain text", style="bigger")
        with self.assertRaises(ValueError):
            latex_to_unicode("x^2", style="huge")

    def test_f5_toggles_readable_and_compact_without_dirtying_text(self):
        app, screen = run("Energy $E=mc^2$\n", [curses.KEY_F5, curses.KEY_F5, QUIT])
        self.assertEqual(screen.frames[0][0], "* Energy E = mc^2")
        self.assertEqual(screen.frames[1][0], "* Energy E = mc²")
        self.assertEqual(screen.frames[2][0], "* Energy E = mc^2")
        self.assertEqual(dumps(app.tree), "Energy $E=mc^2$\n")
        self.assertFalse(app.dirty)

    def test_f4_still_shows_unchanged_latex(self):
        app, screen = run("$x^2$\n", [curses.KEY_F4, curses.KEY_F5, QUIT])
        self.assertEqual(screen.frames[1][0], "* $x^2$")
        self.assertEqual(screen.frames[2][0], "* $x^2$")
        self.assertEqual(dumps(app.tree), "$x^2$\n")
        self.assertFalse(app.dirty)


class EasyInsertionTest(unittest.TestCase):
    def test_o_is_one_key_sibling_addition(self):
        app, _ = run("alpha\n", ["o", *"beta", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "alpha\nbeta\n")

    def test_ctrl_enter_csi_u_adds_sibling_in_outline(self):
        app, _ = run("alpha\n", [CSI_U, *"beta", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "alpha\nbeta\n")

    def test_ctrl_enter_xterm_adds_sibling_in_outline(self):
        app, _ = run("alpha\n", [MODIFY_OTHER_KEYS, *"beta", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "alpha\nbeta\n")

    def test_ctrl_enter_in_editor_accepts_then_opens_next_bullet(self):
        app, _ = run("alpha\n", ["\n", "!", CSI_U, *"beta", "\n", QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "alpha!\nbeta\n")

    def test_ctrl_enter_can_chain_nodes_without_recursion(self):
        keys = ["o", *"one", CSI_U, *"two", CSI_U, *"three", "\n", QUIT, DISCARD]
        app, _ = run("root\n", keys)
        self.assertEqual(dumps(app.tree), "root\none\ntwo\nthree\n")

    def test_escape_after_chained_sibling_preserves_previous_sibling(self):
        app, _ = run("root\n", ["o", *"one", CSI_U, ESC, QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), "root\none\n")

    def test_ctrl_enter_modifiers_do_not_swallow_literal_escape(self):
        app, _ = run("root\n", ["\n", ESC, QUIT])
        self.assertEqual(dumps(app.tree), "root\n")

    def test_unrecognized_escape_sequence_not_treated_as_new_bullet(self):
        app, _ = run("root\n", [(ESC, *"[999;1u"), QUIT])
        self.assertEqual(dumps(app.tree), "root\n")


class ThemesTest(unittest.TestCase):
    def test_all_palettes_are_complete_hex_colors(self):
        self.assertEqual(len(THEMES), 8)
        self.assertIn(DEFAULT_THEME, THEMES)
        for name, theme in THEMES.items():
            self.assertEqual(theme.name, name)
            for field in ("background", "foreground", "muted", "accent", "selection",
                          "status", "urgent", "high", "medium", "low", "done"):
                color = getattr(theme, field)
                self.assertRegex(color, r"^#[0-9a-f]{6}$")

    def test_256_and_16_palette_indices(self):
        self.assertTrue(16 <= closest_index("#268bd2", 256) < 256)
        self.assertTrue(0 <= closest_index("#268bd2", 16) < 16)
        self.assertTrue(0 <= closest_index("#268bd2", 8) < 8)

    def test_preferences_roundtrip_and_reject_invalid_names(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "pines" / "config.json"
            self.assertEqual(load_settings(config), {})
            self.assertTrue(save_settings(config, "Nord", "compact"))
            self.assertEqual(load_settings(config), {"theme": "Nord", "math_style": "compact"})
            self.assertFalse(save_settings(config, "Unlisted", "compact"))
            self.assertFalse(save_settings(config, "Nord", "oversized"))
            self.assertEqual(load_settings(config)["theme"], "Nord")
            config.write_text("{invalid json", encoding="utf-8")
            self.assertEqual(load_settings(config), {})

    def test_theme_picker_enter_saves_and_esc_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "pines.json"
            screen = FakeScreen([curses.KEY_F6, curses.KEY_DOWN, "\n", QUIT], height=20, width=80)
            engine = ThemeEngine(screen, config)
            app = App(screen, loads("Root\n"), "notes.txt", theme=engine)
            app.run()
            self.assertEqual(engine.name, "Solarized Light")
            self.assertFalse(app.dirty)
            self.assertEqual(load_settings(config)["theme"], "Solarized Light")
            screen = FakeScreen([curses.KEY_F6, curses.KEY_DOWN, ESC, QUIT], height=20, width=80)
            engine = ThemeEngine(screen, config)
            app = App(screen, loads("Root\n"), "notes.txt", theme=engine)
            app.run()
            self.assertEqual(engine.name, "Solarized Light")
            self.assertEqual(load_settings(config)["theme"], "Solarized Light")

    def test_math_style_is_persisted_with_theme(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "prefs.json"
            screen = FakeScreen([curses.KEY_F5, QUIT])
            engine = ThemeEngine(screen, config)
            App(screen, loads("$x^2$\n"), "notes.txt", theme=engine).run()
            self.assertEqual(json.loads(config.read_text())["math_style"], "compact")
            other = ThemeEngine(FakeScreen([QUIT]), config)
            self.assertEqual((other.name, other.math_style), ("Solarized Dark", "compact"))

    def test_color_pairs_on_256_color_terminal(self):
        screen = FakeScreen([])
        with (mock.patch("pines.themes.curses.has_colors", return_value=True),
              mock.patch("pines.themes.curses.COLORS", 256, create=True),
              mock.patch("pines.themes.curses.COLOR_PAIRS", 256, create=True),
              mock.patch("pines.themes.curses.init_pair") as init,
              mock.patch("pines.themes.curses.color_pair", side_effect=lambda n: n * 256)):
            engine = ThemeEngine(screen)
            self.assertTrue(engine.color_enabled)
            self.assertEqual(init.call_count, 13)
            self.assertNotEqual(engine.attr("normal"), engine.attr("selected"))
            engine.set_theme("PalmLeaf")
            self.assertTrue(engine.color_enabled)

    def test_theme_picker_does_not_change_notebook_bytes(self):
        app, _ = run("[ ] Task $x_n$ #urgent\n", [curses.KEY_F6, curses.KEY_DOWN,
                                                  "\n", curses.KEY_F5, QUIT])
        self.assertEqual(dumps(app.tree), "[ ] Task $x_n$ #urgent\n")
        self.assertFalse(app.dirty)


if __name__ == "__main__":
    unittest.main()
