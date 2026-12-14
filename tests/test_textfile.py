import doctest
import os
import stat
import tempfile
import unittest
from pathlib import Path

from pines import textfile
from pines.model import Node, Status, Tree
from pines.textfile import dumps, load, loads, save, split_checkbox

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load_tests(loader, tests, ignore):
    tests.addTests(doctest.DocTestSuite(textfile))
    return tests


def shape(tree: Tree) -> list[tuple[int, str, str]]:
    """(depth, status, text) for every node, in document order."""
    return [(node.depth, node.status.value, node.text) for node in tree.walk()]


class LoadTest(unittest.TestCase):
    def test_tabs_give_the_depth(self):
        tree = loads("a\n\tb\n\t\tc\n\td\ne\n")
        self.assertEqual(shape(tree), [
            (0, "none", "a"), (1, "none", "b"), (2, "none", "c"), (1, "none", "d"), (0, "none", "e"),
        ])
        self.assertEqual([child.text for child in tree.root.children[0].children], ["b", "d"])

    def test_checkbox_markers(self):
        tree = loads("[ ] open\n[x] done\n[X] also done\n")
        self.assertEqual(shape(tree), [(0, "todo", "open"), (0, "done", "done"), (0, "done", "also done")])

    def test_a_marker_needs_a_space_after_it(self):
        tree = loads("[ ]tight\n[x]tight\n[1] reference\n [ ] indented by a space\n")
        self.assertEqual([n.status for n in tree.walk()], [Status.NONE] * 4)
        self.assertEqual(tree.root.children[0].text, "[ ]tight")

    def test_a_bare_marker_is_an_empty_checkbox_item(self):
        self.assertEqual(shape(loads("[ ]\n[x]\n")), [(0, "todo", ""), (0, "done", "")])

    def test_only_one_marker_is_taken(self):
        self.assertEqual(shape(loads("[ ] [x] text\n")), [(0, "todo", "[x] text")])

    def test_text_is_kept_verbatim(self):
        tree = loads("  two spaces\t and a tab  \n")
        self.assertEqual(tree.root.children[0].text, "  two spaces\t and a tab  ")

    def test_an_over_indented_line_becomes_a_child_of_the_line_above(self):
        self.assertEqual(shape(loads("a\n\t\t\tb\n\tc\n")), [(0, "none", "a"), (1, "none", "b"), (1, "none", "c")])

    def test_equally_over_indented_lines_are_siblings(self):
        # Tines would nest c under b here (file.c: import_node_text)
        tree = loads("a\n\t\tb\n\t\tc\n")
        self.assertEqual(shape(tree), [(0, "none", "a"), (1, "none", "b"), (1, "none", "c")])

    def test_an_indented_first_line_is_a_top_level_node(self):
        self.assertEqual(shape(loads("\tb\na\n")), [(0, "none", "b"), (0, "none", "a")])

    def test_blank_lines_are_empty_nodes(self):
        tree = loads("a\n\nb\n\t\n")
        self.assertEqual(shape(tree), [(0, "none", "a"), (0, "none", ""), (0, "none", "b"), (1, "none", "")])

    def test_line_endings(self):
        expected = shape(loads("a\n\tb\n"))
        for source in ("a\r\n\tb\r\n", "a\r\tb\r", "a\n\tb"):
            with self.subTest(source=source):
                self.assertEqual(shape(loads(source)), expected)

    def test_empty_input(self):
        self.assertEqual(shape(loads("")), [])
        self.assertEqual(shape(loads("\n")), [(0, "none", "")])

    def test_nodes_load_folded(self):
        self.assertFalse(any(node.expanded for node in loads("a\n\tb\n\t\tc\n").walk()))


class DumpTest(unittest.TestCase):
    def test_dump(self):
        tree = Tree([
            Node("Groceries", children=[Node("milk", Status.TODO), Node("bread", Status.DONE)]),
            Node("Ideas", expanded=True, children=[Node("", children=[Node("deep")])]),
        ])
        self.assertEqual(dumps(tree), "Groceries\n\t[ ] milk\n\t[x] bread\nIdeas\n\t\n\t\tdeep\n")

    def test_empty_checkbox_items_have_no_trailing_space(self):
        self.assertEqual(dumps(Tree([Node("", Status.TODO), Node("", Status.DONE)])), "[ ]\n[x]\n")

    def test_empty_outline(self):
        self.assertEqual(dumps(Tree()), "")

    def test_capital_x_is_written_as_small_x(self):
        self.assertEqual(dumps(loads("[X] done\n")), "[x] done\n")

    def test_a_canonical_file_round_trips_exactly(self):
        source = "Plan\n\t[ ] draft\n\t[x] outline\n\t\tnotes  with  spaces\n\n[ ]\nEnd\n"
        self.assertEqual(dumps(loads(source)), source)

    def test_a_tree_round_trips(self):
        tree = Tree([
            Node("a", Status.DONE, children=[Node("b", children=[Node("c", Status.TODO)]), Node("")]),
            Node("tab\tinside"),
        ])
        self.assertEqual(shape(loads(dumps(tree))), shape(tree))

    def test_line_breaks_cannot_be_saved(self):
        for text in ("two\nlines", "carriage\rreturn"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "line 2"):
                dumps(Tree([Node("ok"), Node(text)]))

    def test_a_plain_text_starting_with_a_tab_cannot_be_saved(self):
        with self.assertRaises(ValueError):
            dumps(Tree([Node("\tfloating")]))
        # behind a checkbox the tab is harmless
        tree = Tree([Node("\tfloating", Status.TODO)])
        self.assertEqual(shape(loads(dumps(tree))), shape(tree))

    def test_a_plain_text_that_looks_like_a_checkbox_reads_back_as_one(self):
        # the one documented exception to the round trip
        self.assertEqual(shape(loads(dumps(Tree([Node("[ ] x")])))), [(0, "todo", "x")])

    def test_fold_state_is_not_saved(self):
        tree = Tree([Node("a", expanded=True, children=[Node("b")])])
        self.assertEqual(dumps(tree), "a\n\tb\n")


class SplitCheckboxTest(unittest.TestCase):
    def test_split_checkbox(self):
        self.assertEqual(split_checkbox("[ ] a"), (Status.TODO, "a"))
        self.assertEqual(split_checkbox("[x]  a"), (Status.DONE, " a"))
        self.assertEqual(split_checkbox("[ ]"), (Status.TODO, ""))
        self.assertEqual(split_checkbox("[]"), (Status.NONE, "[]"))
        self.assertEqual(split_checkbox(""), (Status.NONE, ""))


class FileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "notes.txt"

    def test_save_and_load(self):
        tree = loads("a\n\t[ ] b\nc ü 中\n")
        save(tree, self.path)
        self.assertEqual(self.path.read_bytes(), "a\n\t[ ] b\nc ü 中\n".encode("utf-8"))
        self.assertEqual(shape(load(self.path)), shape(tree))

    def test_save_replaces_the_file_and_leaves_no_temporary_file(self):
        self.path.write_text("old\n")
        save(loads("new\n"), self.path)
        self.assertEqual(self.path.read_text(), "new\n")
        self.assertEqual(os.listdir(self.folder), ["notes.txt"])

    @unittest.skipIf(os.name != "posix", "POSIX permissions")
    def test_save_keeps_the_file_mode(self):
        self.path.write_text("old\n")
        self.path.chmod(0o600)
        save(loads("new\n"), self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    @unittest.skipIf(os.name != "posix", "symlinks")
    def test_save_writes_through_a_symlink(self):
        real = self.folder / "real.txt"
        real.write_text("old\n")
        self.path.symlink_to(real)
        save(loads("new\n"), self.path)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(real.read_text(), "new\n")

    def test_a_failed_save_leaves_the_old_file_alone(self):
        self.path.write_text("old\n")
        with self.assertRaises(ValueError):
            save(Tree([Node("bad\ntext")]), self.path)
        self.assertEqual(self.path.read_text(), "old\n")
        self.assertEqual(os.listdir(self.folder), ["notes.txt"])

    def test_a_byte_order_mark_is_ignored(self):
        self.path.write_bytes(b"\xef\xbb\xbfa\n\tb\n")
        self.assertEqual(shape(load(self.path)), [(0, "none", "a"), (1, "none", "b")])

    def test_windows_line_endings_are_read_and_unix_ones_written(self):
        self.path.write_bytes(b"a\r\n\tb\r\n")
        save(load(self.path), self.path)
        self.assertEqual(self.path.read_bytes(), b"a\n\tb\n")

    def test_the_tutorial_round_trips(self):
        source = (EXAMPLES / "tutorial.txt").read_text(encoding="utf-8")
        self.assertEqual(dumps(loads(source)), source)


if __name__ == "__main__":
    unittest.main()
