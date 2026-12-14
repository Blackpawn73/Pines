"""Pines v0.4.6: @tag/wiki-link autocomplete and saved notebook searches."""

import curses
import json
import tempfile
import unittest
from pathlib import Path

from pines.completion import CompletionIndex, context_at
from pines.model import Status
from pines.saved_searches import SavedSearches, SavedSearchError, FILE_NAME
from pines.search import SearchIndex, parse_query
from pines.tags import find_tag_mentions
from pines.textfile import dumps, loads
from pines.ui import ctrl
from tests.test_ui import DISCARD, ESC, QUIT, run


class CompletionLogicTests(unittest.TestCase):
    def setUp(self):
        self.pages = {
            '/work/a.txt': loads('Work @ASTR\n\tPhoton detectors ^photon\n\tTutorials @TUT\n'),
            '/work/b.txt': loads('Quantum mechanics\n\tHamiltonian ^hamiltonian\n\tEigenvalues\n')
        }
        self.index = CompletionIndex(self.pages, '/work/a.txt')

    def test_tag_after_whitespace(self):
        self.assertEqual(context_at('Reading @tu', 11).kind, 'tag')
        self.assertEqual(self.index.suggest(context_at('Reading @tu', 11))[0].replacement, '@TUT')

    def test_preserves_tag_spelling(self):
        result = self.index.suggest(context_at('Task @as', len('Task @as')))
        self.assertEqual(result[0].replacement, '@ASTR')

    def test_empty_tag_prefix_offers_all_tags(self):
        result = self.index.suggest(context_at('Note @', len('Note @')))
        self.assertEqual([s.replacement for s in result], ['@ASTR', '@TUT'])

    def test_no_completion_in_email_math_link_or_escaped(self):
        for source in ('me@example', r'\@AS', r'$E_@TUT$', '[[person@TUT]]'):
            with self.subTest(source=source):
                self.assertIsNone(context_at(source, len(source)))

    def test_link_context_and_portable_anchor(self):
        ctx = context_at('See [[Ham', len('See [[Ham'))
        self.assertEqual(ctx.kind, 'link')
        self.assertEqual(self.index.suggest(ctx)[0].replacement,
                         '[[b.txt#hamiltonian|Hamiltonian]]')

    def test_local_anchor(self):
        result = self.index.suggest(context_at('See [[photo', len('See [[photo')))
        self.assertEqual(result[0].replacement, '[[#photon|Photon detectors]]')

    def test_unique_unanchored_nested_link(self):
        result = self.index.suggest(context_at('See [[Eigen', len('See [[Eigen')))
        self.assertEqual(result[0].replacement, '[[Eigenvalues]]')

    def test_explicit_other_page_link(self):
        result = self.index.suggest(context_at('See [[b.txt', len('See [[b.txt')))
        self.assertIn('[[b.txt]]', [s.replacement for s in result])

    def test_ambiguous_titles_get_distinct_local_paths(self):
        page = loads('A\n\tX\nB\n\tX\n')
        idx = CompletionIndex({'a.txt': page}, 'a.txt')
        result = idx.suggest(context_at('[[X', len('[[X')))
        self.assertEqual({s.replacement for s in result}, {'[[A:X]]', '[[B:X]]'})

    def test_replaces_existing_close_brackets(self):
        self.assertEqual(context_at('[[Ham]]', 5).end, 7)

    def test_link_completion_does_not_change_source(self):
        before = {key: dumps(tree) for key, tree in self.pages.items()}
        self.index.suggest(context_at('[[Ham', 5))
        self.assertEqual({key: dumps(tree) for key, tree in self.pages.items()}, before)

    def test_title_that_looks_like_filename_requires_anchor(self):
        page = loads('Notes\n\tbroken.txt\n')
        index = CompletionIndex({'book.txt': page}, 'book.txt')
        choices = index.suggest(context_at('[[broken', len('[[broken')))
        self.assertEqual(choices, [])

    def test_title_with_colon_does_not_create_invalid_path(self):
        page = loads('Physics: Applications\n\tDetector\n')
        index = CompletionIndex({'book.txt': page}, 'book.txt')
        choices = index.suggest(context_at('[[Physics', len('[[Physics')))
        self.assertNotIn('[[Physics: Applications]]', [c.replacement for c in choices])

    def test_link_text_without_anchor_does_not_become_wrong_target(self):
        page = loads('See [[Hamiltonian]]\n')
        index = CompletionIndex({'book.txt': page}, 'book.txt')
        choices = index.suggest(context_at('[[See', len('[[See')))
        self.assertEqual(choices, [])

    def test_tag_completion_not_offered_inside_existing_complete_link(self):
        source = '[[Page|@Research]]'
        self.assertIsNone(context_at(source, source.index('@Research') + 4))

    def test_tag_mentions_ignore_escaped_invalid_tags(self):
        self.assertEqual(find_tag_mentions(r'@ASTR \@ASTR $x_@noise$ [[@other]]'),
                         [(0, 5, 'ASTR')])


class SavedSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_explicit_save_roundtrip_utf8(self):
        store = SavedSearches(self.folder)
        self.assertFalse(store.path.exists())
        store.update('Urgent research', '@TUT is:open priority:urgent')
        self.assertTrue(store.path.exists())
        loaded = SavedSearches(self.folder)
        self.assertEqual(loaded.entries['Urgent research'], '@TUT is:open priority:urgent')
        self.assertEqual(json.loads(store.path.read_text())['version'], 1)

    def test_remove_is_persistent(self):
        store = SavedSearches(self.folder)
        store.update('A', 'alpha')
        store.update('A', None)
        self.assertEqual(SavedSearches(self.folder).entries, {})

    def test_name_and_query_validation(self):
        store = SavedSearches(self.folder)
        for name, query in [('', 'abc'), ('x', ''), ('too\nlong', 'abc'), ('x', 'x' * 501)]:
            with self.subTest(name=name):
                with self.assertRaises(SavedSearchError):
                    store.update(name, query)
        self.assertFalse(store.path.exists())

    def test_does_not_overwrite_external_edits(self):
        first = SavedSearches(self.folder)
        second = SavedSearches(self.folder)
        first.update('First', 'original')
        with self.assertRaises(SavedSearchError):
            second.update('Second', 'external')
        self.assertEqual(SavedSearches(self.folder).entries, {'First': 'original'})

    def test_invalid_json_is_not_replaced(self):
        path = self.folder / FILE_NAME
        path.write_text('{broken json', encoding='utf-8')
        with self.assertRaises(SavedSearchError):
            SavedSearches(self.folder)
        self.assertEqual(path.read_text(encoding='utf-8'), '{broken json')

    def test_rejects_symlink_for_read(self):
        target = self.folder / 'target'
        target.write_text('data')
        (self.folder / FILE_NAME).symlink_to(target)
        with self.assertRaises(SavedSearchError):
            SavedSearches(self.folder)
        self.assertEqual(target.read_text(), 'data')


class TaskSearchOperatorTests(unittest.TestCase):
    def setUp(self):
        tree = loads('Research @research\n\t[ ] Fix model #urgent\n'
                     '\t[x] Finish manuscript #urgent\n\t[ ] Book flights #low\nOther\n\t[ ] Fix door #urgent\n')
        self.index = SearchIndex({'book.txt': tree}, 'book.txt')

    def test_open_urgent_research_tasks(self):
        hits, count = self.index.find('is:open priority:urgent @research')
        self.assertEqual((count, [hit.text for hit in hits]), (1, ['Fix model #urgent']))

    def test_done_tasks_and_status_only_queries(self):
        hits, total = self.index.find('is:done')
        self.assertEqual((total, [h.status for h in hits]), (1, [Status.DONE]))

    def test_unknown_operators_remain_literals(self):
        self.assertEqual(parse_query('priority:very-high').terms, ('priority:very-high',))
        self.assertEqual(parse_query('is:other').terms, ('is:other',))


class InteractiveAutocompleteTests(unittest.TestCase):
    def test_tag_completion_with_tab(self):
        keys = [curses.KEY_DOWN, '\n', *' @as', '\t', '\n', QUIT, DISCARD]
        app, screen = run('Project @ASTR\nTask\n', keys)
        self.assertEqual(app.tree.root.children[1].text, 'Task @ASTR')
        self.assertTrue(any('@ASTR' in ''.join(f) for f in screen.frames))

    def test_choose_second_tag_with_down(self):
        keys = [curses.KEY_DOWN, curses.KEY_DOWN, '\n', *' @', curses.KEY_DOWN,
                '\t', '\n', QUIT, DISCARD]
        app, _ = run('First @ASTR\nSecond @TUT\nTask\n', keys)
        self.assertEqual(app.tree.root.children[2].text, 'Task @TUT')

    def test_escape_dismisses_suggestion_then_cancels_edit(self):
        keys = ['\n', *' @as', ESC, ESC, QUIT]
        app, _ = run('Project @ASTR\n', keys)
        self.assertEqual(dumps(app.tree), 'Project @ASTR\n')
        self.assertFalse(app.dirty)

    def test_enter_does_not_accept_completion(self):
        app, _ = run('Project @ASTR\n', ['\n', *' @a', '\n', QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'Project @ASTR @a\n')

    def test_inline_undo_of_completion(self):
        keys = ['\n', *' @a', '\t', ctrl('Z'), '\n', QUIT, DISCARD]
        app, _ = run('Project @ASTR\n', keys)
        self.assertEqual(dumps(app.tree), 'Project @ASTR @a\n')

    def test_link_completion_across_files(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / 'a.txt'
            b = Path(folder) / 'b.txt'
            a.write_text('See\n', encoding='utf-8')
            b.write_text('Hamiltonian ^hamiltonian\n', encoding='utf-8')
            keys = ['\n', *' [[Ham', '\t', '\n', QUIT, DISCARD]
            app, screen = run(a.read_text(), keys, path=str(a))
            self.assertEqual(app.tree.root.children[0].text,
                             'See [[b.txt#hamiltonian|Hamiltonian]]')
            self.assertEqual(b.read_text(), 'Hamiltonian ^hamiltonian\n')
            self.assertTrue(any('Hamiltonian' in ''.join(f) for f in screen.frames))

    def test_no_completion_when_no_trigger(self):
        app, _ = run('a\n', ['\n', *' bc', '\t', '\n', QUIT, DISCARD])
        self.assertEqual(dumps(app.tree), 'a bc\n')

    def test_tiny_terminal_does_not_crash(self):
        app, _ = run('Research @ASTR\n', ['\n', *' @AS', '\t', '\n', QUIT, DISCARD],
                     height=4, width=17)
        self.assertEqual(app.tree.root.children[0].text, 'Research @ASTR @ASTR')


class SavedSearchUITests(unittest.TestCase):
    def test_save_and_open_named_search(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'a.txt'
            source = 'Research @research\n\t[ ] Fix optics #urgent\n\t[x] Done optics #urgent\n'
            page.write_text(source, encoding='utf-8')
            query = 'is:open priority:urgent @research'
            keys = ['/', *query, ctrl('S'), *'Urgent research', '\n', ESC,
                    'S', '\n', '\n', QUIT]
            app, screen = run(source, keys, path=str(page))
            self.assertEqual(page.read_text(), source)
            self.assertEqual(app.cursor.text, 'Fix optics #urgent')
            self.assertEqual(SavedSearches(Path(folder)).entries['Urgent research'], query)
            self.assertTrue(any('SAVED SEARCHES' in '\n'.join(f) for f in screen.frames))

    def test_saved_search_picker_f12_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'a.txt'
            page.write_text('Read quantum mechanics\n', encoding='utf-8')
            SavedSearches(Path(folder)).update('Quantum', 'quantum')
            app, _ = run('Read quantum mechanics\n', [curses.KEY_F12, '\n', '\n', QUIT], path=str(page))
            self.assertEqual(app.cursor.text, 'Read quantum mechanics')

    def test_delete_saved_search_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'a.txt'
            page.write_text('Hello\n')
            SavedSearches(Path(folder)).update('Old', 'Hello')
            app, _ = run('Hello\n', ['S', 'd', 'n', ESC, 'S', 'd', 'y', QUIT], path=str(page))
            self.assertEqual(SavedSearches(Path(folder)).entries, {})
            self.assertFalse(app.dirty)

    def test_browsing_search_does_not_create_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'a.txt'
            app, _ = run('Note\n', ['/', *'Note', ESC, QUIT], path=str(page))
            self.assertFalse((Path(folder) / FILE_NAME).exists())

    def test_cannot_save_empty_query(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'a.txt'
            app, _ = run('Note\n', ['/', ctrl('S'), ESC, QUIT], path=str(page))
            self.assertFalse((Path(folder) / FILE_NAME).exists())


if __name__ == '__main__':
    unittest.main()
