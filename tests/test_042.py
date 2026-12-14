"""Notebook-wide reuse and stable cross-page links (v0.4.2)."""
import tempfile
import unittest
from pathlib import Path

from pines import textfile
from pines.ui import App
from tests.test_ui import FakeScreen, QUIT, DISCARD, ESC, ctrl, curses, run


class SharedTargetsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.physics = self.folder / "physics.txt"
        self.a = self.folder / "quantum.txt"
        self.b = self.folder / "semiconductors.txt"
        self.physics.write_text("Physics\n\tHamiltonian ^hamiltonian\n", encoding="utf-8")
        self.a.write_text("See [[Hamiltonian]]\n", encoding="utf-8")
        self.b.write_text("See [[Hamiltonian]]\n", encoding="utf-8")

    def test_title_in_two_pages_resolves_to_existing_single_target(self):
        for page in (self.a, self.b):
            app, _ = run(page.read_text(), [ctrl("L"), QUIT], path=str(page))
            self.assertEqual(app.document_key, str(self.physics.resolve()))
            self.assertEqual(app.cursor.text, "Hamiltonian ^hamiltonian")
            self.assertEqual(page.read_text(), "See [[Hamiltonian]]\n")
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         ["physics.txt", "quantum.txt", "semiconductors.txt"])

    def test_local_title_still_has_priority(self):
        self.a.write_text("[[Hamiltonian]]\nHamiltonian\n")
        app, _ = run(self.a.read_text(), [ctrl("L"), QUIT], path=str(self.a))
        self.assertEqual(app.document_key, str(self.a.resolve()))
        self.assertEqual(app.cursor.text, "Hamiltonian")

    def test_multiple_global_matches_offer_choice(self):
        self.b.write_text("Hamiltonian\n")
        app, screen = run(self.a.read_text(), [ctrl("L"), curses.KEY_DOWN, "\n", QUIT], path=str(self.a))
        self.assertEqual(app.document_key, str(self.b.resolve()))
        self.assertEqual(app.cursor.text, "Hamiltonian")
        self.assertIn("EXISTING NOTEBOOK TARGETS", "\n".join("\n".join(frame) for frame in screen.frames))

    def test_f10_creates_portable_anchor_link(self):
        app, _ = run("Hamiltonian\n", [curses.KEY_F10, QUIT, DISCARD], path=str(self.physics))
        self.assertEqual(app.cursor.text, "Hamiltonian ^hamiltonian")
        self.assertEqual(app.clipboard_text,
                         "[[physics.txt#hamiltonian|Hamiltonian]]")
        self.assertTrue(app.dirty)

    def test_g_is_a_portable_link_fallback(self):
        app, _ = run("Hamiltonian\n", ["g", QUIT, DISCARD], path=str(self.physics))
        self.assertEqual(app.clipboard_text, "[[physics.txt#hamiltonian|Hamiltonian]]")

    def test_f9_local_link_remains_unchanged(self):
        app, _ = run("Hamiltonian\n", [curses.KEY_F9, QUIT, DISCARD], path=str(self.physics))
        self.assertEqual(app.clipboard_text, "[[#hamiltonian]]")

    def test_both_portable_links_resolve_and_backlink(self):
        shared = "See [[physics.txt#hamiltonian|Hamiltonian]]\n"
        self.a.write_text(shared)
        self.b.write_text(shared)
        app, screen = run(self.physics.read_text(), [curses.KEY_RIGHT, curses.KEY_F8, ESC, QUIT], path=str(self.physics))
        # The source pages were never opened in this Pines session.
        self.assertIn("BACKLINKS (2)", "\n".join("\n".join(frame) for frame in screen.frames))
        self.assertEqual(app.path, str(self.physics))

    def test_global_bare_title_backlinks_from_both_pages(self):
        app, screen = run(self.physics.read_text(), [curses.KEY_RIGHT, curses.KEY_F8, ESC, QUIT], path=str(self.physics))
        self.assertIn("BACKLINKS (2)", "\n".join("\n".join(frame) for frame in screen.frames))

    def test_global_backlink_can_visit_previous_unopened_file(self):
        shared = "See [[physics.txt#hamiltonian|Hamiltonian]]\n"
        self.a.write_text(shared)
        self.b.write_text(shared)
        app, _ = run(self.physics.read_text(),
                     [curses.KEY_RIGHT, curses.KEY_F8, curses.KEY_DOWN, "\n", QUIT],
                     path=str(self.physics))
        self.assertEqual(app.document_key, str(self.b.resolve()))
        self.assertEqual(app.cursor.text, shared.strip())

    def test_f10_link_pasted_from_other_page_via_editor(self):
        self.a.write_text("See \n")
        app = App(FakeScreen([]), textfile.load(self.physics), str(self.physics))
        app.cursor = app.tree.root.children[0].children[0]
        app.portable_link()
        copied = app.clipboard_text
        src = "See " + copied + "\n"
        app2, _ = run(src, [ctrl("L"), QUIT], path=str(self.a))
        self.assertEqual(app2.document_key, str(self.physics.resolve()))
        self.assertEqual(app2.cursor.text, "Hamiltonian ^hamiltonian")

    def test_stale_cached_target_does_not_get_used_silently(self):
        self.a.write_text("See [[Hamiltonian]]\n")
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        app.notebook_matches(__import__('pines.links', fromlist=['parse_target']).parse_target('Hamiltonian'))
        self.physics.write_text("Hamiltonian replaced\n")
        app.follow_link()
        self.assertEqual(app.document_key, str(self.a.resolve()))
        self.assertIn("changed outside Pines", app.message)


if __name__ == "__main__":
    unittest.main()
