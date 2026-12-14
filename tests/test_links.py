"""Wiki link parsing, indexing, editing and cross-file navigation."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pines import links, textfile
from pines.model import Node
from tests.test_ui import run, QUIT, DISCARD, ESC, ctrl, curses, FakeScreen, App, resize


class LinksTest(unittest.TestCase):
    def test_explicit_links_and_aliases(self):
        found = links.find_links(r'hello [[A]] then [[#id|label]]; \[[escaped]] $x_{[[math]]}$')
        self.assertEqual([(x.target, x.label) for x in found], [('A', 'A'), ('#id', 'label')])
        self.assertEqual(links.display_text('see [[A|the thing]] ^ref'), 'see the thing')

    def test_invalid_and_empty_links(self):
        self.assertEqual(links.find_links('[[]] [[   ]] [[A| ]] [[incomplete'), [])
        self.assertEqual(links.split_anchor('x ^2'), ('x ^2', None))
        self.assertEqual(links.split_anchor('x^n'), ('x^n', None))
        self.assertEqual(links.split_anchor('$x ^n$'), ('$x ^n$', None))
        self.assertEqual(links.split_anchor('Alpha ^ref-2 '), ('Alpha', 'ref-2'))

    def test_lookup_and_folded_backlinks(self):
        tree = textfile.loads('Physics\n\tEnergy ^energy\n\tSee [[#energy]]\nOther\n\tEnergy\n\tSee [[Energy]]\n\t[[Physics:Energy]]\n')
        idx = links.LinkIndex(tree)
        energy = idx.resolve('#ENERGY')[0]
        self.assertEqual(idx.resolve('Physics:Energy'), [energy])
        self.assertEqual(len(idx.resolve('Energy')), 2)
        self.assertEqual([x.text for x in idx.backlinks(energy)], ['See [[#energy]]', '[[Physics:Energy]]'])
        energy.text = 'Hamiltonian ^energy'
        self.assertEqual(links.LinkIndex(tree).resolve('#energy'), [energy])
        tree.outdent(energy)
        self.assertEqual(links.LinkIndex(tree).resolve('#energy'), [energy])

    def test_target_kinds(self):
        self.assertEqual(links.parse_target('Physics:Energy').kind, 'path')
        self.assertEqual(links.parse_target('https://arxiv.org/abs/123').kind, 'external')
        self.assertEqual(links.parse_target('other.txt#energy'), links.Target('file','other.txt','energy'))
        self.assertEqual(links.parse_target('/etc/passwd').kind, 'invalid')
        self.assertEqual(links.parse_target('/tmp/private.txt').kind, 'invalid')
        self.assertEqual(links.parse_target('#bad space').kind, 'invalid')

    def test_paste_remaps_anchors_and_internal_links(self):
        tree = textfile.loads('A ^a\n\tB ^b\n\t[[#b|B]] [[#a]] [[Elsewhere]]\n')
        clone = tree.root.children[0].clone()
        links.prepare_paste(clone, tree)
        tree.root.append(clone)
        self.assertEqual(clone.text, 'A ^a-2')
        self.assertEqual(clone.children[0].text, 'B ^b-2')
        self.assertEqual(clone.children[1].text, '[[#b-2|B]] [[#a-2]] [[Elsewhere]]')
        self.assertEqual(tree.root.children[0].children[1].text, '[[#b|B]] [[#a]] [[Elsewhere]]')
        self.assertEqual(len(links.LinkIndex(tree).resolve('#a')), 1)

    def test_generated_anchors_are_valid(self):
        for title in ('42', '汉字', '', 'A B', 'éclair', '^a'):
            anchor = links.fresh_anchor(title, set())
            self.assertEqual(links.parse_target('#'+anchor).kind, 'anchor')
        self.assertEqual(links.fresh_anchor('A B', {'a-b'}), 'a-b-2')

    def test_page_filenames_are_portable(self):
        self.assertEqual(links.page_filename('Carrier Lifetime'), 'carrier-lifetime.txt')
        self.assertEqual(links.page_filename('  Étude / Mass?  '), 'etude-mass.txt')
        self.assertEqual(links.page_filename('量子'), 'note.txt')

    def test_roundtrip_preserves_source(self):
        source = 'Energy ^energy\n\t[[#energy|Hamiltonian]] $E=mc^2$\n'
        self.assertEqual(textfile.dumps(textfile.loads(source)), source)


class LinkUITest(unittest.TestCase):
    def test_follow_anchor_and_history(self):
        source = 'See [[#e|operator]]\nPhysics\n\tEnergy ^e\n'
        app, screen = run(source, [ctrl('L'), ctrl('B'), ctrl('F'), QUIT])
        self.assertEqual(app.cursor.text, 'Energy ^e')
        self.assertFalse(app.dirty)
        self.assertIn('* See operator', screen.frames[0][0])
        self.assertIn('Energy', '\n'.join(screen.frames[1]))
        self.assertNotIn('^e', '\n'.join(screen.frames[1]))

    def test_multiple_matches_and_multiple_links(self):
        source = '[[Target]] [[Other]]\nA\n\tTarget\nB\n\tTarget\nOther\n'
        app, _ = run(source, [ctrl('L'), '\n', curses.KEY_DOWN, '\n', QUIT])
        self.assertEqual(app.cursor.parent.text, 'B')

    def test_unresolved_title_requires_confirmation(self):
        app, _ = run('[[New idea]]\n', [ctrl('L'), 'n', QUIT])
        self.assertEqual(len(app.tree.root.children), 1)
        app, _ = run('[[New idea]]\n', [ctrl('L'), 'y', QUIT, DISCARD])
        self.assertEqual(app.cursor.text, 'New idea')
        self.assertTrue(app.dirty)

    def test_unresolved_title_creates_bullet_with_b(self):
        app, _ = run('[[New idea]]\n', [ctrl('L'), 'b', QUIT, DISCARD])
        self.assertEqual(textfile.dumps(app.tree), '[[New idea]]\nNew idea\n')
        self.assertEqual(links.LinkIndex(app.tree).resolve('New idea'), [app.cursor])

    def test_missing_path_creates_nested_bullet(self):
        source = 'Physics\n\tEnergy\n[[Physics:Detector:Charge]]\n'
        app, _ = run(source, [curses.KEY_END, ctrl('L'), 'b', QUIT, DISCARD])
        self.assertEqual(app.cursor.text, 'Charge')
        self.assertEqual(links.node_path(app.cursor), ('Physics', 'Detector', 'Charge'))
        self.assertEqual(textfile.dumps(app.tree),
                         'Physics\n\tEnergy\n\tDetector\n\t\tCharge\n[[Physics:Detector:Charge]]\n')

    def test_path_creation_refuses_ambiguous_parent(self):
        app, screen = run('Physics\nPhysics\n[[Physics:Charge]]\n',
                     [curses.KEY_END, ctrl('L'), 'b', QUIT])
        self.assertEqual(len(app.tree.root.children), 3)
        self.assertIn('Ambiguous parent', '\n'.join('\n'.join(frame) for frame in screen.frames))

    def test_missing_anchor_creates_stable_bullet(self):
        app, _ = run('See [[#hamiltonian|Hamiltonian]]\n', [ctrl('L'), 'b', QUIT, DISCARD])
        self.assertEqual(app.cursor.text, 'Hamiltonian ^hamiltonian')
        self.assertEqual(links.LinkIndex(app.tree).resolve('#hamiltonian'), [app.cursor])

    def test_duplicate_anchor_refused(self):
        app, screen = run('[[#a]]\nA ^a\nB ^a\n', [ctrl('L'), QUIT])
        self.assertEqual(app.cursor.text, '[[#a]]')
        self.assertIn('Duplicate anchor', screen.frames[1][-2])

    def test_anchor_copy_and_paste_into_editor(self):
        app, _ = run('Energy\nSee \n', [curses.KEY_F9, curses.KEY_DOWN, '\n', ctrl('V'), '\n', ctrl('L'), QUIT, DISCARD])
        self.assertEqual(app.cursor.text, 'Energy ^energy')
        self.assertEqual(textfile.dumps(app.tree), 'Energy ^energy\nSee [[#energy]]\n')

    def test_backlinks_navigation(self):
        app, _ = run('Energy ^e\nHidden\n\tSee [[#e]]\n', [curses.KEY_F8, '\n', QUIT])
        self.assertEqual(app.cursor.text, 'See [[#e]]')
        self.assertFalse(app.dirty)

    def test_link_inside_math_not_clickable(self):
        app, _ = run('$x_{[[A]]}$\nA\n', [ctrl('L'), QUIT])
        self.assertEqual(app.cursor.text, '$x_{[[A]]}$')

    def test_external_link_copies_url_no_execution(self):
        app, _ = run('[[https://example.org|Example]]\n', [ctrl('L'), QUIT])
        self.assertEqual(app.clipboard_text, 'https://example.org')
        self.assertFalse(app.dirty)

    def test_resize_link_picker(self):
        app, _ = run('[[A]] [[B]]\nA\nB\n', [ctrl('L'), resize(2, 8), curses.KEY_DOWN, resize(10,30), '\n', QUIT])
        self.assertEqual(app.cursor.text, 'B')

    def test_paste_anchors_through_ui(self):
        app, _ = run('A ^a\n\t[[#a]]\n', ['y','p',QUIT,DISCARD])
        self.assertEqual(app.cursor.text, 'A ^a-2')
        self.assertEqual(app.cursor.children[0].text,'[[#a-2]]')


class CrossFileTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.a = Path(self.folder.name) / 'a.txt'
        self.b = Path(self.folder.name) / 'b.txt'
        self.source = 'See [[b.txt#target]]\n'
        self.a.write_text(self.source)
        self.b.write_text('Physics\n\tTarget ^target\n')

    def test_follow_and_back_across_files(self):
        app, _ = run(self.source, [ctrl('L'), ctrl('B'), ctrl('F'), QUIT], path=str(self.a))
        self.assertEqual(app.cursor.text, 'Target ^target')
        self.assertEqual(app.path, str(self.b))
        self.assertEqual(self.a.read_text(), self.source)

    def test_switch_automatically_saves_unsaved_notes(self):
        app, _ = run(self.source, [ctrl('T'), ctrl('L'), QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.b))
        self.assertFalse(app.dirty)
        self.assertEqual(self.a.read_text(), '[ ] ' + self.source)

    def test_confirm_switch_saves_and_cross_file_backlinks(self):
        app, _ = run(self.source, [ctrl('T'), ctrl('L'), curses.KEY_F8, '\n', QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a))
        self.assertEqual(self.a.read_text(), '[ ] '+self.source)
        self.assertFalse(app.dirty)

    def test_missing_file_not_created(self):
        app, _ = run('[[missing.txt]]\n', [ctrl('L'), 'n', QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a))
        self.assertFalse((self.a.parent/'missing.txt').exists())

    def test_create_page_from_title_rewrites_and_persists_link(self):
        self.a.write_text('See [[Carrier Lifetime]]\n')
        app, _ = run('See [[Carrier Lifetime]]\n', [ctrl('L'), 'p', QUIT], path=str(self.a))
        page = self.a.parent/'carrier-lifetime.txt'
        self.assertTrue(page.exists())
        self.assertEqual(app.path, str(page))
        self.assertEqual(app.cursor.text, 'Carrier Lifetime ^carrier-lifetime')
        self.assertEqual(self.a.read_text(), 'See [[carrier-lifetime.txt#carrier-lifetime|Carrier Lifetime]]\n')
        self.assertEqual(page.read_text(), 'Carrier Lifetime ^carrier-lifetime\n')
        # F8 backlinks work for automatically created cross-file pages.
        app.back_history.clear()
        app.screen.keys.extend([curses.KEY_F8, '\n'])
        app.backlinks_view()
        self.assertEqual(app.path, str(self.a))
        self.assertEqual(app.cursor.text, 'See [[carrier-lifetime.txt#carrier-lifetime|Carrier Lifetime]]')

    def test_created_page_supports_back_navigation(self):
        self.a.write_text('[[Quantum Mechanics]]\n')
        app, _ = run('[[Quantum Mechanics]]\n', [ctrl('L'), 'p', ctrl('B'), QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a))
        self.assertTrue((self.a.parent/'quantum-mechanics.txt').exists())

    def test_existing_slug_is_not_overwritten(self):
        existing = self.a.parent/'carrier-lifetime.txt'
        existing.write_text('Old data\n')
        self.a.write_text('[[Carrier Lifetime]]\n')
        app, _ = run('[[Carrier Lifetime]]\n', [ctrl('L'), 'p', QUIT], path=str(self.a))
        self.assertEqual(existing.read_text(), 'Old data\n')
        self.assertEqual(app.path, str(self.a.parent/'carrier-lifetime-2.txt'))
        self.assertIn('carrier-lifetime-2.txt', self.a.read_text())

    def test_new_page_only_rewrites_selected_link(self):
        source = '[[Physics]] and [[Detector]]\n'
        self.a.write_text(source)
        app, _ = run(source, [ctrl('L'), curses.KEY_DOWN, '\n', 'p', QUIT], path=str(self.a))
        self.assertEqual(app.cursor.text, 'Detector ^detector')
        self.assertEqual(self.a.read_text(), '[[Physics]] and [[detector.txt#detector|Detector]]\n')

    def test_explicit_missing_file_can_be_created(self):
        self.a.write_text('[[missing.txt]]\n')
        app, _ = run('[[missing.txt]]\n', [ctrl('L'), 'y', QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a.parent/'missing.txt'))
        self.assertEqual(app.cursor.text, 'missing')
        self.assertEqual(self.a.read_text(), '[[missing.txt]]\n')

    def test_explicit_file_with_anchor_created(self):
        self.a.write_text('[[missing.txt#concept]]\n')
        app, _ = run('[[missing.txt#concept]]\n', [ctrl('L'), 'y', QUIT], path=str(self.a))
        self.assertEqual(app.cursor.text, 'missing ^concept')
        self.assertEqual((self.a.parent/'missing.txt').read_text(), 'missing ^concept\n')

    def test_missing_anchor_in_existing_file_can_be_created(self):
        self.a.write_text('See [[b.txt#missing|New concept]]\n')
        app, _ = run('See [[b.txt#missing|New concept]]\n',
                     [ctrl('L'), 'y', QUIT, DISCARD], path=str(self.a))
        self.assertEqual(app.cursor.text, 'New concept ^missing')
        self.assertTrue(app.dirty)
        self.assertEqual(app.path, str(self.b))

    def test_cancel_page_creation_keeps_disk_unchanged(self):
        self.a.write_text('[[New idea]]\n')
        app, _ = run('[[New idea]]\n', [ctrl('L'), ESC, QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a))
        self.assertEqual(self.a.read_text(), '[[New idea]]\n')
        self.assertFalse((self.a.parent/'new-idea.txt').exists())

    def test_dirty_note_auto_saved_before_page_creation(self):
        self.a.write_text('[[New idea]]\n')
        app, _ = run('[[New idea]]\n', [ctrl('T'), ctrl('L'), 'p', QUIT], path=str(self.a))
        self.assertEqual(self.a.read_text(), '[ ] [[new-idea.txt#new-idea|New idea]]\n')
        self.assertTrue((self.a.parent/'new-idea.txt').exists())

    def test_new_page_cannot_escape_notebook_directory(self):
        self.a.write_text('[[../outside.txt]]\n')
        app, screen = run('[[../outside.txt]]\n', [ctrl('L'), 'y', QUIT], path=str(self.a))
        self.assertIn('Cannot create a page outside', '\n'.join('\n'.join(frame) for frame in screen.frames))
        self.assertFalse((self.a.parent.parent/'outside.txt').exists())

    def test_explicit_child_path_may_be_created_inside_notebook(self):
        (self.a.parent/'child').mkdir()
        self.a.write_text('[[child/new.txt]]\n')
        app, _ = run('[[child/new.txt]]\n', [ctrl('L'), 'y', QUIT], path=str(self.a))
        self.assertEqual(app.path, str(self.a.parent/'child'/'new.txt'))
        self.assertEqual(self.a.read_text(), '[[child/new.txt]]\n')

    def test_page_creation_aborts_if_source_has_changed_on_disk(self):
        self.a.write_text('[[Original idea]]\n')
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        self.a.write_text('Changed by another editor\n')
        source = links.find_links(app.cursor.text)[0]
        app.create_link_page(source, links.parse_target(source.target))
        self.assertIn('changed on disk', app.message)
        self.assertFalse((self.a.parent/'original-idea.txt').exists())
        self.assertEqual(self.a.read_text(), 'Changed by another editor\n')

    def test_failed_source_save_rolls_back_created_page_and_link(self):
        self.a.write_text('[[Temporary concept]]\n')
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        source = links.find_links(app.cursor.text)[0]
        with mock.patch.object(app, 'save', return_value=False):
            app.create_link_page(source, links.parse_target(source.target))
        self.assertFalse((self.a.parent/'temporary-concept.txt').exists())
        self.assertEqual(app.cursor.text, '[[Temporary concept]]')
        self.assertEqual(self.a.read_text(), '[[Temporary concept]]\n')

    def test_external_change_does_not_get_overwritten(self):
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        self.a.write_text('Changed externally\n')
        app.cursor.text = 'unsaved'
        app.dirty = True
        self.assertFalse(app.save())
        self.assertEqual(self.a.read_text(), 'Changed externally\n')
        recovery = list(self.a.parent.glob('a.recovery-*.txt'))
        self.assertEqual(len(recovery), 1)
        self.assertEqual(recovery[0].read_text(), 'unsaved\n')
        self.assertTrue(app.dirty)

    def test_cached_file_changed_on_disk_is_not_reopened(self):
        app = App(FakeScreen([]), textfile.load(self.a), str(self.a))
        app.follow_link()
        self.assertEqual(app.path, str(self.b))
        self.a.write_text('Changed externally\n')
        app.link_back()
        self.assertEqual(app.path, str(self.b))
        self.assertIn('changed on disk', app.message)
