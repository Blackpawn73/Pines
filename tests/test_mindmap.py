"""Layout invariants and map UI regression tests."""
import unittest
from pines import mindmap, textfile
from pines.model import Node, Tree
from tests.test_ui import run, QUIT, DISCARD, ESC, ctrl, curses, resize, text_width


def layout(tree, selected=None, focus=None):
    return mindmap.layout(tree, selected, focus, lambda n: n.text, text_width)


class LayoutTest(unittest.TestCase):
    def test_empty(self):
        d = layout(Tree())
        self.assertEqual((d.width, d.height, d.entries), (0,0,()))

    def test_forest_fold_focus_and_selected_path(self):
        tree = textfile.loads('A\n\tB\n\t\tC\nD\n')
        a, b, c, d = list(tree.walk())
        self.assertEqual([e.node for e in layout(tree).entries], [a,d])
        self.assertEqual([e.node for e in layout(tree,c).entries], [a,b,c,d])
        self.assertEqual([e.node for e in layout(tree,c,b).entries], [b,c])
        self.assertFalse(a.expanded)

    def test_branches_do_not_overlap_at_same_depth(self):
        tree = textfile.loads('Root\n\tA\n\t\tAlpha\n\t\tBeta\n\tB\n\t\tGamma\n\t\tDelta\n')
        for n in tree.walk(): n.expanded=True
        d = layout(tree)
        coordinates = [(e.x, e.y) for e in d.entries]
        self.assertEqual(len(coordinates), len(set(coordinates)))
        self.assertEqual(d.entries[0].y, 3)
        for e in d.entries:
            self.assertLessEqual(e.x+e.width, d.width)
            self.assertLess(e.y,d.height)
        cells = mindmap.connector_cells(d.segments, 0,0,d.width,d.height)
        self.assertIn('+', cells.values())
        for e in d.entries:
            self.assertTrue(all((e.y,x) not in cells for x in range(e.x,e.x+e.width)))

    def test_deep_layout_is_iterative(self):
        tree = Tree([Node('Root', expanded=True)])
        n = tree.root.children[0]
        for i in range(1100):
            n = n.append(Node('x',expanded=True))
        d = layout(tree,n)
        self.assertEqual(len(d.entries),1101)
        self.assertLessEqual(len(mindmap.connector_cells(d.segments,0,0,30,3)),90)

    def test_viewport(self):
        self.assertEqual(mindmap.viewport(0,40,5,20,100),25)
        self.assertEqual(mindmap.viewport(25,1,5,20,100),1)
        self.assertEqual(mindmap.viewport(0,40,30,20,100),40)


class MindmapUITest(unittest.TestCase):
    def test_map_navigation_and_return(self):
        source='Root\n\tA\n\tB\n'
        app, screen=run(source,[curses.KEY_F7,curses.KEY_RIGHT,curses.KEY_DOWN,ESC,QUIT])
        self.assertEqual(app.cursor.text,'B')
        self.assertFalse(app.dirty)
        self.assertEqual(textfile.dumps(app.tree),source)
        self.assertIn('MIND MAP',screen.frames[1][0])
        self.assertTrue(any('-' in row for row in screen.frames[1]))

    def test_edit_same_node_in_map(self):
        app,_=run('Root\n\tChild\n',[curses.KEY_F7,curses.KEY_RIGHT,'\n','!', '\n',ESC,QUIT,DISCARD])
        self.assertEqual(textfile.dumps(app.tree),'Root\n\tChild!\n')

    def test_focus_add_child_and_expand(self):
        app,_=run('Root\n\tChild\nOther\n',[curses.KEY_F7,curses.KEY_RIGHT,'f',ctrl('N'),*'New','\n','u','a','*',ESC,QUIT,DISCARD])
        self.assertEqual(textfile.dumps(app.tree),'Root\n\tChild\n\t\tNew\nOther\n')

    def test_tiny_and_ascii_screen(self):
        app,_=run('Root\n\t汉字 $\\alpha$ [[Root]]\n',[curses.KEY_F7,curses.KEY_RIGHT,resize(2,3),resize(7,12),'f',ESC,QUIT],encoding='ascii')
        self.assertIn('汉字',app.cursor.text)

    def test_follow_link_from_map(self):
        app,_=run('Root\n\t[[#e]]\nEnergy ^e\n',[curses.KEY_F7,curses.KEY_RIGHT,ctrl('L'),QUIT])
        self.assertEqual(app.cursor.text,'Energy ^e')

    def test_empty_map(self):
        app,_=run('',[curses.KEY_F7,QUIT])
        self.assertIsNone(app.cursor)
