import unittest

from pines.model import Node, Status, Tree


def sample() -> Tree:
    """a
         b
         c
           d
       e
    """
    return Tree([Node("a", children=[Node("b"), Node("c", children=[Node("d")])]), Node("e")])


def find(tree: Tree, text: str) -> Node:
    return next(node for node in tree.walk() if node.text == text)


def outline(nodes) -> list[str]:
    """Nodes as text indented two spaces per level: readable in assertions."""
    return ["  " * node.depth + node.text for node in nodes]


class StructureTest(unittest.TestCase):
    def test_constructor_links_parents(self):
        tree = sample()
        a, c = find(tree, "a"), find(tree, "c")
        self.assertIs(a.parent, tree.root)
        self.assertIs(c.parent, a)
        self.assertIs(find(tree, "d").parent, c)

    def test_depth_index_and_previous_sibling(self):
        tree = sample()
        b, c, d = find(tree, "b"), find(tree, "c"), find(tree, "d")
        self.assertEqual((find(tree, "a").depth, c.depth, d.depth), (0, 1, 2))
        self.assertEqual((b.index, c.index), (0, 1))
        self.assertIs(c.prev_sibling, b)
        self.assertIsNone(b.prev_sibling)

    def test_ancestors_run_up_to_the_root(self):
        tree = sample()
        self.assertEqual([n.text for n in find(tree, "d").ancestors()], ["c", "a", ""])
        self.assertIs(list(find(tree, "d").ancestors())[-1], tree.root)

    def test_walk_is_document_order(self):
        self.assertEqual(outline(sample().walk()), ["a", "  b", "  c", "    d", "e"])

    def test_append_moves_a_node_with_its_subtree(self):
        tree = sample()
        find(tree, "e").append(find(tree, "c"))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "e", "  c", "    d"])

    def test_a_node_cannot_move_into_its_own_subtree(self):
        tree = sample()
        a, d = find(tree, "a"), find(tree, "d")
        with self.assertRaises(ValueError):
            d.append(a)
        with self.assertRaises(ValueError):
            a.append(a)
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "e"])

    def test_deep_outlines_do_not_hit_the_recursion_limit(self):
        tree = Tree([Node("0")])
        node = tree.root.children[0]
        for i in range(1, 5000):
            node = node.append(Node(str(i), expanded=True))
        self.assertEqual(len(list(tree.walk())), 5000)
        self.assertEqual(len(tree.visible(node)), 5000)


class VisibleTest(unittest.TestCase):
    def test_folded_nodes_hide_their_children(self):
        self.assertEqual(outline(sample().visible()), ["a", "e"])

    def test_unfolded_nodes_show_their_children(self):
        tree = sample()
        find(tree, "a").expanded = True
        self.assertEqual(outline(tree.visible()), ["a", "  b", "  c", "e"])

    def test_unfolded_node_inside_a_folded_one_stays_hidden(self):
        tree = sample()
        find(tree, "c").expanded = True
        self.assertEqual(outline(tree.visible()), ["a", "e"])

    def test_focus_opens_the_path_to_it_without_unfolding(self):
        tree = sample()
        rows = tree.visible(focus=find(tree, "d"))
        self.assertEqual(outline(rows), ["a", "  b", "  c", "    d", "e"])
        self.assertFalse(find(tree, "a").expanded or find(tree, "c").expanded)

    def test_empty_outline(self):
        self.assertEqual(Tree().visible(), [])
        self.assertEqual(list(Tree().walk()), [])


class InsertTest(unittest.TestCase):
    def test_sibling_goes_right_below(self):
        tree = sample()
        new = tree.insert_sibling(find(tree, "b"), "new")
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  new", "  c", "    d", "e"])
        self.assertIs(new.parent, find(tree, "a"))

    def test_sibling_of_a_top_level_node(self):
        tree = sample()
        tree.insert_sibling(find(tree, "a"), "new")
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "new", "e"])

    def test_sibling_of_a_checkbox_item_gets_an_open_checkbox(self):
        tree = Tree([Node("done", Status.DONE), Node("plain")])
        self.assertIs(tree.insert_sibling(find(tree, "done")).status, Status.TODO)
        self.assertIs(tree.insert_sibling(find(tree, "plain")).status, Status.NONE)

    def test_child_is_appended_and_its_parent_unfolded(self):
        tree = sample()
        a = find(tree, "a")
        tree.insert_child(a, "new")
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "  new", "e"])
        self.assertTrue(a.expanded)
        self.assertIn(find(tree, "new"), tree.visible())

    def test_child_of_a_checkbox_item_gets_a_checkbox(self):
        tree = Tree([Node("list", Status.TODO)])
        self.assertIs(tree.insert_child(find(tree, "list")).status, Status.TODO)

    def test_child_of_the_root_is_a_top_level_node(self):
        tree = Tree()
        first = tree.insert_child(tree.root, "first")
        tree.insert_child(tree.root, "second")
        self.assertEqual(outline(tree.walk()), ["first", "second"])
        self.assertEqual(first.depth, 0)


class DeleteTest(unittest.TestCase):
    def test_delete_removes_the_subtree(self):
        tree = sample()
        tree.delete(find(tree, "c"))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "e"])

    def test_focus_moves_to_the_next_sibling(self):
        tree = sample()
        self.assertIs(tree.delete(find(tree, "b")), find(tree, "c"))

    def test_focus_falls_back_to_the_previous_sibling(self):
        tree = sample()
        self.assertIs(tree.delete(find(tree, "c")), find(tree, "b"))

    def test_focus_falls_back_to_the_parent(self):
        tree = sample()
        self.assertIs(tree.delete(find(tree, "d")), find(tree, "c"))

    def test_deleting_the_last_node_leaves_an_empty_outline(self):
        tree = Tree([Node("only")])
        self.assertIsNone(tree.delete(find(tree, "only")))
        self.assertEqual(tree.root.children, [])


class IndentTest(unittest.TestCase):
    def test_indent_moves_under_the_sibling_above_with_its_subtree(self):
        tree = sample()
        self.assertTrue(tree.indent(find(tree, "c")))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "    c", "      d", "e"])
        self.assertTrue(find(tree, "b").expanded)

    def test_indent_becomes_the_last_child(self):
        tree = sample()
        tree.indent(find(tree, "e"))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "  e"])

    def test_indent_without_a_sibling_above_does_nothing(self):
        tree = sample()
        self.assertFalse(tree.indent(find(tree, "b")))
        self.assertFalse(tree.indent(find(tree, "a")))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "e"])

    def test_outdent_moves_right_after_the_parent(self):
        tree = sample()
        self.assertTrue(tree.outdent(find(tree, "b")))
        # c, below b, stays with the old parent (Tines' movenode left)
        self.assertEqual(outline(tree.walk()), ["a", "  c", "    d", "b", "e"])

    def test_outdent_at_the_top_level_does_nothing(self):
        tree = sample()
        self.assertFalse(tree.outdent(find(tree, "a")))
        self.assertEqual(outline(tree.walk()), ["a", "  b", "  c", "    d", "e"])

    def test_indent_then_outdent_restores_a_last_child(self):
        tree = sample()
        before = outline(tree.walk())
        tree.indent(find(tree, "c"))
        tree.outdent(find(tree, "c"))
        self.assertEqual(outline(tree.walk()), before)


class CheckboxTest(unittest.TestCase):
    def test_toggle_todo_adds_and_removes_the_checkbox(self):
        node = Node("x")
        node.toggle_todo()
        self.assertIs(node.status, Status.TODO)
        node.toggle_todo()
        self.assertIs(node.status, Status.NONE)
        node.status = Status.DONE
        node.toggle_todo()
        self.assertIs(node.status, Status.NONE)

    def test_toggle_done_ticks_and_unticks(self):
        node = Node("x", Status.TODO)
        node.toggle_done()
        self.assertIs(node.status, Status.DONE)
        node.toggle_done()
        self.assertIs(node.status, Status.TODO)

    def test_toggle_done_leaves_a_plain_node_alone(self):
        node = Node("x")
        node.toggle_done()
        self.assertIs(node.status, Status.NONE)


if __name__ == "__main__":
    unittest.main()
