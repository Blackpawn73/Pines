"""The terminal interface: an outline view plus a one-line text editor.

Tines sends every key through a binding table read from ~/.tinesrc and a
small command language (ui_binding.c, libcli). Pines keeps the table and
drops the language: KEYS maps keys straight to App methods, and the help
screen is generated from the same table.
"""

from __future__ import annotations

import contextlib
import curses
import functools
import locale
import os
import sys
import tempfile
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Union

from . import __version__, mathrender, textfile, links, mindmap, orphans, completion
from .saved_searches import SavedSearches, SavedSearchError
from .search import SearchIndex
from .actions import (PRIORITIES, UNTAGGED, collect_actions,
                      collect_notebook_actions, priority_of)
from .model import Node, Status, Tree
from .history import History, capture, difference
from .themes import THEMES, ThemeEngine, settings_path

Key = Union[str, int]  # what get_wch() returns: a character or a curses.KEY_* code

INDENT = 4  # columns per level (Tines: display_format "i4")
MIN_TEXT = 20  # deep rows stop indenting where fewer columns would be left
SCROLL_MARGIN = 5  # rows kept between the cursor and the window edge (Tines: KEEPLINES)
BOXES = {Status.NONE: "", Status.TODO: "[ ] ", Status.DONE: "[X] "}
MONTHS = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_timestamp(moment: datetime) -> str:
    """Human-readable local date/time with ISO-8601 week numbering.

    Use a fixed English month abbreviation independently of the host locale;
    Python's ISO week follows Monday-to-Sunday boundaries at year changes.
    """
    return (f"{moment.day}-{MONTHS[moment.month]}-{moment.year} "
            f"{moment.hour:02d}:{moment.minute:02d} (wk.{moment.isocalendar().week:02d})")


def file_stamp(path: str) -> tuple | None:
    """Best-effort detection of external changes, including file replacement."""
    try:
        stat = os.stat(path)
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


def ctrl(letter: str) -> str:
    """The character that Ctrl+`letter` sends."""
    return chr(ord(letter.upper()) - 64)


ENTER = ("\n", "\r", curses.KEY_ENTER)
ESC = "\x1b"
CTRL_ENTER = "<CTRL_ENTER>"  # recognized only when the terminal distinguishes it from Enter
CTRL_ENTER_SEQUENCES = frozenset(("[13;5u", "[27;5;13~", "[13;5~"))
# Private negative codes cannot collide with curses keys or be inserted as text.
CTRL_UP, CTRL_DOWN = -1001, -1002
MODIFIED_KEY_SEQUENCES = {sequence: CTRL_ENTER for sequence in CTRL_ENTER_SEQUENCES}
MODIFIED_KEY_SEQUENCES.update({"[1;5A": CTRL_UP, "[1;5B": CTRL_DOWN})
# ncurses may decode xterm's extended keys itself, depending on TERM.
MODIFIED_KEY_NAMES = {b"kUP5": CTRL_UP, b"kDN5": CTRL_DOWN,
                      b"CTL_UP": CTRL_UP, b"CTL_DOWN": CTRL_DOWN}

# (keys as the help screen shows them, what they do, {key: App method})
KEYS = [
    ("Up Down", "previous / next row", {curses.KEY_UP: "up", curses.KEY_DOWN: "down"}),
    ("^Up k", "move bullet and subtree up among siblings", {CTRL_UP: "move_up", "k": "move_up"}),
    ("^Down j", "move bullet and subtree down among siblings", {CTRL_DOWN: "move_down", "j": "move_down"}),
    ("Left Right", "parent / first child (on a leaf: add a child)",
     {curses.KEY_LEFT: "to_parent", curses.KEY_RIGHT: "to_child"}),
    ("PgUp PgDn", "page up / down", {curses.KEY_PPAGE: "page_up", curses.KEY_NPAGE: "page_down"}),
    ("Home End", "first / last row", {curses.KEY_HOME: "first", curses.KEY_END: "last"}),
    ("Enter", "edit the text", {key: "edit" for key in ENTER}),
    ("Ins o ^O ^Enter", "add a node below", {
        curses.KEY_IC: "add_sibling", "o": "add_sibling", ctrl("O"): "add_sibling",
        CTRL_ENTER: "add_sibling"}),
    ("^N", "add a child", {ctrl("N"): "add_child"}),
    ("Del", "delete the node and everything under it", {curses.KEY_DC: "delete"}),
    ("Tab >", "indent: move under the node above", {"\t": "indent", ">": "indent"}),
    ("S-Tab <", "outdent: move out of the parent", {curses.KEY_BTAB: "outdent", "<": "outdent"}),
    ("+ -", "expand / collapse", {"+": "expand", "-": "collapse"}),
    ("^T", "add / remove a checkbox", {ctrl("T"): "toggle_todo"}),
    ("^D", "tick / untick the checkbox", {ctrl("D"): "toggle_done"}),
    ("^C y", "copy the selected bullet and all its children", {ctrl("C"): "copy", "y": "copy"}),
    ("^V p", "paste a fresh copy as the next sibling", {ctrl("V"): "paste", "p": "paste"}),
    ("^Z", "undo the last edit (including a notebook task)", {ctrl("Z"): "undo"}),
    ("^Y", "redo the last undone edit", {ctrl("Y"): "redo"}),
    ("^S F2", "save", {ctrl("S"): "save", curses.KEY_F2: "save"}),
    ("F3", "show open action items from all notebook pages", {curses.KEY_F3: "actions_view"}),
    ("/ ^P", "live search across notebook pages (text, phrases, @tags)",
     {"/": "search_view", ctrl("P"): "search_view"}),
    ("t @", "browse all @tags; Enter filters notebook search", {"t": "tags_view", "@": "tags_view"}),
    ("F12 S", "open, remove or manage named notebook searches",
     {curses.KEY_F12: "saved_searches_view", "S": "saved_searches_view"}),
    ("F11 O", "review unreferenced title-only pages (move to trash)",
     {curses.KEY_F11: "orphan_review", "O": "orphan_review"}),
    ("F4", "show $math$ rendered or as LaTeX source", {curses.KEY_F4: "toggle_math"}),
    ("F5", "switch compact / readable mathematical scripts", {curses.KEY_F5: "toggle_math_style"}),
    ("F6", "choose a colour theme", {curses.KEY_F6: "theme_picker"}),
    ("F7", "mind map of the outline", {curses.KEY_F7: "mindmap_view"}),
    ("^L", "follow wiki link (offer to create missing bullets/pages)", {ctrl("L"): "follow_link"}),
    ("^B ^F", "back / forward through links", {ctrl("B"): "link_back", ctrl("F"): "link_forward"}),
    ("F8", "show backlinks to this bullet", {curses.KEY_F8: "backlinks_view"}),
    ("F9", "create anchor and copy local [[#anchor]] link", {curses.KEY_F9: "anchor_link"}),
    ("F10 g", "copy portable [[file.txt#anchor|label]] link", {curses.KEY_F10: "portable_link", "g": "portable_link"}),
    ("^R", "repaint the terminal (also while editing or in dialogs)", {ctrl("R"): "request_redraw"}),
    ("^Q", "quit (offers to save changes)", {ctrl("Q"): "quit"}),
    ("F1 ?", "this help", {curses.KEY_F1: "help", "?": "help"}),
]
EDIT_HELP = [
    "Editing: Enter saves; Esc cancels; Left cancels a new empty child.",
    "Ctrl+Enter saves this bullet and begins its next sibling (only if terminal supports it).",
    "Press o to add a sibling; ^Z/^Y undo/redo committed edits in outline view.",
    "Left Right Home End move; Backspace Del delete; ^Z/^Y undo typing; ^D date.",
    "^T inserts date/time; ^C copies line; ^V pastes at caret.",
    "Type @ or [[ for live suggestions; ↑↓ select, Tab complete, Esc dismiss.",
    'Typing "[ ] " or "[x] " first gives the node a checkbox.',
    'Use @tag in node text; / searches all pages, t browses tags.',
]
NAV_HINT = "F1 help  / search  t tags  F4 {view}  S saved  F3 tasks  ^L link"
EDIT_HINT = "Edit: @ / [[ autocomplete (Tab)  Enter accept  Esc dismiss/cancel  ^Z undo  ^T time"
F4_VIEW = {True: "LaTeX", False: "math"}  # what F4 switches to, by App.math
F5_VIEW = {"compact": "readable", "readable": "compact"}


def run(tree: Tree, path: str) -> None:
    """Edit `tree` full screen until the user quits; saving writes to `path`."""
    os.environ.setdefault("ESCDELAY", "25")  # ms to wait after Esc (curses default: 1000)
    locale.setlocale(locale.LC_ALL, "")  # lets curses draw non-ASCII text
    curses.wrapper(_start, tree, path)


def _start(screen: curses.window, tree: Tree, path: str) -> None:
    # The windows-curses wheels use a wide-character PDCurses build with
    # UTF-8 support, but Python's window.encoding can still reflect the
    # legacy Windows locale (e.g. cp1252). Our renderer and put() consult
    # that property, so the legacy value would unnecessarily hide Unicode
    # math and replace other symbols. Do not override POSIX locales.
    if sys.platform == "win32":
        screen.encoding = "utf-8"
    curses.raw()  # ^C ^Q ^S ^Z arrive as keys, as in Tines
    with contextlib.suppress(curses.error):
        curses.use_default_colors()
    App(screen, tree, path, theme=ThemeEngine(screen, settings_path())).run()


def undoable(action: Callable) -> Callable:
    """Record one atomic document change; nested operations share one entry."""
    @functools.wraps(action)
    def recorded(self: App, *args, **kwargs):
        if self._undo_depth:
            return action(self, *args, **kwargs)
        key, before_cursor = self.document_key, self.cursor
        before = capture(self.tree)
        self._undo_depth += 1
        try:
            return action(self, *args, **kwargs)
        finally:
            self._undo_depth -= 1
            if self.document_key == key:
                self.history.record(difference(
                    key, before, capture(self.tree), before_cursor,
                    self.cursor, action.__name__.replace("_", " ")))

    return recorded


def needs_node(action: Callable[[App], None]) -> Callable[[App], None]:
    """Make an action do nothing while the outline is empty."""

    @functools.wraps(action)
    def guarded(self: App) -> None:
        if self.cursor is not None:
            action(self)

    return guarded


class App:
    """Editor state (outline, cursor, scroll position) and one method per action."""

    def __init__(self, screen: curses.window, tree: Tree, path: str,
                 bullet_attr: int = curses.A_NORMAL, theme: ThemeEngine | None = None) -> None:
        self.screen = screen
        # Windows/PDCurses may leave stale cells after Unicode output.
        # Keep efficient incremental updates on older POSIX machines.
        self._full_repaint = sys.platform == "win32"
        self._redraw_requested = False
        self.tree = tree
        self.path = path
        self.theme = theme if theme is not None else ThemeEngine(screen)
        self.bullet_attr = bullet_attr
        self.cursor: Node | None = tree.root.children[0] if tree.root.children else None
        self.top = 0  # index of the first visible row on screen
        self.page = 1  # rows per page; draw() sets it
        self.dirty = False  # unsaved changes?
        self.history = History(limit=100)
        self._undo_depth = 0
        self.saved_contents: dict[str, str] = {}  # last successfully saved text
        self.clipboard: Node | None = None  # detached snapshot of an outline subtree
        self.clipboard_text: str | None = None  # exact text, for single-line editing
        self.message = ""  # shown on the status line until the next key
        self.math = True  # show $...$ rendered (F4: as LaTeX source); view only
        self.math_style = self.theme.math_style  # default: full-size ^ / _ scripts
        # Session-only navigation; cross-file changes auto-save before switching.
        self.document_key = str(Path(path).resolve())
        self.notebook_dir = Path(self.document_key).parent
        self.documents = {self.document_key: (tree, path)}
        self.saved_contents[self.document_key] = textfile.dumps(tree)
        self.file_stamps = {self.document_key: file_stamp(self.document_key)}
        self.back_history: list[tuple[str, Node | None]] = []
        self.forward_history: list[tuple[str, Node | None]] = []
        self.running = True
        self.actions = {key: getattr(self, name) for *_, keys in KEYS for key, name in keys.items()}
        home = os.path.expanduser("~")
        self.title = "~" + path[len(home):] if path.startswith(home + os.sep) else path

    def run(self) -> None:
        while self.running:
            self.draw()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            self.message = ""
            action = self.actions.get(key)
            if action is None:
                self.message = "Unbound key; press F1 or ? for help."
            else:
                action()

    # -- moving ----------------------------------------------------------------

    def rows(self) -> list[Node]:
        return self.tree.visible(self.cursor)

    @needs_node
    def up(self) -> None:
        self.move(-1)

    @needs_node
    def down(self) -> None:
        self.move(1)

    @needs_node
    def page_up(self) -> None:
        self.move(-self.page)

    @needs_node
    def page_down(self) -> None:
        self.move(self.page)

    def move(self, rows: int) -> None:
        visible = self.rows()
        i = visible.index(self.cursor) + rows
        self.cursor = visible[max(0, min(i, len(visible) - 1))]

    @needs_node
    def first(self) -> None:
        self.cursor = self.rows()[0]

    @needs_node
    def last(self) -> None:
        self.cursor = self.rows()[-1]

    @needs_node
    def to_parent(self) -> None:
        if self.cursor.parent is not self.tree.root:
            self.cursor = self.cursor.parent

    @needs_node
    def to_child(self) -> None:
        """Step onto the first child. A folded node stays folded: the view opens
        it only while the cursor is inside (as in Tines)."""
        if self.cursor.children:
            self.cursor = self.cursor.children[0]
        else:
            self.add_child()

    # -- editing ---------------------------------------------------------------

    @undoable
    def edit(self) -> None:
        if self.cursor is None:
            self.add_sibling()  # Enter on an empty outline starts the first node
            return
        result = self.read_text(self.cursor.text)
        if result is not None:
            text, add_next = result
            self.set_text(self.cursor, text)
            if add_next:
                self.add_sibling()

    @undoable
    def add_sibling(self) -> None:
        if self.cursor is None:
            self.edit_new(self.tree.insert_child(self.tree.root))
        else:
            self.edit_new(self.tree.insert_sibling(self.cursor))

    @undoable
    def add_child(self) -> None:
        parent = self.tree.root if self.cursor is None else self.cursor
        expanded = parent.expanded  # insert_child unfolds the parent
        if not self.edit_new(self.tree.insert_child(parent), cancel_empty_left=True):
            parent.expanded = expanded

    def edit_new(self, node: Node, cancel_empty_left: bool = False) -> bool:
        """Edit one or more newly created sibling nodes without recursion.

        Ctrl+Enter (when the terminal reports it) commits the current node
        and starts a sibling. Esc cancels a provisional node; Left cancels
        an empty provisional child, leaving its parent unchanged.
        """
        origin, previous = self.cursor, None
        while True:
            self.cursor = node
            result = self.read_text("", cancel_empty_left=cancel_empty_left)
            if result is None:
                self.tree.delete(node)
                self.cursor = previous if previous is not None else origin
                return previous is not None
            text, add_next = result
            self.set_text(node, text)
            self.dirty = True
            if not add_next:
                return True
            previous = node
            node = self.tree.insert_sibling(node)

    def set_text(self, node: Node, text: str) -> None:
        """Store edited text. A typed "[ ] " or "[x] " prefix becomes the
        checkbox, just as it would when the file is loaded again."""
        status, text = textfile.split_checkbox(text)
        if status is Status.NONE:
            status = node.status
        if (text, status) != (node.text, node.status):
            node.text, node.status = text, status
            self.dirty = True

    @needs_node
    @undoable
    def delete(self) -> None:
        count = sum(1 for _ in self.cursor.descendants())
        if count and self.ask(f"Delete this node and the {count} below it? [y/N]") != "y":
            return
        self.cursor = self.tree.delete(self.cursor)
        self.dirty = True

    @needs_node
    @undoable
    def move_up(self) -> None:
        if self.tree.move_sibling(self.cursor, -1):
            self.dirty = True
            self.message = "Moved bullet and subtree up."
        else:
            self.message = "Already the first sibling."

    @needs_node
    @undoable
    def move_down(self) -> None:
        if self.tree.move_sibling(self.cursor, 1):
            self.dirty = True
            self.message = "Moved bullet and subtree down."
        else:
            self.message = "Already the last sibling."

    @needs_node
    @undoable
    def indent(self) -> None:
        self.changed(self.tree.indent(self.cursor), "There is no node above to indent under.")

    @needs_node
    @undoable
    def outdent(self) -> None:
        self.changed(self.tree.outdent(self.cursor), "Already at the top level.")

    @needs_node
    def expand(self) -> None:
        self.cursor.expanded = True

    @needs_node
    def collapse(self) -> None:
        self.cursor.expanded = False

    @needs_node
    @undoable
    def toggle_todo(self) -> None:
        self.cursor.toggle_todo()
        self.dirty = True

    @needs_node
    @undoable
    def toggle_done(self) -> None:
        if self.cursor.status is Status.NONE:
            self.message = "No checkbox here; ^T adds one."
        else:
            self.cursor.toggle_done()
            self.dirty = True

    @needs_node
    def copy(self) -> None:
        """Copy the complete branch, including descendants, into Pines' own clipboard.

        This is deliberately separate from the desktop/system clipboard.
        No file is changed and no node shares references with the snapshot.
        """
        self.clipboard = self.cursor.clone()
        self.clipboard_text = self.cursor.text
        count = sum(1 for _ in self.cursor.descendants())
        self.message = f"Copied bullet and {count} child node(s) (internal clipboard)."

    @undoable
    def paste(self) -> None:
        """Insert a fresh copy directly after the selected bullet (same level)."""
        if self.clipboard is None and self.clipboard_text is None:
            self.message = "Nothing to paste; Ctrl+C (or y) copies a bullet."
            return
        pasted = (self.clipboard.clone() if self.clipboard is not None
                  else Node(self.clipboard_text))
        links.prepare_paste(pasted, self.tree)
        if self.cursor is None:
            self.tree.root.append(pasted)
        else:
            self.cursor.parent.insert(self.cursor.index + 1, pasted)
        self.cursor = pasted
        self.dirty = True
        self.message = "Pasted a copy as the next sibling."

    def changed(self, done: bool, why_not: str) -> None:
        if done:
            self.dirty = True
        else:
            self.message = why_not

    def toggle_math(self) -> None:
        """Switch rendered math / source, without changing the note data."""
        self.math = not self.math
        self.message = ("Math rendered; F4 shows the LaTeX source." if self.math
                        else "Showing LaTeX source; F4 renders the math.")

    def toggle_math_style(self) -> None:
        """Use full-sized script markers, or the legacy tiny Unicode glyphs."""
        self.math_style = F5_VIEW[self.math_style]
        self.theme.math_style = self.math_style
        if not self.theme.persist():
            self.message = "Math style changed (could not save preference)."
        else:
            self.message = f"Math scripts: {self.math_style} (F5 to switch)."

    def theme_picker(self) -> None:
        """A modal theme chooser with live previews and Esc-to-cancel."""
        names = list(THEMES)
        original = self.theme.name
        selected = names.index(original)
        while True:
            self.theme.set_theme(names[selected])
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            self.put(0, 0, "PINES THEMES  Up/Down preview  Enter apply  Esc cancel", self.theme.attr("heading"))
            # Scroll the theme list on short terminals so all choices remain reachable.
            room = max(1, min(len(names), height - (8 if height >= 17 else 4)))
            first = max(0, min(selected - room + 1, len(names) - room))
            for i in range(first, min(first + room, len(names))):
                name = names[i]
                y = i - first + 2
                marker = "> " if i == selected else "  "
                self.put(y, 1, marker + name,
                         self.theme.attr("selected" if i == selected else "normal"))
            if height >= 17:
                sample_y = min(height - 6, 3 + room)
                self.put(sample_y, 0, "  Physics    E = mc^2    L_n = sqrt(D_n tau_n)",
                         self.theme.attr("normal"))
                self.put(sample_y + 1, 0, "  [ ] Validate model #urgent", self.theme.attr("priority_urgent"))
                self.put(sample_y + 2, 0, "  [ ] Check derivation #high", self.theme.attr("priority_high"))
            if height >= 2:
                self.put(height - 2, 0, pad(clip(" Theme preview: " + names[selected], width), width),
                         self.theme.attr("status"))
            self.place_caret(None, visible=False)
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key in (ESC, "q", "Q"):
                self.theme.set_theme(original)
                self.message = "Theme unchanged."
                return
            if key == curses.KEY_UP:
                selected = (selected - 1) % len(names)
            elif key == curses.KEY_DOWN:
                selected = (selected + 1) % len(names)
            elif key in ENTER:
                self.message = (f"Theme: {self.theme.name}" if self.theme.persist()
                                else f"Theme: {self.theme.name} (preference not saved)")
                return

    def _apply_history(self, redo: bool) -> None:
        """Restore an edit in its source page; never overwrite other changes."""
        stack = self.history.redo_stack if redo else self.history.undo_stack
        if not stack:
            self.message = "Nothing to redo." if redo else "Nothing to undo."
            return
        change = stack[-1]
        # Cross-page changes (including F3 tasks) first switch to the source.
        # go_to checks external file modifications and auto-saves any dirty
        # current page, so failures leave the journal untouched.
        key = change.document_key
        if key != self.document_key:
            if not self.go_to((key, None)):
                return
        if self.tree is not self.documents[key][0]:
            self.message = "Undo history is no longer attached to this page."
            return
        stack.pop()
        change.restore(redo=redo)
        other = self.history.undo_stack if redo else self.history.redo_stack
        other.append(change)
        del other[:-self.history.limit]
        target = change.cursor_after if redo else change.cursor_before
        if target is not None and self.tree.root in target.ancestors():
            self.cursor = target
        else:
            self.cursor = self.tree.root.children[0] if self.tree.root.children else None
        self.dirty = (textfile.dumps(self.tree)
                      != self.saved_contents.get(key, ""))
        self.top = 0
        operation = "Redid" if redo else "Undid"
        self.message = (f"{operation} {change.description} in "
                        f"{Path(key).name}" + (" (unsaved)" if self.dirty else ""))

    def undo(self) -> None:
        self._apply_history(False)

    def redo(self) -> None:
        self._apply_history(True)

    # -- files and leaving -----------------------------------------------------

    def save(self) -> bool:
        try:
            if file_stamp(self.document_key) != self.file_stamps[self.document_key]:
                # Preserve the user's in-memory edits without overwriting the
                # externally changed file or silently switching documents.
                if self.dirty:
                    self.recovery_copy()
                else:
                    self.message = "Not saved: file changed on disk; reopen it in a new session."
                return False
            textfile.save(self.tree, self.document_key)
            self.file_stamps[self.document_key] = file_stamp(self.document_key)
            self.saved_contents[self.document_key] = textfile.dumps(self.tree)
        except (OSError, ValueError) as exc:
            self.message = f"Not saved: {exc}"
            return False
        self.dirty = False
        self.message = f"Saved {self.title}"
        return True

    def recovery_copy(self) -> None:
        """Save a separate private recovery file after an external-edit conflict."""
        target = Path(self.document_key)
        recovery = None
        try:
            fd, recovery = tempfile.mkstemp(prefix=target.stem + ".recovery-", suffix=".txt", dir=target.parent)
            os.close(fd)
            textfile.save(self.tree, recovery)
            self.message = f"Disk changed! Edits saved separately: {Path(recovery).name}"
        except (OSError, ValueError) as exc:
            if recovery is not None:
                with contextlib.suppress(OSError):
                    os.unlink(recovery)
            self.message = f"File changed; recovery save failed: {exc}"

    def quit(self) -> None:
        if self.dirty:
            answer = self.ask("Save changes? [y]es, [n]o, Esc: keep editing")
            if answer == "y":
                if not self.save():
                    return  # the status line says why
            elif answer != "n":
                return
        self.running = False

    def actions_view(self) -> None:
        """Open action dashboard across the entire notebook folder.

        Enter navigates to the source file; Space marks a task complete.
        Tasks in other files are saved atomically, after checking for external
        modifications, so no change can be lost when navigating between pages.
        """
        pages = self.notebook_pages()
        if pages is None:
            return
        # Remember file stamps from this scan without caching every unopened
        # page as an active document. Unopened pages can be rescanned if they
        # change outside Pines; only a selected page is promoted to a document.
        scan_stamps = {key: (self.file_stamps[key] if key in self.documents
                             else file_stamp(key)) for key in pages}
        if any(stamp is None and key != self.document_key
               for key, stamp in scan_stamps.items()):
            self.message = "A notebook page disappeared during task discovery."
            return
        items = collect_notebook_actions(pages, self.document_key)
        if not items:
            self.message = "No open action items across notebook pages."
            return
        selected = 0
        top = 0
        while True:
            flat = action_rows(items, self.shown, include_page=len(pages) > 1)
            selected_item = items[selected]
            selected_node = selected_item.node
            selected_row = next(i for i, row in enumerate(flat) if row[1] is selected_node)
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            rows_on_screen = max(0, height - 2)
            margin = min(SCROLL_MARGIN, (rows_on_screen - 1) // 2) if rows_on_screen else 0
            top = max(min(top, selected_row - margin), selected_row + margin - rows_on_screen + 1)
            top = max(0, min(top, max(0, len(flat) - rows_on_screen)))
            for y, (kind, node, text) in enumerate(flat[top:top + rows_on_screen]):
                if kind == "header":
                    priority = text.lower()
                    role = "priority_" + priority if priority in PRIORITIES else "heading"
                    self.put(y, 0, text, self.theme.attr(role) | curses.A_BOLD)
                else:
                    attr = self.theme.attr("selected" if node is selected_node else "normal")
                    self.put(y, 0, clip(text, width), attr)
            if height >= 2:
                status = (f" Actions: {len(items)} open; F4 math; {len(pages)} pages"
                          f"  Enter jump  Space done  Esc return")
                self.put(height - 2, 0, pad(clip(status, width), width), self.theme.attr("status"))
            self.put(height - 1, 0, clip("Grouped by priority; [file] identifies the source page", width - 1),
                     self.theme.attr("hint"))
            self.place_caret(None, visible=False)
            self.refresh_screen()

            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key in (ESC, "q", "Q"):
                self.message = ""
                return
            if key == ctrl("Z"):
                self.undo()
                return  # refresh task list from the restored source later
            if key == ctrl("Y"):
                self.redo()
                return
            if key == curses.KEY_UP:
                selected = max(0, selected - 1)
            elif key == curses.KEY_DOWN:
                selected = min(len(items) - 1, selected + 1)
            elif key == curses.KEY_PPAGE:
                selected = max(0, selected - max(1, rows_on_screen - 1))
            elif key == curses.KEY_NPAGE:
                selected = min(len(items) - 1, selected + max(1, rows_on_screen - 1))
            elif key == curses.KEY_HOME:
                selected = 0
            elif key == curses.KEY_END:
                selected = len(items) - 1
            elif key in ENTER:
                owner = selected_item.document_key
                if owner not in self.documents:
                    if file_stamp(owner) != scan_stamps[owner]:
                        self.message = f"Page changed outside Pines: {Path(owner).name}."
                        return
                    self.documents[owner] = (pages[owner], owner)
                    self.file_stamps[owner] = scan_stamps[owner]
                    self.saved_contents[owner] = textfile.dumps(pages[owner])
                self.visit((owner, selected_node))
                return
            elif key == curses.KEY_F4:
                self.toggle_math()
            elif key == curses.KEY_F5:
                self.toggle_math_style()
            elif key == curses.KEY_F6:
                self.theme_picker()
            elif key == " ":
                owner = selected_item.document_key
                node = selected_item.node
                before = capture(pages[owner])
                if owner == self.document_key:
                    node.toggle_done()
                    self.dirty = True
                    self.history.record(difference(
                        owner, before, capture(pages[owner]), node, node,
                        "complete notebook task"))
                else:
                    # No independent dirty bit exists for background pages.
                    # Save the other page immediately, rolling back on errors.
                    if file_stamp(owner) != scan_stamps[owner]:
                        self.message = f"Task not changed: {Path(owner).name} modified outside Pines."
                        return
                    node.toggle_done()
                    try:
                        textfile.save(pages[owner], owner)
                    except (OSError, ValueError) as exc:
                        node.toggle_done()
                        self.message = f"Task not changed: could not save {Path(owner).name}: {exc}"
                        return
                    scan_stamps[owner] = file_stamp(owner)
                    # Keep this page's tree and known on-disk state so the
                    # journal can undo the completed task on the source page.
                    self.documents[owner] = (pages[owner], owner)
                    self.file_stamps[owner] = scan_stamps[owner]
                    self.saved_contents[owner] = textfile.dumps(pages[owner])
                    self.history.record(difference(
                        owner, before, capture(pages[owner]), node, node,
                        "complete notebook task"))
                items.pop(selected)
                if not items:
                    self.message = "All notebook action items are done."
                    return
                selected = min(selected, len(items) - 1)


    def orphan_review(self) -> None:
        """Review *possible* orphan stubs and optionally move one into trash.

        Only single-heading, anchored sibling pages with no known references
        are listed. Never delete on unlink: links do not own their targets.
        We move files to a recoverable hidden directory, not unlink them.
        """
        # A link deletion must be durable before its old target can qualify.
        if self.dirty and not self.save():
            return
        pages = self.notebook_pages()
        if pages is None:
            return
        candidates = orphans.find_orphan_stubs(pages, self.document_key)
        if not candidates:
            self.message = "No possible orphan stub pages in this notebook folder."
            return
        chosen = self.choose("POSSIBLE ORPHAN STUBS (not automatically deleted)", [
            f"{Path(c.document_key).name}: {c.heading}" for c in candidates])
        if chosen is None:
            return
        candidate = candidates[chosen]
        candidate_stamp = file_stamp(candidate.document_key)
        source = Path(candidate.document_key)
        if self.ask(f"Move {source.name} to .pines-trash? [y/N]") != "y":
            self.message = "Orphan page left unchanged."
            return
        # Recheck source and references after the selection. This cannot
        # prove there are no references in other directories or applications.
        latest = self.notebook_pages()
        if latest is None:
            return
        if candidate not in orphans.find_orphan_stubs(latest, self.document_key):
            self.message = "Page changed or gained a reference; not moved."
            return
        stamp = file_stamp(candidate.document_key)
        if (stamp is None or stamp != candidate_stamp or source.is_symlink()
                or source.parent != self.notebook_dir
                or (candidate.document_key in self.file_stamps
                    and stamp != self.file_stamps[candidate.document_key])):
            self.message = "Page changed on disk; not moved."
            return
        trash = self.notebook_dir / ".pines-trash"
        try:
            if trash.is_symlink():
                raise OSError("Trash folder must not be a symlink")
            trash.mkdir(mode=0o700, exist_ok=True)
            if not trash.is_dir():
                raise OSError("Trash path is not a directory")
            target = trash / source.name
            number = 2
            while target.exists() or target.is_symlink():
                target = trash / f"{source.stem}-{number}{source.suffix}"
                number += 1
            # The destination is on the same filesystem; the move is atomic.
            source.rename(target)
        except OSError as exc:
            self.message = f"Could not move orphan page: {exc}"
            return
        self.documents.pop(candidate.document_key, None)
        self.file_stamps.pop(candidate.document_key, None)
        self.saved_contents.pop(candidate.document_key, None)
        self.history.discard_page(candidate.document_key)
        self.back_history = [entry for entry in self.back_history if entry[0] != candidate.document_key]
        self.forward_history = [entry for entry in self.forward_history if entry[0] != candidate.document_key]
        self.message = f"Moved {source.name} to .pines-trash (recoverable)."

    # -- wiki links ------------------------------------------------------------

    def choose(self, heading: str, items: list[str]) -> int | None:
        """Scrollable, single-selection dialog used by link and backlink views."""
        if not items:
            self.message = "No entries."
            return None
        selected, top = 0, 0
        while True:
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            room = max(0, height - 2)
            if room:
                top = max(0, min(top, selected))
                top = max(top, selected - room + 1)
            self.put(0, 0, heading, self.theme.attr("heading"))
            for i, label in enumerate(items[top:top + room], top):
                self.put(i - top + 1, 0, clip(("> " if i == selected else "  ") + printable(label), width),
                         self.theme.attr("selected" if i == selected else "normal"))
            self.put(height - 1, 0, f"{selected + 1}/{len(items)}  Up/Down  Enter select  Esc cancel", self.theme.attr("hint"))
            self.place_caret(None, visible=False)
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key in (ESC, "q", "Q"):
                return None
            if key in ENTER:
                return selected
            if key in (curses.KEY_UP, curses.KEY_PPAGE):
                selected = max(0, selected - (max(1, room) if key == curses.KEY_PPAGE else 1))
            elif key in (curses.KEY_DOWN, curses.KEY_NPAGE):
                selected = min(len(items) - 1, selected + (max(1, room) if key == curses.KEY_NPAGE else 1))
            elif key == curses.KEY_HOME:
                selected = 0
            elif key == curses.KEY_END:
                selected = len(items) - 1

    @needs_node
    @undoable
    def anchor_link(self) -> None:
        """Give a bullet an explicit stable anchor and copy its link."""
        index = links.LinkIndex(self.tree)
        text, anchor = links.split_anchor(self.cursor.text)
        if anchor and len(index.anchors[anchor.casefold()]) != 1:
            self.message = "Duplicate anchor: edit the ^identifier before copying a link."
            return
        if not anchor:
            anchor = links.fresh_anchor(text, set(index.anchors))
            self.cursor.text = (text + " " if text else "") + "^" + anchor
            self.dirty = True
        self.clipboard = None
        self.clipboard_text = f"[[#{anchor}]]"
        self.message = f"Copied {self.clipboard_text}; Ctrl+V in an editor to insert."

    @needs_node
    @undoable
    def portable_link(self) -> None:
        """Copy a stable file-qualified anchor for links from sibling pages.

        F9 still emits a *local* anchor. Keeping the two shortcuts separate
        matters: subtree duplication remaps local anchors inside the copy.
        """
        index = links.LinkIndex(self.tree)
        title, anchor = links.split_anchor(self.cursor.text)
        if anchor and len(index.anchors[anchor.casefold()]) != 1:
            self.message = "Duplicate anchor: fix its ^identifier before linking."
            return
        if anchor is None:
            anchor = links.fresh_anchor(title, set(index.anchors))
            self.cursor.text = (title + " " if title else "") + "^" + anchor
            self.dirty = True
        label = links.display_text(title).strip()
        # Link-label delimiters must not be interpreted as part of the link.
        label = label.replace("|", "¦").replace("[[", "").replace("]]", "")
        if not label:
            label = anchor.replace("-", " ")
        filename = Path(self.document_key).name
        self.clipboard = None
        self.clipboard_text = f"[[{filename}#{anchor}|{label}]]"
        self.message = (f"Copied portable link: {self.clipboard_text}. "
                        "Works from sibling pages in the same folder.")

    def notebook_pages(self) -> dict[str, Tree] | None:
        """Search the current notebook folder without rewriting any files.

        Every page is read only when requested. Loaded documents take
        precedence over disk data, while an externally modified loaded page
        stops discovery until restart. Note that this is a folder-level scan,
        not a recursive whole-filesystem search.
        """
        documents = {self.document_key: self.tree}
        try:
            pages = sorted(self.notebook_dir.iterdir(), key=lambda p: p.name.casefold())
        except OSError as exc:
            self.message = f"Cannot inspect notebook pages: {exc}"
            return None
        for page in pages:
            if page.suffix.lower() not in (".txt", ".pines", ".plf"):
                continue
            if page.is_symlink() or not page.is_file():
                continue
            key = str(page.resolve())
            if key == self.document_key:
                continue
            if key in self.documents:
                if file_stamp(key) != self.file_stamps[key]:
                    self.message = f"Page changed outside Pines: {page.name}. Reopen to search."
                    return None
                tree = self.documents[key][0]
            else:
                before = file_stamp(key)
                try:
                    tree = textfile.load(key)
                except (OSError, UnicodeError, ValueError):
                    # Text files can contain unrelated data that isn't a notebook.
                    continue
                if file_stamp(key) != before:
                    self.message = f"Page changed during notebook search: {page.name}."
                    return None
            documents[key] = tree
        # Remember explicitly visited files outside the initial folder as well.
        for key, (tree, _) in self.documents.items():
            documents.setdefault(key, tree)
        return documents

    # -- notebook search and tags ----------------------------------------------

    def search_view(self, initial: str = "", pages: dict[str, Tree] | None = None) -> None:
        """Live substring search across sibling pages, including folded bullets.

        Typing filters in memory; no page content is modified. An @tag filter
        includes all descendants of headings bearing that tag. Selecting a
        hit uses ordinary navigation/history with its autosave safeguards.
        """
        if pages is None:
            pages = self.notebook_pages()
        if pages is None:
            return
        stamps = {key: (self.file_stamps.get(key) if key in self.documents
                        else file_stamp(key)) for key in pages}
        index = SearchIndex(pages, self.document_key)
        editor = LineEditor(initial)
        selected, top = 0, 0
        while True:
            results, total = index.find(editor.text)
            if results:
                selected = min(selected, len(results) - 1)
            else:
                selected = 0
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            room = max(0, height - 3)
            # Keep the query in an actual editable field, with horizontal
            # scrolling and a visible caret even for a long search string.
            prompt = "SEARCH / "
            self.put(0, 0, prompt, self.theme.attr("heading"))
            shown, col = editor.view(max(1, width - len(prompt)))
            self.put(0, len(prompt), shown, self.theme.attr("editor"))
            if room:
                top = max(0, min(top, selected))
                top = max(top, selected - room + 1)
                top = min(top, max(0, len(results) - room))
                for y, hit in enumerate(results[top:top + room], start=1):
                    row_index = top + y - 1
                    label = ("> " if row_index == selected else "  ") + hit.label
                    self.put(y, 0, clip(self.shown(label), width),
                             self.theme.attr("selected" if row_index == selected else "normal"))
            if height >= 2:
                if editor.text.strip():
                    count = f"{total} matching bullets"
                    if total > len(results):
                        count += f" (first {len(results)} shown; refine query)"
                    count += f" in {len(pages)} pages"
                else:
                    count = "Type words or @tag; multiple filters are ANDed"
                self.put(height - 2, 0, pad(clip(count, width), width),
                         self.theme.attr("status"))
            self.put(height - 1, 0,
                     "^S save search  Enter jump  Esc close  ↑↓ select  ^U clear  @tag/is:open/priority:urgent",
                     self.theme.attr("hint"))
            self.place_caret((0, min(max(0, width - 1), len(prompt) + col)), visible=True)
            self.refresh_screen()

            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key == ESC:
                self.message = ""
                return
            if key == ctrl("S"):
                self.save_named_search(editor.text)
                continue
            if key in ENTER:
                if not results:
                    self.message = "No search results to open."
                    return
                hit = results[selected]
                owner = hit.document_key
                # Scanned-but-unopened pages must retain the same node objects
                # when navigating, and must not be cached if disk changed.
                if owner not in self.documents:
                    if file_stamp(owner) != stamps[owner]:
                        self.message = f"Page changed during search: {Path(owner).name}. Search again."
                        return
                    self.documents[owner] = (pages[owner], owner)
                    self.file_stamps[owner] = stamps[owner]
                    self.saved_contents[owner] = textfile.dumps(pages[owner])
                self.visit((owner, hit.node))
                return
            if key == curses.KEY_UP:
                selected = max(0, selected - 1)
            elif key == curses.KEY_DOWN:
                selected = min(max(0, len(results) - 1), selected + 1)
            elif key == curses.KEY_PPAGE:
                selected = max(0, selected - max(1, room))
            elif key == curses.KEY_NPAGE:
                selected = min(max(0, len(results) - 1), selected + max(1, room))
            elif key == curses.KEY_HOME and not editor.text:
                selected = 0
            elif key == curses.KEY_END and not editor.text:
                selected = max(0, len(results) - 1)
            elif key == ctrl("U"):
                editor = LineEditor("")
                selected = top = 0
            else:
                old = editor.text
                editor.handle(key)
                if editor.text != old:
                    selected = top = 0

    def prompt_text(self, title: str, initial: str = "") -> str | None:
        """One-line modal input for naming a saved search; Esc cancels."""
        editor = LineEditor(initial)
        while True:
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            self.put(0, 0, clip(title, width), self.theme.attr("heading"))
            if height > 1:
                value, col = editor.view(width)
                self.put(1, 0, clip(value, width), self.theme.attr("editor"))
                self.place_caret((1, min(width - 1, col)) if width else None, visible=True)
            if height > 2:
                self.put(height - 1, 0, "Enter confirm  Esc cancel", self.theme.attr("hint"))
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key == ESC:
                return None
            if key in ENTER:
                return editor.text.strip()
            editor.handle(key)

    def save_named_search(self, query: str) -> None:
        """Persist a query only when the user explicitly names it."""
        if not query.strip():
            self.message = "Search for something first; empty queries cannot be saved."
            return
        try:
            store = SavedSearches(self.notebook_dir)
        except SavedSearchError as exc:
            self.message = str(exc)
            return
        name = self.prompt_text("SAVE SEARCH | Name (e.g. Urgent research):")
        if name is None:
            self.message = "Save search cancelled."
            return
        if not name:
            self.message = "Search name cannot be empty."
            return
        if name in store.entries and self.ask(f"Replace saved search '{name}'? y/N") != "y":
            self.message = "Existing search left unchanged."
            return
        try:
            store.update(name, query)
        except SavedSearchError as exc:
            self.message = str(exc)
        else:
            self.message = f"Saved search '{name}'. Use S or F12 to reopen it."

    def saved_searches_view(self) -> None:
        """Open or remove notebook-local named searches without modifying notes."""
        try:
            store = SavedSearches(self.notebook_dir)
        except SavedSearchError as exc:
            self.message = str(exc)
            return
        selected, top = 0, 0
        while True:
            entries = list(store.entries.items())
            if not entries:
                self.message = "No saved searches yet. Use / to search, then Ctrl+S to name it."
                return
            selected = max(0, min(selected, len(entries) - 1))
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            room = max(0, height - 2)
            self.put(0, 0, "SAVED SEARCHES | Notebook folder", self.theme.attr("heading"))
            if room:
                top = max(0, min(top, selected))
                top = min(top, max(0, len(entries) - room))
                top = max(top, selected - room + 1)
                for i, (name, query) in enumerate(entries[top:top + room], start=top):
                    label = ("> " if i == selected else "  ") + f"{name} : {query}"
                    self.put(i - top + 1, 0, clip(label, width),
                             self.theme.attr("selected" if i == selected else "normal"))
            if height:
                self.put(height - 1, 0, "↑↓ choose  Enter search  d delete  Esc close", self.theme.attr("hint"))
            self.place_caret(None, visible=False)
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key == ESC:
                return
            if key == curses.KEY_UP:
                selected = max(0, selected - 1)
            elif key == curses.KEY_DOWN:
                selected = min(len(entries) - 1, selected + 1)
            elif key in ENTER:
                self.search_view(entries[selected][1])
                return
            elif key in ("d", "D"):
                name = entries[selected][0]
                if self.ask(f"Delete saved search '{name}'? y/N") != "y":
                    continue
                try:
                    store.update(name, None)
                except SavedSearchError as exc:
                    self.message = str(exc)
                    return
                self.message = f"Deleted saved search '{name}'."

    def tags_view(self) -> None:
        """Pick a notebook tag, then open search prefiltered by that tag."""
        pages = self.notebook_pages()
        if pages is None:
            return
        counts = SearchIndex(pages, self.document_key).tag_counts()
        if not counts:
            self.message = "No @tags found. Add one by editing a bullet, e.g. @TUT."
            return
        labels = [f"@{name}    {count} bullet{'s' if count != 1 else ''}"
                  for name, count in counts]
        chosen = self.choose(f"NOTEBOOK TAGS ({len(counts)}) | Enter to search", labels)
        if chosen is not None:
            self.search_view("@" + counts[chosen][0], pages=pages)

    def notebook_matches(self, target: links.Target) -> list[tuple[str, Node]] | None:
        pages = self.notebook_pages()
        if pages is None:
            return None
        results: list[tuple[str, Node]] = []
        for key, tree in pages.items():
            if key == self.document_key:
                continue
            matches = links.LinkIndex(tree).resolve(target)
            if matches:
                if key not in self.documents:
                    self.documents[key] = (tree, key)
                    self.file_stamps[key] = file_stamp(key)
                results.extend((key, node) for node in matches)
        return results

    def linked_file(self, origin: str, target: links.Target) -> str:
        return str((Path(origin).parent / target.value).resolve())

    def get_document(self, key: str) -> Tree | None:
        if key in self.documents:
            if key != self.document_key and file_stamp(key) != self.file_stamps[key]:
                self.message = "Linked outline changed on disk; reopen it in a new Pines session."
                return None
            return self.documents[key][0]
        try:
            tree = textfile.load(key)
        except (OSError, UnicodeError, ValueError) as exc:
            self.message = f"Cannot open linked outline: {exc}"
            return None
        self.documents[key] = (tree, key)
        self.file_stamps[key] = file_stamp(key)
        self.saved_contents[key] = textfile.dumps(tree)
        return tree

    def location(self) -> tuple[str, Node | None]:
        return self.document_key, self.cursor

    def go_to(self, destination: tuple[str, Node | None]) -> bool:
        """Switch to an existing location; never discard an unsaved document."""
        key, node = destination
        tree = self.get_document(key)
        if tree is None:
            return False
        if node is not None and tree.root not in node.ancestors():
            self.message = "Link history entry no longer exists (bullet deleted)."
            return False
        if key != self.document_key:
            if self.dirty and not self.save():
                # Never switch if saving fails or the disk changed externally.
                # The editor retains the unsaved in-memory document.
                return False
            self.document_key = key
            self.tree, self.path = self.documents[key]
            home = os.path.expanduser("~")
            self.title = "~" + self.path[len(home):] if self.path.startswith(home + os.sep) else self.path
            self.dirty = False
        self.cursor = node if node is not None else (tree.root.children[0] if tree.root.children else None)
        self.top = 0
        self.message = "Link: " + (links.describe(self.cursor) if self.cursor is not None else "empty outline")
        return True

    def visit(self, destination: tuple[str, Node | None]) -> None:
        origin = self.location()
        if destination != origin and self.go_to(destination):
            self.back_history.append(origin)
            self.forward_history.clear()

    def navigate_history(self, source, target) -> None:
        while source and source[-1][1] is not None:
            key, node = source[-1]
            if self.documents[key][0].root in node.ancestors():
                break
            source.pop()
        if not source:
            self.message = "No more link history."
            return
        origin = self.location()
        if self.go_to(source[-1]):
            source.pop()
            target.append(origin)

    def link_back(self) -> None:
        self.navigate_history(self.back_history, self.forward_history)

    def link_forward(self) -> None:
        self.navigate_history(self.forward_history, self.back_history)

    @undoable
    def create_link_bullet(self, target: links.Target, label: str) -> None:
        """Create a missing target in the *current* outline, never an alias.

        Unqualified titles become top-level bullets. Paths reuse unique
        ancestors, create missing levels and refuse ambiguous parent paths.
        Anchor links create a bullet with a stable identifier.
        """
        if target.kind == "title":
            node = self.tree.root.append(Node(target.value))
        elif target.kind == "anchor":
            title = label if label != "#" + target.value else target.value.replace("-", " ")
            node = self.tree.root.append(Node(f"{title} ^{target.value}"))
        elif target.kind == "path":
            parts = [part.strip() for part in target.value.split(":")]
            index = links.LinkIndex(self.tree)
            parent = self.tree.root
            for i in range(len(parts)):
                path = links.Target("path", ":".join(parts[:i + 1]))
                matching = index.resolve(path)
                if len(matching) > 1:
                    self.message = f"Ambiguous parent: {path.value}. Use a unique anchor instead."
                    return
                if matching:
                    parent = matching[0]
                else:
                    # The next level cannot exist in the index without its parent.
                    break
            else:
                # The full target exists now; this method is only for missing links.
                self.message = "That path already exists."
                return
            # Create the first missing ancestor and every remaining segment.
            for part in parts[i:]:
                parent.expanded = True
                parent = parent.append(Node(part))
            node = parent
        else:
            self.message = "This link cannot be made into a bullet."
            return
        self.dirty = True
        self.visit((self.document_key, node))
        self.message = f"Created bullet: {links.describe(node)}"

    def ready_to_create_page(self) -> bool:
        """Never create another file while current unsaved edits may be lost."""
        if self.dirty and not self.save():
            return False
        if file_stamp(self.document_key) != self.file_stamps[self.document_key]:
            self.message = "Current note changed on disk; reopen it before creating pages."
            return False
        return True

    def create_link_page(self, source: links.Link, target: links.Target,
                         explicit_path: Path | None = None) -> None:
        """Create a new page without overwriting existing files.

        For a title/path link, rewrite just the selected span to a relative
        file-qualified anchor link. This makes cross-file backlinks work and
        preserves the displayed label. The source is saved before switching.
        """
        if not self.ready_to_create_page():
            return
        directory = Path(self.document_key).parent
        if explicit_path is None:
            title = target.value.split(":")[-1].strip() if target.kind == "path" else target.value
            if target.kind == "anchor":
                title = source.label if source.explicit_label else target.value.replace("-", " ")
            filename = links.page_filename(target.value if target.kind == "title" else title)
            stem = Path(filename).stem
            path = directory / filename
            for n in range(2, 10001):
                if not path.exists() and not path.is_symlink():
                    break
                path = directory / f"{stem}-{n}.txt"
            else:
                self.message = "Too many pages with this filename."
                return
        else:
            path = explicit_path
            # Never create files above the containing notebook's directory.
            try:
                path.relative_to(directory)
            except ValueError:
                self.message = "Cannot create a page outside the notebook directory."
                return
            if path.exists() or path.is_symlink():
                self.message = "Page already exists; will not overwrite it."
                return
            if not path.parent.is_dir():
                self.message = "Page directory does not exist."
                return
            title = path.stem.replace("-", " ").replace("_", " ").strip() or "New page"
            if target.fragment:
                title = source.label if source.explicit_label else title

        tree = Tree()
        if explicit_path is None:
            anchor = target.value if target.kind == "anchor" else links.fresh_anchor(title, set())
            heading = tree.root.append(Node(f"{title} ^{anchor}"))
            replacement = f"[[{path.name}#{anchor}|{source.label}]]"
        else:
            anchor = target.fragment
            heading = tree.root.append(Node(f"{title} ^{anchor}" if anchor else title))
            replacement = None  # The user explicitly wrote a filename.

        # Exclusive create avoids the overwrite hazard in a check-then-write.
        created = False
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as output:
                created = True
                output.write(textfile.dumps(tree))
                output.flush()
                os.fsync(output.fileno())
        except (OSError, ValueError) as exc:
            if created:
                with contextlib.suppress(OSError):
                    path.unlink()
            self.message = f"Could not create page: {exc}"
            return

        old_text = self.cursor.text
        source_before = capture(self.tree) if replacement is not None else None
        source_cursor = self.cursor
        source_key = self.document_key
        if replacement is not None:
            self.cursor.text = old_text[:source.start] + replacement + old_text[source.end:]
            self.dirty = True
            if not self.save():
                # The source save is atomic. If it failed, revert the in-memory
                # link and the file we just created, leaving no orphan page.
                self.cursor.text = old_text
                self.dirty = False
                with contextlib.suppress(OSError):
                    path.unlink()
                return
            # The newly created page stays available if this source-link
            # rewrite is later undone; file creation is not a text edit.
            self.history.record(difference(
                source_key, source_before, capture(self.tree),
                source_cursor, self.cursor, "create page link"))

        key = str(path.resolve())
        self.documents[key] = (tree, key)
        self.file_stamps[key] = file_stamp(key)
        self.saved_contents[key] = textfile.dumps(tree)
        self.visit((key, heading))
        self.message = f"Created page: {path.name}"

    def create_missing_anchor(self, key: str, tree: Tree, fragment: str,
                              source: links.Link) -> None:
        """Create the missing anchored bullet in an existing linked document."""
        title = source.label if source.explicit_label else fragment.replace("-", " ")
        if self.document_key != key:
            self.visit((key, tree.root.children[0] if tree.root.children else None))
            if self.document_key != key:  # switching was cancelled or save failed
                return
        before = capture(self.tree)
        origin = self.cursor
        node = tree.root.append(Node(f"{title} ^{fragment}"))
        self.cursor = node
        self.dirty = True
        self.history.record(difference(
            self.document_key, before, capture(self.tree), origin, node,
            "create anchored bullet"))
        self.message = f"Created anchored bullet: {title}"

    @needs_node
    def follow_link(self) -> None:
        outgoing = links.find_links(self.cursor.text)
        if not outgoing:
            self.message = "No [[wiki link]] here; edit the bullet to add one."
            return
        selected = 0 if len(outgoing) == 1 else self.choose("FOLLOW LINK", [
            f"{item.label} -> {item.target}" for item in outgoing])
        if selected is None:
            return
        source = outgoing[selected]
        target = links.parse_target(source.target)
        key, tree = self.document_key, self.tree
        if target.kind == "external":
            self.clipboard = None
            self.clipboard_text = target.value
            self.message = "External URL copied internally; Pines does not launch it."
            return
        if target.kind == "invalid":
            self.message = "Unsupported link target. Use titles, #anchors or relative .txt/.pines/.plf files."
            return
        if target.kind == "file":
            try:
                key = self.linked_file(key, target)
            except (OSError, ValueError, RuntimeError) as exc:
                self.message = f"Invalid linked file: {exc}"
                return
            if not Path(key).exists() and not Path(key).is_symlink():
                if self.ask(f"[Y] create page {Path(key).name}?  Esc cancels") == "y":
                    self.create_link_page(source, target, Path(key))
                else:
                    self.message = "Page creation cancelled."
                return
            tree = self.get_document(key)
            if tree is None:
                return
            if not target.fragment:
                self.visit((key, tree.root.children[0] if tree.root.children else None))
                return
            target = links.Target("anchor", target.fragment)
        matches = links.LinkIndex(tree).resolve(target)
        if not matches and target.kind in ("title", "path"):
            elsewhere = self.notebook_matches(target)
            if elsewhere is None:
                return
            if elsewhere:
                chosen = 0 if len(elsewhere) == 1 else self.choose(
                    "EXISTING NOTEBOOK TARGETS", [
                        f"{Path(k).name}: {links.describe(node)}" for k, node in elsewhere])
                if chosen is None:
                    return
                selected_key, selected_node = elsewhere[chosen]
                self.visit((selected_key, selected_node))
                return
        if not matches:
            if key != self.document_key and target.kind == "anchor":
                if self.ask(f"Create missing bullet #{target.value} in linked page? [y/N]") == "y":
                    self.create_missing_anchor(key, tree, target.value, source)
                else:
                    self.message = "Link target not created."
            elif target.kind in ("title", "path", "anchor"):
                choice = self.ask("Create: [B] bullet  [P] page  Esc cancels")
                if choice in ("b", "y"):
                    self.create_link_bullet(target, source.label)
                elif choice == "p":
                    self.create_link_page(source, target)
                else:
                    self.message = "Link target not created."
            else:
                self.message = f"Link not found: {target.value}"
            return
        if len(matches) > 1:
            if target.kind == "anchor":
                self.message = f"Duplicate anchor #{target.value}; make it unique before following."
                return
            chosen = self.choose("MULTIPLE MATCHES", [links.describe(node) for node in matches])
            if chosen is None:
                return
            self.visit((key, matches[chosen]))
        else:
            self.visit((key, matches[0]))

    @needs_node
    def backlinks_view(self) -> None:
        """Find incoming links from sibling pages, not only opened files.

        Explicit file-qualified anchors are stable. For bare [[Title]] and
        [[Parent:Title]], count an incoming link only when it uniquely
        resolves to this node after checking the source page first.
        """
        pages = self.notebook_pages()
        if pages is None:
            return
        indexes = {key: links.LinkIndex(tree) for key, tree in pages.items()}
        destination, dest_key = self.cursor, self.document_key
        target_index = indexes[dest_key]
        results: list[tuple[str, Node]] = []
        for key, index in indexes.items():
            for source_node, outgoing in index.outgoing.items():
                for link in outgoing:
                    target = links.parse_target(link.target)
                    if target.kind == "file":
                        try:
                            same_file = self.linked_file(key, target) == dest_key
                        except (OSError, ValueError, RuntimeError):
                            continue
                        if not same_file or not target.fragment:
                            continue
                        if target_index.resolve(links.Target("anchor", target.fragment)) != [destination]:
                            continue
                    elif target.kind == "anchor":
                        if key != dest_key or index.resolve(target) != [destination]:
                            continue
                    elif target.kind in ("title", "path"):
                        # Local matches shadow other pages by design.
                        local = index.resolve(target)
                        if local:
                            if key != dest_key or local != [destination]:
                                continue
                        else:
                            elsewhere = [(k, node) for k, idx in indexes.items() if k != key
                                         for node in idx.resolve(target)]
                            if elsewhere != [(dest_key, destination)]:
                                continue
                    else:
                        continue
                    results.append((key, source_node))
                    break
        if not results:
            self.message = "No backlinks found in notebook pages."
            return
        # Only selected incoming sources are held in memory after the scan.
        for key, _ in results:
            if key not in self.documents:
                self.documents[key] = (pages[key], key)
                self.file_stamps[key] = file_stamp(key)
        labels = [f"{Path(key).name}: {links.describe(node)}" for key, node in results]
        chosen = self.choose(f"BACKLINKS ({len(results)})", labels)
        if chosen is not None:
            self.visit(results[chosen])

    # -- mind map --------------------------------------------------------------

    @needs_node
    def mindmap_view(self) -> None:
        """A horizontal, scrollable view of the existing tree, not a new file."""
        focus = None
        self.cursor.expanded = True
        left, top = 0, 0
        while True:
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            room = max(0, height - 3)
            def label(node):
                marker = ("- " if node.expanded else "+ ") if node.children else "* "
                return clip(marker + BOXES[node.status] + self.shown(node.text), 32)
            diagram = mindmap.layout(self.tree, self.cursor, focus, label, text_width)
            entry = next((entry for entry in diagram.entries if entry.node is self.cursor), None)
            if entry is None:
                # Structural edits are made through the same tree. A new sibling
                # of the focus root can lie outside the current focus.
                focus = None
                continue
            left = mindmap.viewport(left, entry.x, entry.width, width, diagram.width)
            top = mindmap.viewport(top, entry.y, 1, room, diagram.height)
            self.put(0, 0, "MIND MAP | " + (links.describe(focus) if focus else "whole outline"), self.theme.attr("heading"))
            if room:
                for (y, x), glyph in mindmap.connector_cells(diagram.segments, left, top, width, room).items():
                    self.put(y + 1, x, glyph, self.theme.attr("bullet"))
                for item in diagram.entries:
                    y, x = item.y - top + 1, item.x - left
                    if not (1 <= y <= room and x < width and x + item.width > 0):
                        continue
                    role = ("selected" if item.node is self.cursor else
                            "done" if item.node.status is Status.DONE else
                            "priority_" + priority_of(item.node.text) if item.node.status is Status.TODO and priority_of(item.node.text) in PRIORITIES else
                            "heading" if item.node.children else "normal")
                    text = item.label
                    if x < 0:
                        text = slice_cells(text, -x, width)
                        x = 0
                    self.put(y, x, text, self.theme.attr(role))
            if height >= 2:
                self.put(height - 2, 0, clip(self.message or (links.describe(self.cursor) + (" [+]" if self.dirty else "")), width), self.theme.attr("status"))
            self.put(height - 1, 0, "Arrows nav  k/j move  +/- fold  * all  f focus  u up  a all  Enter edit  Esc outline", self.theme.attr("hint"))
            self.place_caret(None, visible=False)
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            self.message = ""
            if key in (ESC, "q", "Q", curses.KEY_F7):
                return
            if key == curses.KEY_LEFT and self.cursor is not focus:
                self.to_parent()
            elif key == curses.KEY_RIGHT and self.cursor.children:
                self.to_child()
            elif key == curses.KEY_UP:
                self.cursor = mindmap.sibling(self.cursor, -1, focus)
            elif key == curses.KEY_DOWN:
                self.cursor = mindmap.sibling(self.cursor, 1, focus)
            elif key in (CTRL_UP, "k"):
                self.move_up()
            elif key in (CTRL_DOWN, "j"):
                self.move_down()
            elif key == "+":
                self.expand()
            elif key == "-":
                self.collapse()
            elif key == "*":
                for node in ([focus, *focus.descendants()] if focus else self.tree.walk()):
                    node.expanded = True
            elif key == "f":
                focus = self.cursor
                focus.expanded = True
                left, top = 0, 0
            elif key == "u" and focus is not None:
                focus = focus.parent if focus.parent is not self.tree.root else None
                left, top = 0, 0
            elif key == "a":
                focus = None
                left, top = 0, 0
            elif key in ENTER:
                self.edit()
            elif key in ("o", CTRL_ENTER, ctrl("O")):
                self.add_sibling()
            elif key == ctrl("N"):
                self.add_child()
            elif key == ctrl("Z"):
                self.undo()
                return  # restored cursor may be outside the current focus
            elif key == ctrl("Y"):
                self.redo()
                return
            elif key == curses.KEY_F2 or key == ctrl("S"):
                self.save()
            elif key == curses.KEY_F4:
                self.toggle_math()
            elif key == curses.KEY_F5:
                self.toggle_math_style()
            elif key == curses.KEY_F6:
                self.theme_picker()
            elif key == ctrl("L"):
                self.follow_link()
                return  # link may lead to another document or outside focus
            elif key in ("/", ctrl("P")):
                self.search_view()
                return  # search may lead to another page or outside focus
            elif key in ("t", "@"):
                self.tags_view()
                return
            elif key in (curses.KEY_F12, "S"):
                self.saved_searches_view()
                return

    def help(self) -> None:
        lines = [f"Pines {__version__} keys (Up/Down scroll; any other key returns)"]
        lines += [f"  {keys:<12}{what}" for keys, what, _ in KEYS]
        lines += [""] + [f"  {line}" for line in EDIT_HELP]
        top = 0
        while True:
            self.screen.erase()
            height, _ = self.screen.getmaxyx()
            top = max(0, min(top, len(lines) - max(1, height)))
            for y, line in enumerate(lines[top:top + height]):
                self.put(y, 0, line, self.theme.attr("heading" if top + y == 0 else "normal"))
            self.place_caret(None, visible=False)
            self.refresh_screen()
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if key == curses.KEY_DOWN:
                top += 1
            elif key == curses.KEY_UP:
                top -= 1
            elif key == curses.KEY_NPAGE:
                top += max(1, height - 1)
            elif key == curses.KEY_PPAGE:
                top -= max(1, height - 1)
            else:
                return

    # -- input -----------------------------------------------------------------

    def read_key(self) -> Key | None:
        """The next key; None if there was none after all (a signal cut the
        wait short) or it was a key sequence that curses does not know."""
        try:
            key = self.screen.get_wch()
        except curses.error:
            return None
        if key == ctrl("R"):
            self.request_redraw()
            return None  # redraw the current view without interpreting an edit
        if key == curses.KEY_RESIZE:
            self.request_redraw()
        if key == ESC:
            pending = self.pending_escape()
            if pending:
                return MODIFIED_KEY_SEQUENCES.get("".join(pending))
        if isinstance(key, int):
            # The Linux console advertises Ctrl-Z as the suspend key (kspd).
            # In raw mode, Pines reserves that byte for undo. Do not remap
            # a distinct suspend key on terminals that use another sequence.
            if key == getattr(curses, "KEY_SUSPEND", None):
                with contextlib.suppress(curses.error, AttributeError):
                    if curses.tigetstr("kspd") == b"\x1a":
                        return ctrl("Z")
            # Some builds expose dedicated Ctrl-arrow constants (e.g. PDCurses).
            if key == getattr(curses, "CTL_UP", None):
                return CTRL_UP
            if key == getattr(curses, "CTL_DOWN", None):
                return CTRL_DOWN
            # Other builds decode the sequence to a terminfo extended key code.
            with contextlib.suppress(curses.error, ValueError):
                name = curses.keyname(key)
                if name in MODIFIED_KEY_NAMES:
                    return MODIFIED_KEY_NAMES[name]
        return key

    def pending_escape(self) -> list[str]:
        """Collect only already-arrived bytes after Esc; do not wait indefinitely.

        Recognize Ctrl+Enter and xterm-style Ctrl+Up/Down even when curses
        has not decoded them. Stop at a complete known sequence, leaving
        subsequent queued keys for the next read. A terminal sending the
        unmodified key code cannot be distinguished here.
        """
        self.screen.nodelay(True)
        result = []
        try:
            for _ in range(32):  # bound work even on hostile terminal input
                try:
                    key = self.screen.get_wch()
                except curses.error:
                    break
                result.append(key if isinstance(key, str) else "")
                if "".join(result) in MODIFIED_KEY_SEQUENCES:
                    break
        finally:
            self.screen.nodelay(False)
        return result

    def ask(self, question: str) -> str:
        """Show `question` on the status line; return the answer key, lowercased."""
        self.message = question
        key = None
        while key is None or key == curses.KEY_RESIZE:
            self.draw()
            # Modal choices must remain visible even if the notebook pathname
            # would consume the entire normal status line.
            height, width = self.screen.getmaxyx()
            if height >= 2:
                self.put(height - 2, 0, pad(clip(" " + question, width), width),
                         self.theme.attr("status"))
                self.refresh_screen()
            key = self.read_key()
        self.message = ""
        return key.lower() if isinstance(key, str) else ""

    def read_text(self, text: str, cancel_empty_left: bool = False) -> tuple[str, bool] | None:
        """Edit one bullet, offering non-mutating @tag and [[link]] completions.

        Tab accepts a suggestion, Up/Down choose it, Esc dismisses it first.
        Enter always commits the edited line, never an unwanted completion.
        """
        editor = LineEditor(text)
        catalog: completion.CompletionIndex | None = None
        dismissed: tuple[str, int, str, int] | None = None
        previous: tuple[str, int, str, int] | None = None
        selected = 0
        while True:
            context = completion.context_at(editor.text, editor.pos)
            signature = ((context.kind, context.start, context.prefix, editor.pos)
                         if context else None)
            if signature != previous:
                selected = 0
                previous = signature
            choices: list[completion.Suggestion] = []
            if context is not None and signature != dismissed:
                if catalog is None:
                    # No notebook scan for ordinary typing.  The scan is
                    # read-only, and does not create missing link targets.
                    pages = self.notebook_pages()
                    if pages is not None:
                        catalog = completion.CompletionIndex(pages, self.document_key)
                if catalog is not None:
                    choices = catalog.suggest(context)
            self.draw(editor, completions=choices, completion_selection=selected)
            key = self.read_key()
            if key is None or key == curses.KEY_RESIZE:
                continue
            if choices and key in (curses.KEY_UP, curses.KEY_DOWN):
                selected = ((selected + (-1 if key == curses.KEY_UP else 1))
                            % len(choices))
                continue
            if choices and key == "\t":
                assert context is not None
                picked = choices[selected]
                editor.replace(context.start, context.end, picked.replacement)
                dismissed = None
                previous = None
                continue
            if choices and key == ESC:
                dismissed = signature
                continue
            if key in ENTER:
                return editor.text, False
            if key == CTRL_ENTER:
                return editor.text, True
            if key == ESC or (cancel_empty_left and key == curses.KEY_LEFT
                              and not editor.text):
                return None
            if key == ctrl("C"):
                self.clipboard = None
                self.clipboard_text = editor.text
                self.message = "Copied entire line (Pines internal clipboard)."
                continue
            if key == ctrl("V"):
                if self.clipboard_text is None:
                    self.message = "Nothing to paste; Ctrl+C copies the current line."
                else:
                    editor.insert(self.clipboard_text)
                    self.message = "Pasted text at the caret."
                continue
            editor.handle(key)


    # -- output ----------------------------------------------------------------

    def request_redraw(self) -> None:
        """Force the next refresh to repaint physical cells, not just differences."""
        self._redraw_requested = True

    def refresh_screen(self) -> None:
        """Present the prepared frame. A full repaint resynchronizes stale cells.

        erase() only clears the desired window contents; refresh() normally
        compares that image with curses' cached physical screen. On Windows
        always invalidate that cache, including in modal views. On POSIX use
        the normal incremental update unless the user asks for a repaint or
        the terminal size changes.
        """
        if self._full_repaint or self._redraw_requested:
            self.screen.clearok(True)
        self.screen.refresh()
        self._redraw_requested = False

    def draw(self, editor: LineEditor | None = None,
             completions: list[completion.Suggestion] | None = None,
             completion_selection: int = 0) -> None:
        """Repaint the screen; with an `editor`, the cursor row shows it."""
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        rows_on_screen = max(0, height - 2)  # the last two lines: status and hints
        self.page = max(1, rows_on_screen - 1)
        caret = None  # where the terminal cursor goes
        if self.cursor is None:
            self.put(0, 0, "Empty outline: press Enter or o to add a node.", self.theme.attr("hint"))
        elif rows_on_screen:
            rows = self.rows()
            self.scroll_to(rows.index(self.cursor), len(rows), rows_on_screen)
            for y, node in enumerate(rows[self.top:self.top + rows_on_screen]):
                if node is not self.cursor:
                    self.draw_node(y, node, width, selected=False)
                elif editor is None:
                    caret = self.draw_node(y, node, width, selected=True)
                else:
                    caret = self.draw_editor(y, node, width, editor)
        if height >= 2:
            flags = (" [+]" if self.dirty else "") + ("" if self.math else " [LaTeX]")
            status = clip(f" {self.title}{flags}   {self.message}", width)
            self.put(height - 2, 0, pad(status, width), self.theme.attr("status"))
        hint = NAV_HINT.format(view=F4_VIEW[self.math], style=F5_VIEW[self.math_style]) if editor is None else EDIT_HINT
        self.put(height - 1, 0, clip(hint, width - 1), self.theme.attr("hint"))
        if editor is not None and completions:
            self.draw_completions(completions, completion_selection, caret)
        self.place_caret(caret, visible=editor is not None)
        self.refresh_screen()

    def draw_completions(self, choices: list[completion.Suggestion], selected: int,
                         caret: tuple[int, int] | None) -> None:
        """Show a small list above/below the edit row, never over the caret."""
        height, width = self.screen.getmaxyx()
        if width < 9 or height < 4 or caret is None:
            return
        y = caret[0]
        above, below = y, max(0, height - 3 - y)
        space = max(above, below)
        room = min(5, len(choices), space)
        if room <= 0:
            return
        top = max(0, min(selected, len(choices) - room))
        start_y = y + 1 if below >= room else y - room
        for i in range(top, top + room):
            label = ("> " if i == selected else "  ") + choices[i].label
            self.put(start_y + i - top, 0, pad(clip(label, width), width),
                     self.theme.attr("selected" if i == selected else "status"))

    def scroll_to(self, index: int, count: int, height: int) -> None:
        """Scroll so that row `index` is on screen, if possible SCROLL_MARGIN rows
        away from the edges."""
        margin = min(SCROLL_MARGIN, (height - 1) // 2)
        self.top = max(min(self.top, index - margin), index + margin - height + 1)
        self.top = max(0, min(self.top, count - height))

    def draw_node(self, y: int, node: Node, width: int, selected: bool) -> tuple[int, int]:
        """One row: indentation, bullet, checkbox, text. Returns the bullet's position."""
        x = indentation(node, width)
        bullet_role = "selected" if selected else "bullet"
        self.put(y, x, bullet(node, selected), self.theme.attr(bullet_role) | self.bullet_attr)
        priority = priority_of(node.text) if node.status is Status.TODO else UNTAGGED
        role = ("selected" if selected else "done" if node.status is Status.DONE
                else "priority_" + priority if priority in PRIORITIES
                else "heading" if node.children else "normal")
        style = self.theme.attr(role)
        if node.children:
            style |= curses.A_BOLD
        parts = links.display_parts(node.text)
        if not any(is_link for _, is_link in parts):
            self.put(y, x + 1, clip(" " + BOXES[node.status] + self.shown(node.text), width - x - 1), style)
        else:
            # Keep link labels underlined even in monochrome and selected rows.
            col = x + 1
            segments = [(" " + BOXES[node.status], False)] + [
                (self.render_text(part), is_link) for part, is_link in parts]
            for part, is_link in segments:
                if col >= width:
                    break
                self.put(y, col, part, style | (curses.A_UNDERLINE if is_link else 0))
                col += text_width(part)
        return y, x

    def shown(self, text: str) -> str:
        """Node text as the outline and the action list show it: math spans
        rendered (unless F4 switched to LaTeX source), control characters
        replaced. The editor always works on the text itself."""
        return "".join(self.render_text(part) for part, _ in links.display_parts(text))

    def render_text(self, text: str) -> str:
        if self.math:
            text = mathrender.render_math(text, self.screen.encoding, style=self.math_style)
        return printable(text)

    def draw_editor(self, y: int, node: Node, width: int, editor: LineEditor) -> tuple[int, int]:
        """The cursor row while its text is edited. Returns the caret's position."""
        x = indentation(node, width)
        box = " " + BOXES[node.status]
        self.put(y, x, bullet(node, True), self.theme.attr("bullet") | self.bullet_attr)
        self.put(y, x + 1, box, self.theme.attr("editor"))
        field = x + 1 + len(box)
        shown, column = editor.view(width - field)
        self.put(y, field, pad(shown, width - field), self.theme.attr("editor"))
        return y, field + column

    def put(self, y: int, x: int, text: str, attr: int = curses.A_NORMAL) -> None:
        """Write `text` at (y, x), cut off at the window's right edge."""
        height, width = self.screen.getmaxyx()
        if 0 <= y < height and 0 <= x < width:
            encoding = self.screen.encoding  # show "?" for what the terminal cannot
            text = clip(text, width - x, mark="").encode(encoding, "replace").decode(encoding)
            with contextlib.suppress(curses.error):  # raised for the bottom-right cell
                self.screen.addstr(y, x, text, attr)

    def place_caret(self, position: tuple[int, int] | None, visible: bool) -> None:
        """Move the terminal cursor to `position` and show or hide it. A hidden
        cursor still marks the row, for terminals that cannot hide it."""
        with contextlib.suppress(curses.error):  # before initscr, or not supported
            curses.curs_set(1 if visible else 0)
        if position is not None:
            with contextlib.suppress(curses.error):  # off screen in a tiny window
                self.screen.move(*position)


class LineEditor:
    """A one-line text field: the text, a caret, and horizontal scrolling."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = len(text)  # caret, as an index into text
        self.offset = 0  # index of the first character on screen
        self._undo: list[tuple[str, int]] = []
        self._redo: list[tuple[str, int]] = []
        self._group: str | None = None

    def _checkpoint(self, group: str) -> None:
        """Coalesce consecutive typing/backspaces; paste and stamps stand alone."""
        if self._group != group or group not in ("typing", "backspace"):
            self._undo.append((self.text, self.pos))
            del self._undo[:-100]
        self._redo.clear()
        self._group = group

    def undo(self) -> None:
        self._group = None
        if self._undo:
            self._redo.append((self.text, self.pos))
            self.text, self.pos = self._undo.pop()

    def redo(self) -> None:
        self._group = None
        if self._redo:
            self._undo.append((self.text, self.pos))
            self.text, self.pos = self._redo.pop()

    def insert(self, text: str, group: str = "paste") -> None:
        """Insert raw source; undo pastes and date/time inserts as one step."""
        if not text:
            return
        self._checkpoint(group)
        self.text = self.text[:self.pos] + text + self.text[self.pos:]
        self.pos += len(text)

    def replace(self, start: int, end: int, value: str) -> None:
        """Replace a completion token as one reversible edit operation."""
        if not 0 <= start <= end <= len(self.text):
            raise ValueError("Invalid edit span")
        self._checkpoint("completion")
        self.text = self.text[:start] + value + self.text[end:]
        self.pos = start + len(value)

    def handle(self, key: Key | None) -> None:
        """Apply one key press. Keys without a meaning here are ignored."""
        text, pos = self.text, self.pos
        if key == ctrl("Z"):
            self.undo()
        elif key == ctrl("Y"):
            self.redo()
        elif isinstance(key, str) and printable(key) == key:  # printable character
            self.insert(key, group="typing")
        elif key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            if pos:
                self._checkpoint("backspace")
                self.text, self.pos = text[:pos - 1] + text[pos:], pos - 1
        elif key == curses.KEY_DC:
            if pos < len(text):
                self._checkpoint("delete")
                self.text = text[:pos] + text[pos + 1:]
        elif key == curses.KEY_LEFT:
            self._group = None
            self.pos = max(0, pos - 1)
        elif key == curses.KEY_RIGHT:
            self._group = None
            self.pos = min(len(text), pos + 1)
        elif key in (curses.KEY_HOME, ctrl("A")):
            self._group = None
            self.pos = 0
        elif key in (curses.KEY_END, ctrl("E")):
            self._group = None
            self.pos = len(text)
        elif key == ctrl("D"):
            self.insert(date.today().isoformat(), group="date")
        elif key == ctrl("T"):
            stamp = format_timestamp(datetime.now().astimezone())
            # Keep the stamp distinct from adjacent prose, including when
            # inserted into the middle of an existing node.
            if self.pos and not self.text[self.pos - 1].isspace():
                stamp = " " + stamp
            if self.pos < len(self.text) and not self.text[self.pos].isspace():
                stamp += " "
            self.insert(stamp)

    def view(self, width: int) -> tuple[str, int]:
        """What shows in a field `width` cells wide, and the caret's column.
        Scrolls sideways just enough to keep the caret in the field."""
        width = max(1, width)
        if self.pos < self.offset:  # caret left of the field: scroll left to it
            self.offset = self.pos
        elif text_width(self.text[self.offset:self.pos]) >= width:  # caret right of it
            self.offset, used = self.pos, 0  # put the caret in the last column
            while self.offset and used + cell_width(self.text[self.offset - 1]) < width:
                self.offset -= 1
                used += cell_width(self.text[self.offset])
        column = text_width(self.text[self.offset:self.pos])
        return clip(printable(self.text[self.offset:]), width, mark=""), column


def action_rows(items, show: Callable[[str], str] | None = None,
                include_page: bool = False):
    """Rows for the action dashboard: headers plus selectable item rows.
    `show` turns node text into display text (default: printable); it is
    applied to each node's text separately, so a math span never runs
    across two nodes."""
    show = show or printable
    rows = []
    for priority in (*PRIORITIES, UNTAGGED):
        group = [item for item in items if item.priority == priority]
        if not group:
            continue
        rows.append(("header", None, priority.upper()))
        for item in group:
            path = " / ".join(show(part) for part in item.path if part)
            where = f"  < {path}" if path else ""
            label = show(item.text) if item.text else "(empty action)"
            origin = (f"[{Path(item.document_key).name}] "
                      if include_page and hasattr(item, "document_key") else "")
            rows.append(("item", item.node, f"  [ ] {origin}{label}{where}"))
    return rows


# -- text measurement ---------------------------------------------------------

_CONTROLS = {code: "?" for code in [*range(32), *range(127, 160)]}
_CONTROLS[ord("\t")] = " "


def printable(text: str) -> str:
    """`text` with control characters, which a terminal would act on, replaced."""
    return text.translate(_CONTROLS)


def cell_width(char: str) -> int:
    """Terminal cells taken by `char`: 0 for combining marks, 2 for wide
    East Asian characters and most emoji, else 1 (roughly wcwidth)."""
    if unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def text_width(text: str) -> int:
    return sum(map(cell_width, text))


def clip(text: str, width: int, mark: str = "…") -> str:
    """`text` cut to at most `width` cells, ending in `mark` if anything was cut."""
    if text_width(text) <= width:
        return text
    room = width - text_width(mark)
    if room < 0:
        return ""
    kept, used = [], 0
    for char in text:
        used += cell_width(char)
        if used > room:
            break
        kept.append(char)
    return "".join(kept) + mark


def slice_cells(text: str, start: int, width: int) -> str:
    """A horizontally scrolled Unicode row; never cut a wide character in two."""
    used, out = 0, []
    for char in text:
        w = cell_width(char)
        if w == 0:
            if out and used > start:
                out.append(char)
            continue
        end = used + w
        if used >= start and end <= start + width:
            out.append(char)
        elif used < start < end:
            out.append(" " * (end - start))
        elif end > start + width:
            break
        used = end
    return "".join(out)


def pad(text: str, width: int) -> str:
    """`text` followed by spaces up to `width` cells."""
    return text + " " * (width - text_width(text))


def indentation(node: Node, width: int) -> int:
    """Columns left of the bullet: INDENT per level, except that rows too deep
    for the window line up where MIN_TEXT columns remain, so they stay on screen."""
    return min(INDENT * node.depth, max(0, width - MIN_TEXT))


def bullet(node: Node, selected: bool) -> str:
    """"+" folded, "-" unfolded, "*" leaf; blank for an empty plain leaf (a
    blank line in the file) unless the cursor is on it."""
    if node.children:
        return "-" if node.expanded else "+"
    return "*" if node.text or node.status is not Status.NONE or selected else " "
