"""Pines v0.4.5: notebook-wide incremental search and native @tags."""

import curses
import tempfile
import unittest
from pathlib import Path

from pines.model import Tree
from pines.search import SearchIndex, parse_query
from pines.tags import canonical, is_tag_token, tags_in
from pines.textfile import dumps, loads
from pines.ui import App, ctrl
from tests.test_ui import FakeScreen, QUIT, DISCARD, run

ESC = "\x1b"


class TagExtractionTests(unittest.TestCase):
    def test_multiple_tags_and_canonical_case(self):
        self.assertEqual(tags_in("Work @ASTR @project-X @ASTR"), frozenset({"astr", "project-x"}))

    def test_no_false_tags_in_email_and_identifiers(self):
        self.assertEqual(tags_in("me@example.com x@y and @Research"), frozenset({"research"}))

    def test_no_tags_inside_wiki_links_math_or_escaped_text(self):
        source = r"Hi [[https://example.com/@user]] $x_@noise$ \@escaped @real"
        self.assertEqual(tags_in(source), frozenset({"real"}))

    def test_unicode_tag_and_dash_underscore(self):
        self.assertEqual(tags_in("@Café @test-1 @test_2"), frozenset({"café", "test-1", "test_2"}))
        self.assertEqual(canonical("CAFÉ"), "café")

    def test_tag_token_has_complete_name(self):
        self.assertTrue(is_tag_token("@TUT"))
        self.assertFalse(is_tag_token("@"))
        self.assertFalse(is_tag_token("@42"))
        self.assertFalse(is_tag_token("user@TUT"))
        self.assertFalse(is_tag_token("@TUT."))


class SearchLogicTests(unittest.TestCase):
    def setUp(self):
        self.pages = {
            "/book/a.txt": loads("Work @ASTR\n\tSEM detectors\n\t[ ] Verify absorption @urgent\nPersonal\n\tRead novel\n"),
            "/book/b.txt": loads("University @TUT\n\tSEM training\n\tHamiltonian $\\hat{H}\\psi=E\\psi$\n"),
        }
        self.index = SearchIndex(self.pages, "/book/a.txt")

    def test_search_terms_and_phrase(self):
        self.assertEqual(len(self.index.find("SEM")[0]), 2)
        self.assertEqual(len(self.index.find('"SEM detectors"')[0]), 1)
        self.assertEqual(len(self.index.find("SEM detectors")[0]), 1)
        self.assertEqual(len(self.index.find("SEM ant")[0]), 0)
        self.assertEqual(len(self.index.find("sem")[0]), 2)

    def test_parse_incomplete_phrase_incrementally(self):
        self.assertEqual(parse_query('"SEM detector').terms, ('sem detector',))
        self.assertEqual(parse_query('"SEM detectors" @ASTR').tags, frozenset({'astr'}))

    def test_tag_only_finds_heading_and_descendants(self):
        hits, count = self.index.find("@astr")
        self.assertEqual(count, 3)
        self.assertEqual([hit.text for hit in hits], ["Work @ASTR", "SEM detectors", "Verify absorption @urgent"])

    def test_multiple_tags_are_and(self):
        hits, _ = self.index.find("@astr @urgent")
        self.assertEqual([hit.text for hit in hits], ["Verify absorption @urgent"])
        self.assertFalse(self.index.find("@TUT @ASTR")[0])

    def test_tag_and_search_terms_are_and(self):
        hits, _ = self.index.find("SEM @TUT")
        self.assertEqual([hit.text for hit in hits], ["SEM training"])

    def test_current_page_order_and_context_path(self):
        hits, _ = self.index.find("SEM")
        self.assertEqual(hits[0].document_key, "/book/a.txt")
        self.assertIn("Work @ASTR / SEM detectors", hits[0].label)

    def test_file_scan_keeps_live_identity(self):
        target = self.pages["/book/b.txt"].root.children[0].children[0]
        hits, _ = self.index.find("SEM @TUT")
        self.assertIs(hits[0].node, target)

    def test_tag_counts_count_inheritance(self):
        self.assertEqual(self.index.tag_counts(), [("astr", 3), ("tut", 3), ("urgent", 1)])

    def test_empty_bullet_not_a_tag_result(self):
        index = SearchIndex({"a": loads("Work @ASTR\n\t\n\tRead\n")}, "a")
        self.assertEqual([hit.text for hit in index.find("@astr")[0]],
                         ["Work @ASTR", "Read"])

    def test_explicit_tag_changes_when_node_reparented(self):
        tree = loads("Work @ASTR\n\tRead\nOther @TUT\n")
        item = tree.root.children[0].children[0]
        tree.root.children[1].append(item)
        index = SearchIndex({"a": tree}, "a")
        self.assertNotIn(item, [hit.node for hit in index.find("@ASTR")[0]])
        self.assertIn(item, [hit.node for hit in index.find("@TUT")[0]])

    def test_blank_query_returns_no_results(self):
        self.assertEqual(self.index.find(" "), ([], 0))
        self.assertEqual(self.index.find("@"), ([], 0))

    def test_limit_with_total_count(self):
        hits, total = self.index.find("SEM", limit=1)
        self.assertEqual((len(hits), total), (1, 2))

    def test_tagged_heading_changes_no_stored_bullets(self):
        original = dumps(self.pages["/book/a.txt"])
        self.index.find("@ASTR")
        self.assertEqual(dumps(self.pages["/book/a.txt"]), original)


class SearchUITests(unittest.TestCase):
    def test_slash_search_and_escape_do_not_modify_note(self):
        app, screen = run("Read photons\n", ["/", *"photon", ESC, QUIT])
        self.assertFalse(app.dirty)
        self.assertEqual(dumps(app.tree), "Read photons\n")
        self.assertTrue(any("1 matching bullets" in " ".join(frame) for frame in screen.frames))

    def test_live_text_filter_updates_results(self):
        app, screen = run("Photon\nElectron\n", ["/", "p", "h", ESC, QUIT])
        self.assertTrue(any("1 matching bullets" in " ".join(frame) for frame in screen.frames))
        self.assertEqual(app.cursor.text, "Photon")

    def test_enter_opens_folded_bullet_without_modifying_data(self):
        tree = loads("Work\n\tPhotodiode study\nOther\n")
        screen = FakeScreen(["/", *"Photodiode", "\n", QUIT])
        app = App(screen, tree, "unused.txt")
        app.run()
        self.assertEqual(app.cursor.text, "Photodiode study")
        self.assertFalse(app.dirty)
        self.assertEqual(dumps(tree), "Work\n\tPhotodiode study\nOther\n")

    def test_search_opens_foreign_page_and_back_history(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Source\n", encoding="utf-8")
            b.write_text("Materials @science\n\tGe detectors\n", encoding="utf-8")
            app, _ = run(a.read_text(), ["/", *"Ge detector", "\n", ctrl("B"), QUIT], path=str(a))
            self.assertEqual(app.document_key, str(a.resolve()))
            self.assertEqual(a.read_text(), "Source\n")
            self.assertEqual(b.read_text(), "Materials @science\n\tGe detectors\n")

    def test_tag_browser_then_enter_navigates_to_foreign_child(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Hello\n", encoding="utf-8")
            b.write_text("Project @TUT\n\tPaper review\n", encoding="utf-8")
            app, screen = run(a.read_text(), ["t", "\n", curses.KEY_DOWN, "\n", QUIT], path=str(a))
            self.assertEqual(app.document_key, str(b.resolve()))
            self.assertEqual(app.cursor.text, "Paper review")
            self.assertTrue(any("NOTEBOOK TAGS" in " ".join(f) for f in screen.frames))

    def test_ctrl_p_search_shortcut(self):
        app, _ = run("Read photons\nOther\n", [ctrl("P"), *"other", "\n", QUIT])
        self.assertEqual(app.cursor.text, "Other")

    def test_search_from_empty_unsaved_outline(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "new.txt"
            b = Path(folder) / "b.txt"
            b.write_text("Existing node\n", encoding="utf-8")
            app, _ = run("", ["/", *"Existing", "\n", QUIT], path=str(a))
            self.assertEqual(app.document_key, str(b.resolve()))
            self.assertFalse(a.exists())

    def test_tag_browser_empty_has_no_effect(self):
        app, _ = run("Nothing\n", ["t", QUIT])
        self.assertEqual(app.document_key, str(Path('unused.txt').resolve()))
        self.assertFalse(app.dirty)

    def test_explicit_tag_browser_at_key(self):
        app, screen = run("Research @ASTR\n", ["@", ESC, QUIT])
        self.assertFalse(app.dirty)
        self.assertTrue(any("NOTEBOOK TAGS" in " ".join(f) for f in screen.frames))

    def test_search_ctrl_u_clears_filter(self):
        app, screen = run("Quantum\n", ["/", *"Quantum", ctrl("U"), "Q", ESC, QUIT])
        self.assertFalse(app.dirty)
        self.assertTrue(any("matching bullets" in " ".join(f) for f in screen.frames))

    def test_search_small_terminal_safe(self):
        app, _ = run("Quantum @TUT\n", ["/", "@", "T", ESC, QUIT], height=4, width=17)
        self.assertEqual(dumps(app.tree), "Quantum @TUT\n")

    def test_unsaved_current_page_is_indexed_and_saves_before_external_jump(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("Original\n", encoding="utf-8")
            b.write_text("Destination\n", encoding="utf-8")
            app, _ = run(a.read_text(), ["\n", *" @active", "\n", "/", *"destination", "\n", QUIT], path=str(a))
            self.assertEqual(app.document_key, str(b.resolve()))
            self.assertEqual(a.read_text(encoding="utf-8"), "Original @active\n")

    def test_search_current_modified_title_and_open_without_disk_save(self):
        app, _ = run("Original\n", ["\n", *" @active", "\n", "/", *"active", "\n", QUIT, DISCARD])
        self.assertEqual(app.cursor.text, "Original @active")
        self.assertTrue(app.dirty)

    def test_external_change_between_search_and_jump_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("A\n", encoding="utf-8")
            b.write_text("Target\n", encoding="utf-8")
            def alter(_screen):
                b.write_text("Changed outside\n", encoding="utf-8")
            app, _ = run(a.read_text(), ["/", *"Target", alter, "\n", QUIT], path=str(a))
            self.assertEqual(app.document_key, str(a.resolve()))
            self.assertEqual(b.read_text(), "Changed outside\n")

    def test_search_from_mindmap(self):
        app, _ = run("Physics\n\tOptics\n", [curses.KEY_F7, "/", *"optics", "\n", QUIT])
        self.assertEqual(app.cursor.text, "Optics")

    def test_tag_browser_from_mindmap(self):
        app, _ = run("Physics @TUT\n\tOptics\n", [curses.KEY_F7, "t", ESC, QUIT])
        self.assertFalse(app.dirty)


if __name__ == "__main__":
    unittest.main()
