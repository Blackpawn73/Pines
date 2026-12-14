"""Pines v0.4.3: auto-saving links, notebook tasks, and safe orphan review."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pines.actions import collect_notebook_actions
from pines import orphans, textfile
from pines.ui import App
from tests.test_ui import FakeScreen, QUIT, DISCARD, ESC, ctrl, curses, run


class NotebookWorkflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.a = self.folder / "work.txt"
        self.b = self.folder / "research.txt"
        self.c = self.folder / "personal.txt"
        self.a.write_text("Work\n\t[ ] Plan experiment #high\n", encoding="utf-8")
        self.b.write_text("Research\n\t[ ] Review detector #urgent\n", encoding="utf-8")
        self.c.write_text("Personal\n\t[ ] Clean room #low\n", encoding="utf-8")

    def test_F3_aggregates_all_pages_and_shows_origins(self):
        app, screen = run(self.a.read_text(), [curses.KEY_F3, ESC, QUIT], path=str(self.a))
        text = "\n".join(screen.frames[1])
        self.assertIn("[research.txt] Review detector", text)
        self.assertIn("[work.txt] Plan experiment", text)
        self.assertIn("[personal.txt] Clean room", text)
        self.assertLess(text.index("URGENT"), text.index("HIGH"))
        self.assertLess(text.index("HIGH"), text.index("LOW"))
        self.assertEqual(self.b.read_text(), "Research\n\t[ ] Review detector #urgent\n")
        self.assertFalse(app.dirty)

    def test_F3_enters_source_page(self):
        app, _ = run(self.a.read_text(), [curses.KEY_F3, "\n", QUIT], path=str(self.a))
        self.assertEqual(app.document_key, str(self.b.resolve()))
        self.assertEqual(app.cursor.text, "Review detector #urgent")

    def test_F3_foreign_checkbox_saves_directly(self):
        app, _ = run(self.a.read_text(), [curses.KEY_F3, " ", ESC, QUIT], path=str(self.a))
        self.assertIn("[x] Review detector #urgent", self.b.read_text())
        self.assertEqual(app.document_key, str(self.a.resolve()))
        self.assertFalse(app.dirty)

    def test_F3_foreign_checkbox_rollback_on_write_error(self):
        app = App(FakeScreen([" "]), textfile.load(self.a), str(self.a))
        original = textfile.save
        def fail_for_foreign(tree, path):
            if str(path) == str(self.b):
                raise OSError("read-only storage")
            return original(tree, path)
        with patch("pines.ui.textfile.save", side_effect=fail_for_foreign):
            app.actions_view()
        self.assertIn("could not save", app.message)
        self.assertEqual(self.b.read_text(), "Research\n\t[ ] Review detector #urgent\n")
        # The unopened page was not cached or changed in memory.
        self.assertNotIn(str(self.b.resolve()), app.documents)

    def test_F3_foreign_checkbox_detects_external_edit(self):
        app = App(FakeScreen([" "]), textfile.load(self.a), str(self.a))
        original_read = app.read_key
        def replace_before_key():
            self.b.write_text("Externally changed\n", encoding="utf-8")
            return original_read()
        with patch.object(app, "read_key", side_effect=replace_before_key):
            app.actions_view()
        self.assertIn("modified outside Pines", app.message)
        self.assertEqual(self.b.read_text(), "Externally changed\n")

    def test_action_collection_preserves_priority_and_source(self):
        pages = {str(self.a): textfile.load(self.a), str(self.b): textfile.load(self.b)}
        items = collect_notebook_actions(pages, str(self.a))
        self.assertEqual([x.document_key for x in items], [str(self.b), str(self.a)])
        self.assertEqual([x.priority for x in items], ["urgent", "high"])

    def test_follow_link_autosaves_current_page(self):
        self.a.write_text("[[research.txt]]\n", encoding="utf-8")
        app, _ = run(self.a.read_text(), [ctrl("T"), ctrl("L"), QUIT], path=str(self.a))
        self.assertEqual(app.document_key, str(self.b.resolve()))
        self.assertEqual(self.a.read_text(), "[ ] [[research.txt]]\n")

    def test_follow_link_failure_keeps_unsaved_editor_and_disk_version(self):
        self.a.write_text("[[research.txt]]\n", encoding="utf-8")
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        app.cursor.toggle_todo()
        app.dirty = True
        self.a.write_text("Another program changed it\n", encoding="utf-8")
        app.follow_link()
        self.assertEqual(app.document_key, str(self.a.resolve()))
        self.assertTrue(app.dirty)
        self.assertEqual(self.a.read_text(), "Another program changed it\n")
        self.assertEqual(len(list(self.folder.glob("work.recovery-*.txt"))), 1)


class OrphanReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.a = self.folder / "index.txt"
        self.a.write_text("Index\n", encoding="utf-8")
        self.stub = self.folder / "carrier-lifetime.txt"
        self.stub.write_text("Carrier Lifetime ^carrier-lifetime\n", encoding="utf-8")

    def candidates(self):
        pages = {str(p): textfile.load(p) for p in self.folder.glob("*.txt")}
        return orphans.find_orphan_stubs(pages, str(self.a))

    def test_standalone_title_only_stub_is_only_a_candidate(self):
        candidates = self.candidates()
        self.assertEqual([Path(c.document_key).name for c in candidates], ["carrier-lifetime.txt"])
        self.assertTrue(self.stub.exists())

    def test_existing_link_prevents_orphan_mark(self):
        for link in ("[[carrier-lifetime.txt#carrier-lifetime]]", "[[Carrier Lifetime]]", "[[carrier-lifetime.txt]]"):
            with self.subTest(link=link):
                self.a.write_text("See " + link + "\n", encoding="utf-8")
                self.assertEqual(self.candidates(), [])

    def test_nonempty_page_is_not_candidate(self):
        self.stub.write_text("Carrier Lifetime ^carrier-lifetime\n\tContent\n", encoding="utf-8")
        self.assertEqual(self.candidates(), [])

    def test_unanchored_page_is_not_candidate(self):
        self.stub.write_text("Carrier Lifetime\n", encoding="utf-8")
        self.assertEqual(self.candidates(), [])

    def test_ambiguous_title_link_keeps_both_pages(self):
        other = self.folder / "carrier-lifetime-2.txt"
        other.write_text("Carrier Lifetime ^carrier-lifetime-2\n", encoding="utf-8")
        self.a.write_text("[[Carrier Lifetime]]\n", encoding="utf-8")
        self.assertEqual(self.candidates(), [])

    def test_F11_move_into_trash_can_be_reversed(self):
        before = self.stub.read_bytes()
        app, screen = run(self.a.read_text(), [curses.KEY_F11, "\n", "y", QUIT], path=str(self.a))
        moved = self.folder / ".pines-trash" / self.stub.name
        self.assertFalse(self.stub.exists())
        self.assertEqual(moved.read_bytes(), before)
        self.assertIn("Moved carrier-lifetime.txt", "\n".join("\n".join(frame) for frame in screen.frames))

    def test_O_key_is_fallback_for_orphan_review_and_cancel(self):
        app, screen = run(self.a.read_text(), ["O", "\n", "n", QUIT], path=str(self.a))
        self.assertTrue(self.stub.exists())
        self.assertIn("unchanged", "\n".join("\n".join(frame) for frame in screen.frames))

    def test_F11_never_moves_referenced_page(self):
        self.a.write_text("See [[carrier-lifetime.txt#carrier-lifetime]]\n", encoding="utf-8")
        app, screen = run(self.a.read_text(), [curses.KEY_F11, QUIT], path=str(self.a))
        self.assertTrue(self.stub.exists())
        self.assertIn("No possible orphan", "\n".join("\n".join(frame) for frame in screen.frames))

    def test_F11_presaves_deleted_link_before_review(self):
        self.a.write_text("See [[carrier-lifetime.txt#carrier-lifetime]]\n", encoding="utf-8")
        app = App(FakeScreen(["\n", "y"]), textfile.load(self.a), str(self.a))
        app.cursor.text = "See nothing"
        app.dirty = True
        app.orphan_review()
        self.assertEqual(self.a.read_text(), "See nothing\n")
        self.assertFalse(self.stub.exists())

    def test_F11_does_not_move_stub_modified_during_confirmation(self):
        app = App(FakeScreen(["\n", "y"]), textfile.load(self.a), str(self.a))
        ask = app.ask
        def external_edit(message):
            self.stub.write_text("Carrier Lifetime ^carrier-lifetime\n\tNew material\n", encoding="utf-8")
            return ask(message)
        with patch.object(app, "ask", side_effect=external_edit):
            app.orphan_review()
        self.assertTrue(self.stub.exists())
        self.assertIn("changed", app.message)


if __name__ == "__main__":
    unittest.main()
