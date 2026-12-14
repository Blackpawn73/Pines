# Pines: design notes

Pines reimplements the core of Tines as a small Python 3 program. This file
records what Tines does, what Pines keeps, where it deviates and why, and what
was left out on purpose. Names in `code` refer to the Tines source tree unless
they are Pines names. Section 10 covers the LaTeX mathematics added in
version 0.3.

## 1. Tines, surveyed

The analysed tree is Tines 1.11 (its README says 1.11.1, its `VERSION` file
1.11.0), a fork of hnb. It is 12,004 lines of C: 10,953 in `src/` and 1,051
in `libcli/`, not counting a 130-line copy of the libcli headers in
`include/` and the 38-line `util/asc2c.c`.

| Subsystem | Main files | Lines |
|---|---|---:|
| Data model and tree commands | `node.c`, `tree.c`, `tree_misc.c`, `tree_todo.c`, `tree_sort.c`, `expanded.c`, `clipboard.c`, `state.c`, `mark.c`, `search.c`, `path.c` | 2,741 |
| File formats | `file.c`, `file_ascii.c`, `file_hnb.c`, `file_xml.c`, `file_opml.c`, `file_html.c`, `file_ps.c`, `file_binary.c`, `file_help.c`, `file_copy.c`, `xml_tok.c`, `autosave.c` | 3,096 |
| User interface | `evilloop.c`, `ui_draw.c`, `ui_edit.c`, `ui_binding.c`, `ui_overlay.c`, `ui_menu.c`, `ui_style.c`, `ui_cli.c`, `ui.c`, `query.c` | 3,377 |
| Command language, configuration, extras | `libcli/`, `tines.c`, `prefs.c`, `cli_macro.c`, `statcmds.c`, `actions.c`, `spell.c`, `cal.c`, `sigs.c`, `tokenizer.c`, `util_string.c` | 2,790 |

Every user action is a libcli command: 102 are registered with
`cli_add_command`. Keys are bound to command strings in `~/.tinesrc`; the
default, `doc/tinesrc` (683 lines), defines 13 binding contexts, among them
`main`, `nodeedit`, `lineedit`, `confirm`, `quitsave`, `grab` and `search`.
The native file format is hnb XML (default file `~/.tines`); ASCII, OPML,
HTML, PostScript and a binary format are import/export options.

Pines 0.1 was 914 lines of Python (600 without docstrings, comments and
blank lines) in five modules. With the action list (0.2) and math rendering
(0.3) it is 1,966 lines (1,360) in seven modules, plus 1,337 lines of tests.

## 2. Core concepts

### 2.1 Node and tree

**Tines.** A `Node` (`tree.h`) has four pointers: `up` and `down` to its
siblings, `left` to its parent, `right` to its first child. Flags
(`F_hidden`, `F_readonly`, `F_temp`, `F_expanded`, `F_visible`) and a list of
string attributes complete it; the text is the attribute `text`. There is no
root object: the top level is a sibling chain, so an empty document needs a
placeholder node flagged `F_temp`, and `node_remove` inserts one when the
last node goes.

**Pines.** `Node` is a dataclass: `text`, `status`, `expanded`, a `children`
list and a `parent` link. `Tree` owns an invisible root whose children are
the top level, so an empty outline is a root without children and every
structural edit is a list operation. `Node.insert` refuses to create a cycle.
Nodes compare by identity. All traversals are iterative, so depth is not
limited by Python's recursion limit (tested at 2,000 levels).

### 2.2 Visible traversal

**Tines.** `node_recurse_visible` (`tree.c`) walks the tree through
`F_expanded` nodes; `node_forced_up` and `node_forced_down` (`evilloop.c`)
move the cursor. Right steps onto the first child without setting
`F_expanded`: the branch shows because the cursor is inside it. Left goes to
the parent without folding anything. `ui_draw.c` keeps the cursor
`KEEPLINES` (5) rows away from the window edges.

**Pines.** `Tree.visible(focus)` lists the rows top to bottom; a node's
children are shown if it is expanded *or* is an ancestor of `focus`. That
single rule reproduces the Tines behaviour: the path to the cursor is always
open, and a branch entered with Right folds away again when the cursor
leaves it. Up, Down, PgUp, PgDn, Home and End index into this list; the view
keeps a margin of 5 rows as Tines does.

### 2.3 Insert

**Tines.** `insert_below` adds a sibling after the cursor (Ins, ^O; ^B
inserts above). Right on a leaf creates an `F_temp` child that becomes real
once it gets text, and printable keys in the main view feed a type-ahead
buffer that jumps to a matching sibling or creates a temporary node.
`insert_below` makes the new node a todo item when its *parent* is one.

**Pines.** `Tree.insert_sibling` (Ins, ^O) and `Tree.insert_child` (^N, or
Right on a leaf) create a real node and open the editor on it at once; Esc
removes it again and restores the parent's fold state. New children of a
checkbox item get an unticked checkbox, as in Tines; a new sibling gets one
when the node it follows has a checkbox, the way a checklist continues in a
text editor. There are no temporary
nodes and no type-ahead: an unbound key shows a hint instead. Temporary nodes
are what forced the "evil workaround" branches into Tines' command
functions; an explicit editor makes them unnecessary.

### 2.4 Delete

**Tines.** `remove` (Del) asks first if the node has children;
`node_remove` then returns the node above, else the one below, else the
parent.

**Pines.** The same question; the cursor then goes to the next sibling, else
the previous one, else the parent. Like deleting a line in a text editor,
the cursor stays on the same row.

### 2.5 Indent and outdent

**Tines.** Two sets of commands exist. `indent` and `outdent` (`>`, `<`)
move the node *and all the siblings after it* one level (`tree_misc.c`);
`movenode left|right|up|down` (Shift+arrows) moves one node.

**Pines.** Tab or `>` and Shift-Tab or `<` move one node with its subtree,
like `movenode right|left`. Indent makes the node the last child of the
sibling above and unfolds that sibling, so the node stays in view; outdent
places it right after its parent. Single-node moves are what Tab and
Shift-Tab do in current outliners, and outdent then undoes indent for a last
child. Moving up and down is not in the MVP.

### 2.6 Checkboxes (todo and done)

**Tines.** Attributes `type="todo"` and `done="yes"|"no"` (`tree_todo.c`).
`toggle_todo` (^T) adds or removes them; `toggle_done` (^D) does nothing
unless the node is a todo item. `node_calc_complete` computes completion
percentages recursively for the display; the code that would update parents
(`node_update_parents_todo`) is compiled out with `#if 0`.

**Pines.** `Status` is an enum, `NONE`, `TODO` or `DONE`, with the same two
toggles; ^D on a plain node explains that ^T adds a checkbox. No
percentages.

### 2.7 Expand and collapse

**Tines.** `expand` and `collapse` (`+`, `-`) set or clear `F_expanded` on
the current node (`expanded.c`), with options such as `--all` and
`--subtree`.

**Pines.** `+` and `-` on the current node only; folding does not mark the
outline as changed. Fold state lives in memory and is not saved, so a file
always opens folded.

### 2.8 File format

**Tines.** hnb XML is the native format; `file_ascii.c` imports and exports
tab-indented text. Its exporter has code for `[X]` and `[ ]` checkboxes, but
it is compiled out with `#if 0`. The importer has three flaws. It strips
trailing CR/LF in a loop that reads `cdata[-1]` once a blank line is empty.
It reads with `fgets` into a 4,096-byte buffer, so a longer line becomes
several nodes. And `import_node_text` goes at most one level deeper per line,
so lines several tabs deeper than their predecessor nest one level per line.

**Pines.** One format, the Tines ASCII format with the checkbox markers
switched back on; `textfile.py`'s docstring is the specification. Compared
with Tines' importer:

- A line of any length is one node. A line nested deeper than the level
  below its predecessor becomes that line's child; lines at the same depth
  are siblings.
- A marker is `[ ]`, `[x]` or `[X]` followed by a space or the end of the
  line. So `[1] ref` stays text, and `[x]` alone is a done item without text.
  `[x]` is written.
- `\n`, `\r\n` and `\r` are read, `\n` is written; UTF-8, byte order mark
  ignored.
- Round trip: `loads(dumps(tree))` rebuilds the texts, checkboxes and shape
  of any tree that `dumps` accepts. `dumps(loads(text)) == text` for a file
  in canonical form. `dumps` raises `ValueError` rather than write text that
  would not read back: a line break, or a plain text starting with a tab.
  Plain text that starts with a marker is the one case that reads back
  differently, as a checkbox item. The UI turns a typed marker into a
  checkbox at once, so it cannot produce either case.
- Saving is atomic: a temporary file in the same folder is written,
  `fsync`ed and renamed over the target with `os.replace`. The file mode is
  kept and a symlink is followed. A failed save leaves the old file
  untouched. Tines instead offers autosave and a rescue file
  (`<file>_tines_rescue`), which Pines does not have.

### 2.9 User interface and keys

**Tines.** curses in raw mode, so ^C, ^Q, ^S and ^Z arrive as keys. `evilloop.c`
reads a key, looks up its binding in the current context (`ui_binding.c`)
and runs the command string through libcli. `ui_draw.c` draws the rows
following `display_format` (`"i4- d"`): 4 columns per level; `*` for a leaf,
`+` for a folded parent, `-` for an unfolded one. A todo checkbox *replaces*
the bullet, so a todo item's fold state is not visible.

**Pines.** Also raw mode. One table, `KEYS` in `ui.py`, maps keys to `App`
methods and generates the help screen; there is no command language. Rows
show the bullet *and* the checkbox (`- [ ] text`). The status line shows the
file name, `[+]` for unsaved changes, and one message; the last line shows
key hints. Keys against the defaults in `doc/tinesrc`:

| Key | Tines | Pines |
|---|---|---|
| arrows, PgUp, PgDn, Enter, Ins, ^O, Del, `+`, `-`, ^T, ^D, F2 | move, edit, add below, delete, fold, checkbox, save | same |
| Home / End | go to the top / unbound | first row / last row |
| `>` `<` | move the node and the siblings after it | move one node |
| Tab / Shift-Tab | complete the type-ahead / unbound | indent / outdent |
| ^N | unbound | add a child |
| ^S | save undo state, then sort | save |
| ^Q | quit, asking to save | same |
| ^C / ^X / ^V | copy / cut / paste | quit / unbound / unbound |
| ^Z | undo | unbound |
| Shift+arrows, ^G | move a node | unbound |
| Esc | menu | nothing; in the editor, cancel |
| F1 / `?` | status hints / unbound | help screen |
| F3 / F4 | text node / unbound | action list (0.2) / math rendered or LaTeX source (0.3) |
| ^F, ^E, ^L, ^A, F5, F6, F9, F10 | search, export, import, action, command line, spelling, menu, user menu | unbound |

The changed bindings follow current conventions (Tab indents, ^S saves, ^C
quits), since the Tines meanings belong to features Pines does not have.

## 3. MVP and the rest

| Area | In Pines 0.1 | Left for later |
|---|---|---|
| Model | node tree, invisible root, visible rows with cursor peeking | node attributes, readonly and hidden nodes |
| Navigation | rows, parent, first child, pages, first and last | search, marks, type-ahead jumps |
| Editing | edit text, add sibling or child, delete, indent, outdent | move up/down, insert above, cut/copy/paste, undo, split/join, sort |
| Folding | fold and unfold one node | all/subtree variants, saved fold state |
| Checkboxes | add/remove, tick/untick, inherited on insert | completion percentages, sizes |
| Files | tab-indented text with checkboxes, atomic save | hnb/XML, OPML, HTML, PostScript, binary, autosave, rescue file |
| UI | fixed key table, help screen, status line, save prompt | `.tinesrc`, bindings, macros, styles, menus, command line |

## 4. Architecture

```
__main__.py   parses arguments, loads the file, checks the terminal
   |
   +--> ui.py         App: state + one method per action; KEYS table;
   |       |          LineEditor; text measuring. Only module using curses.
   |       +--------> mathrender.py  LaTeX math -> Unicode, for display only
   |       +--------> actions.py     action items (F3): a view over the tree
   |       v
   +--> textfile.py   loads/dumps (text <-> Tree), load/save (files)
           |
           v
        model.py      Node, Status, Tree: structure and edits, no I/O
```

Dependencies point one way, down the diagram. `__main__` imports `ui` only
after the file is loaded, so `import pines` and the file functions work
without curses.

- **model.py** has no I/O. `Tree` offers `walk`, `visible`, `insert_sibling`,
  `insert_child`, `delete`, `indent` and `outdent`; `Node` holds the checkbox
  toggles and the linking primitives (`insert`, `append`, `detach`).
- **textfile.py** holds the format: `split_checkbox`, `loads` (a stack of
  open nodes, one pass), `dumps`, and `load` and `save`.
- **ui.py** has three parts. `App` holds the tree, cursor, scroll offset,
  unsaved-changes flag and message, and has one method per key. `draw()`
  repaints everything from that state each time, and curses sends only the
  differences. `LineEditor` is plain logic, independent of curses and tested
  directly.
- **actions.py** (0.2) collects open checkbox nodes and their `#urgent`,
  `#high`, `#medium` or `#low` tags for the F3 view.
- **mathrender.py** (0.3) turns node text into display text. It imports
  nothing from Pines: no tree, no curses (section 10).

Invariants the tests rely on:

- Every node except the root appears exactly once in its parent's
  `children`, and the tree has no cycles.
- The cursor is `None` exactly when the outline is empty; otherwise it is in
  `tree.visible(cursor)`.
- Rows never extend past the right edge. Indentation is capped at
  `width - 20` columns, so deep rows line up there instead of running off
  the screen.

Cost: each key press recomputes the visible rows in O(n) time, where n is
the number of visible nodes, and `depth` walks up the tree. Measured with
Python 3.12 on 50,000 nodes (500 × 100, all unfolded): loading takes 64 ms,
`dumps` 35 ms, and a key press with redraw about 7 ms. Tines' pointers make
one step O(1), but at these sizes the difference cannot be seen.

## 5. Smaller decisions

- **Typed markers.** Typing `[ ] ` or `[x] ` at the start of a text sets the
  checkbox, exactly as loading the saved line would, so what is on screen is
  what comes back from the file.
- **Unknown key sequences.** curses reports a sequence it does not know (for
  example Alt+Backspace, ESC DEL) as Esc plus the bytes that follow it. Pines
  drops such a burst instead of treating it as Esc, which would cancel an
  edit and, for a new node, lose the typed text. `ESCDELAY` is set to 25 ms,
  down from curses' default of 1 s, so a real Esc acts at once.
- **Terminal text.** Control characters are drawn as `?`, and tabs as a
  space. Cell widths come from `unicodedata`: 2 for wide East Asian
  characters and most emoji, 0 for combining marks. The editor scrolls
  sideways by cells and keeps the caret visible. Characters the terminal's
  encoding cannot show are drawn as `?`; the file keeps them.
- **Cursor.** The hidden terminal cursor is parked on the selected bullet,
  for screen readers and for terminals that cannot hide it.
- **Command line.** `pines [FILE]`, with `~/.pines.txt` as the default in the
  way `~/.tines` is Tines'. It refuses to start when stdin or stdout is not a
  terminal, or when `$TERM` is unknown, with a one-line error rather than a
  traceback.

## 6. Left out on purpose

- **Editing:** move up and down (`movenode`, Shift+arrows, ^G grab), insert
  above (^B), Tines' block indent and outdent, cut (`clipboard.c`), split and join (^S and ^J in the node
  editor), word movement, type-ahead jumping, creating and completing, sort
  (`tree_sort.c`), search (`search.c`), marks (`mark.c`), wrapped or
  multi-line text.
- **Structure:** completion percentages and sizes (`tree_todo.c`), expand
  and collapse for all nodes or a subtree, saved fold state, arbitrary
  attributes, readonly and hidden nodes, text-type nodes (F3).
- **Files:** hnb XML, generic XML, OPML, HTML, PostScript and binary
  formats; the help file; autosave and the rescue file (`autosave.c`).
- **Configuration and commands:** `~/.tinesrc`, bindable keys and contexts,
  macros (`cli_macro.c`), styles and colours (`ui_style.c`),
  `display_format`, the libcli language and its command line (F5), menus
  (`ui_menu.c`), statistics (`statcmds.c`).
- **Extras:** spell checking (`spell.c`), calendar (`cal.c`), actions such
  as opening URLs or mail (`actions.c`), signal handling and suspend
  (`sigs.c`).

## 7. Known limitations

- Pasting is not special-cased (no bracketed paste, as in Tines): a line
  break in pasted text acts as Enter, and the rest of the paste is read as
  keys.
- Undo/redo was added in v0.4.4 (a bounded, session-only journal using
  identity-preserving tree patches); there is no general timed autosave.
  Navigation between pages auto-saves, and writes remain atomic.
- While editing, only the editor keys work: finish with Enter or Esc before
  saving or quitting. ^Z does not suspend.
- Cell widths approximate `wcwidth`; emoji sequences joined with ZWJ and some
  symbols may be measured differently by a given terminal.
- Rows more than (width − 20) / 4 levels deep line up in one column.
- Windows requires the standard UTF-8-enabled windows-curses wheels.
  As of v0.4.8, the curses window encoding is explicitly set to UTF-8 on
  Windows; simulated startup tests cover the fix. The user confirmed math
  displays on Windows, but reported leftover glyphs after redraw. As of
  v0.4.9 all views force a full physical repaint on Windows. Ctrl-R and
  resize request a repaint on POSIX too; normal POSIX refresh remains
  incremental. The Windows workaround is not yet verified natively.
- Math rendering has its own limits, listed in section 10.6.

## 8. Testing

`python3 -m unittest discover -v` runs 177 tests in about 0.6 s (Python
3.13). The 0.1 and 0.2 tests are unchanged:

- **`test_model.py` (32):** parent links, depth, walk order, visible rows
  with folding and cursor peeking, inserts including checkbox inheritance,
  delete and where the cursor goes, indent and outdent including subtree
  moves and no-op cases, the toggles, cycle rejection, and 2,000-level
  nesting.
- **`test_textfile.py` (32, plus the `split_checkbox` doctests):** depth
  from tabs, markers, over- and under-indentation, blank lines, verbatim
  text, line endings, empty input, exact round trips, the `ValueError`
  cases, fold state not saved, and on disk: atomic replacement, kept file
  mode, symlinks, failed saves, byte order marks, and the tutorial.
- **`test_ui.py` (58):** the real `App` driven by scripted keys against a
  fake screen. It covers editing, adding, deleting with confirmation,
  cancelling, typed markers, folding and peeking, paging, deep rows on a
  narrow screen, the save and quit questions, failed saves, the help
  screen, unknown key sequences, text measuring and clipping, the line
  editor on wide and very long text, the action list and date insertion
  (0.2), and math in the outline and the action list (0.3, section 10.7).
- **`test_actions.py` (4):** priority tags, tag removal, which items are
  collected, and their order.
- **`test_mathrender.py` (49, plus the module doctest):** section 10.7.

The terminal behaviour was also checked by hand. Pines ran under a real
pseudo-terminal (`TERM=xterm-256color`) driven with xterm key sequences, and
its output was interpreted by a small VT100 emulator that is not shipped. The
runs covered sizes 24×80, 10×40, 8×40 and 3×12, resizing (including while
editing), CJK and emoji text, `LANG=C`, ^C, and an unknown escape sequence
during an edit. The saved files were compared byte for byte.

## 9. Possible next steps

1. Undo, as snapshots of `dumps()` output plus the cursor's path; the round
   trip makes a snapshot exact for everything but folds.
2. Move a node up and down (Shift+Up and Shift+Down): list swaps in `Tree`.
3. Search (^F) over `Tree.walk()`.
4. Cut (copy/paste of subtrees arrived in v0.3.2).
5. Expand and collapse all.
6. Autosave to a rescue file, and bracketed paste that turns pasted lines
   into nodes.
7. OPML import and export as a separate module with the same
   `loads`/`dumps` shape as `textfile.py`.
8. Math: see section 10.8.

## 10. Version 0.3: LaTeX mathematics

Node text may contain LaTeX between `$...$`, `\(...\)` or `$$...$$`. The
outline and the action list show it as Unicode on the node's one row; the
editor and the file keep the source; F4 switches the whole view between the
two. The goal is readable linear mathematics in an ordinary terminal, not a
TeX engine.

### 10.1 Backend: a restricted parser instead of pylatexenc

pylatexenc was evaluated first (December 2026). It is not installed in the
build environment and the package index cannot be reached from it, so the
facts below come from its PyPI page and documentation rather than from
running it:

- The stable release is 2.11 (25 July 2026; 2.10 dated from April 2021).
  3.0b2 (28 July 2026) is a pre-release, and its documentation warns that
  the new APIs may still change.
- In 2.x, `latex2text`'s `math_mode` is `text`, `with-delimiters`,
  `verbatim` or `remove`. `text` converts math "to text like the rest", with
  nothing specific for fractions or scripts.
- 3.0's new default `math_mode='fancy'` does render Unicode scripts and
  `numerator/denominator` fractions. However, it sets letters in
  mathematical italic by default (characters outside the Basic Multilingual
  Plane, which its documentation warns may show as boxes), and the
  documentation does not say what happens to unknown macros or parse errors.
- The parser is tolerant by design. The documentation says latexwalker "is
  NOT a replacement for a full LaTeX engine" and was originally written to
  extract text for indexing. The `latex2text` command tolerates syntax
  errors by default. The 3.0 notes describe the earlier behaviour, and how
  to restore it, as accepting unknown macros and assuming they take no
  arguments.

Pines needs the opposite policy: show a formula only when every part of it
is understood. With pylatexenc, Pines would still have to whitelist every
node, write the grouping and parenthesization rules and map scripts, which
is most of `mathrender.py`. On top of that it would gain a dependency (in
pre-release, for the useful math mode) that could not be tested here. A
recursive-descent parser for the accepted subset is about 300 lines and
fails closed by construction: whatever is not in its tables raises
`Unsupported`. Pines stays standard-library only and runs on Python 3.9 and
later. It does not implement LaTeX; it recognizes a fixed subset.

### 10.2 Delimiters

`find_math` scans a node's text once, left to right, and reads unescaped
runs of dollars and `\(`/`\)` as tokens. A dollar or parenthesis after an
odd number of backslashes is escaped; after an even number, the backslashes
escape each other.

- Two dollars are always display math, never two inline delimiters. Three
  or more dollars are text. `$x$$y$` therefore stays text; `$x$ $y$` and
  `\(x\)\(y\)` work.
- One dollar follows Pandoc's rule for prices. The opening `$` must have a
  non-space after it. The closing `$` is the next unescaped dollar of any
  kind; it must have a non-space before it and no digit after it. If it
  fails, the opening `$` is text and the scan goes on from the next token.
  `Costs $5 and $10` stays text, and `I paid $5 for a $\alpha$-particle`
  renders only the α.
- `\(...\)` closes at the next `\)`; a nested `\(` makes the outer one text.
- Spans with only white space inside are not math, and a node's text is
  scanned on its own, so no span runs into another node.

The README recommends `\(...\)` wherever a dollar could be a price.

### 10.3 Grammar and rendering

The grammar is in the module docstring of `mathrender.py`. It covers atoms
(characters, numbers, symbol commands, function names, braced groups),
scripts with TeX's one-token argument rule, `\frac`, `\sqrt` (index 2, 3 or
4), accents, `\mathbf`, `\mathbb`, `\mathcal`, `\mathrm`, `\text`,
`\operatorname`, `\left`/`\middle`/`\right`, `\big`..., `\bra`, `\ket` and
`\braket{a|b}`. The parser builds the rendering as it goes: each piece is a
`_Box` with its text, its TeX atom class and a *shape* (single symbol,
number, word, enclosed, scripted, root, fraction, differential, product,
other). The shape decides where parentheses are needed:

- **Spacing** follows the TeX table between atom classes (TeXbook,
  chapter 17), including the rule that turns a binary operator without a
  left operand into a unary one. A medium or thick space becomes one column.
  A thin space becomes one column only next to an operator (`sin x`) or
  after punctuation (`a, b`). Scripts and fraction parts are set tight, as
  in inline TeX. Source spaces are ignored, as TeX ignores them.
- **Scripts** use Unicode super/subscript characters only when every
  character of the script has one, and only from blocks common terminal
  fonts cover. Otherwise the script is written `^(...)` or `_(...)`. Primes,
  `^\circ` and `^\dagger` stay inline (′, °, †). A scripted base that is not
  a single unit gets parentheses (`(x²)³`, `(a/b)²`, `(√x)²`).
- **Fractions** are `a/b`. A numerator stays bare if it is a unit (symbol,
  number, word, enclosed group, scripted unit, root) or a product of units
  (`mc²/2`). A denominator stays bare only if it is a unit, because `a/bc`
  is ambiguous (`h/(2π)`). `d` or `∂` (perhaps with a power) followed by
  one symbol counts as a unit, so Leibniz notation reads normally
  (`∂²ϕ/∂x²`). A fraction is wrapped in parentheses unless a binary
  operator, relation, delimiter or punctuation separates it from both
  neighbours (`(1/2)mv²`, `−(ρ/ϵ)`, but `a − b/c`).
- **Roots** take parentheses unless the radicand is a symbol, number,
  enclosed group or root: `√2`, `√(Dₙτₙ)`, `∛x`.
- **Accents** are combining characters on one symbol, normalized to NFC
  (`\hat{H}` is the single character Ĥ). An accent over several symbols is
  unsupported, because a combining mark would sit on the last symbol only.
- **Glyphs** follow LaTeX's output (the unicode-math names), so different
  commands stay different characters: `\phi` ϕ and `\varphi` φ, `\epsilon`
  ϵ and `\varepsilon` ε, `\hbar` ℏ. `\mathbf`, `\mathbb` and `\mathcal` use
  Unicode's mathematical alphabets, including the letters it encodes
  elsewhere (ℝ, ℒ).
- `\braket` is accepted only as `\braket{a|b}`. `\braket{a}` and
  `\braket{a}{b}` mean different things in the braket and physics packages.

Every glyph the renderer emits is one column wide, or zero for combining
marks; a test checks the tables.

### 10.4 Fail-closed and fallback strategy

Each layer falls back to showing the source:

1. **Delimiters.** A dollar that does not satisfy the rules above is text.
2. **Parsing.** Unknown commands, environments, `&`, `#`, `%`, `\\`,
   unbalanced braces, missing arguments, double scripts and similar raise
   `Unsupported`. Its whole span is then shown raw, delimiters included;
   other spans in the same node still render.
3. **Representation.** Where Unicode has no script form, the explicit
   `^(...)` form is used. Where no faithful linear form exists (an accent
   over several symbols, a root of index 5), the span is unsupported. A span
   that renders as nothing (`$\,$`) is shown raw.
4. **Bounds.** Texts over 4,000 characters, spans over 1,000 characters
   and nesting over 20 levels are shown raw. The scanner is linear; the
   parser is linear in the span length with recursion bounded by the
   nesting limit. Adversarial inputs (50,000 open braces, 4,000 dollars or
   backslashes, 300 nested `\left(`) render in milliseconds.
5. **Terminal.** A rendering that the terminal's encoding cannot represent
   is replaced by that span's source. A Latin-1 terminal shows `E = mc²` but
   `$\alpha$`; an ASCII terminal (`LANG=C`) shows all math as LaTeX.
6. **Safety net.** Any other exception inside the renderer shows the span
   raw rather than crashing the editor. The tests check that random input
   raises nothing but `Unsupported`, so the net is not hiding bugs.

F4 always shows the source, and Enter always edits it. There is no optional
dependency, so a "renderer unavailable" mode is not needed.

Nothing in a note is executed. There is no macro definition, no expansion,
no file inclusion and no `eval`: `\newcommand`, `\def` and `\input` are
merely unknown commands.

### 10.5 Integration

- `App.shown(text)` is the only display hook. `draw_node` uses it, and so
  does the action list, separately for the item text and for each part of
  its path, so a span never crosses nodes. `draw_editor`, `read_text` and
  `LineEditor` still work on the raw text, so Ctrl-D, the caret and
  horizontal scrolling are unchanged.
- `App.math` holds the view state and F4 (`toggle_math`) flips it, in the
  outline and in the action list. The status line shows `[LaTeX]` while
  the source is shown, and the hint line names the other view. The state
  is not saved and does not touch the tree or the unsaved-changes flag.
- In the action list, priority parsing (`priority_of`) and tag removal
  (`clean_text`) still read the raw text; rendering is applied to the
  result. Enter and Space work as before.
- Results are cached by `functools.lru_cache` (512 entries) keyed by text
  and terminal encoding. An edit changes the key, so a stale rendering
  cannot be shown. Texts over 4,000 characters are never rendered or
  cached, which bounds the cache's memory.
- `clip` already keeps a combining mark with its base: zero-width
  characters are added only after a kept character. Rows stay one line;
  scrolling is unchanged.
- To keep the hint line within 80 columns, `^N child` gave way to the F4
  hint. ^N still works, and F1 lists every key.

### 10.6 Limitations

- One row per node: no stacked fractions, matrices or multi-line
  derivations.
- Unsupported, so shown as source: environments, `\binom`, `\over`,
  `\boldsymbol`, `\mathfrak`, `\not`, `\overset`, `\underbrace`, user
  macros, `\[...\]`, roots other than 2, 3 and 4, and accents over several
  symbols.
- Unicode has no subscript capitals and lacks some superscript letters, so
  `N_c` initially showed as `N_(c)` (v0.3.0); v0.3.2 uses `N_c`
  and separates adjacent scripted factors for readability.
- Mathematical alphabet letters (𝐄, 𝒪) need a font that has them.
  Ambiguous-width symbols are assumed narrow.
- `$x$$y$` is not two formulas; this is the price of reading `$$` first.
- Priority tags are still found in the raw text, including inside math
  (`$\#high$` counts as `#high`), as in 0.2.

### 10.7 Tests

- **`test_mathrender.py` (49 tests and the module doctest):**
  - the specification's representative inputs;
  - delimiters: prices, escapes and backslash parity, adjacent, unmatched
    and empty spans;
  - symbols, scripts and their fallbacks, fractions (grouping, nesting,
    Leibniz notation), roots, accents, alphabets, `\text`, bra-kets;
  - unsupported input left raw with the surrounding text unchanged;
  - limits and adversarial input (under a second in total);
  - cache bound and keys, encoding fallback;
  - source integrity through save and reload;
  - the physics example: it reads back byte for byte, and every span but
    the one meant to show the fallback renders.

  Two randomized checks run in the suite with fixed seeds. On 400 random
  formulas, every letter and digit of the source appears in the rendering
  and no LaTeX leaks through. On 3,000 random strings, nothing but
  `Unsupported` is raised. While developing, the same checks ran once on
  40,000 formulas and 200,000 strings with no failure.
- **`test_ui.py` (17 new):**
  - F4 both ways, with the status line, hint and help; the unsaved-changes
    flag and the saved file stay untouched;
  - the editor shows the source, Enter renders the edit and Esc keeps the
    old text, while other rows stay rendered;
  - resizing and narrow windows, and combining marks at the clipping edge;
  - Latin-1 and ASCII terminals;
  - Ctrl-D in the editor and in the outline, and F2, on math nodes;
  - the action list with math: grouping, F4, Enter and Space;
  - spans never crossing nodes.

  The fake screen now models combining marks, wide characters, terminal
  encodings and resizing.
- **Real terminal.** The curses UI ran in a pseudo-terminal
  (`TERM=xterm-256color`, `C.UTF-8`, 100×30) on `examples/physics.txt`,
  driven with xterm key sequences. A small VT100 emulator, not shipped,
  reconstructed the screen. Checked: every section unfolded and rendered;
  F4 to source and back, with `[LaTeX]` and the hints; F3 with rendered
  items, F4 inside it and Enter jumping to the node; editing a math node
  (source in the editor, other rows rendered, rendered again after Enter);
  ^S, after which the file differed only in the edited line; `LANG=C`
  showing every formula as source; resizing to 40×10 and 16×6 and back.
  Not checked: how a particular terminal font draws the glyphs, since the
  emulator records characters, not pixels.

### 10.8 Next steps

- A structured layout (stacked fractions, matrices) could return boxes
  instead of a string from `latex_to_unicode`; `_Box` is where that would
  grow. The display hook would not change.
- Small additions: `\[...\]`, `\binom`, `\not`, `\boldsymbol`.
- The specification's idea for 0.4, explicit and safely parsed SymPy
  calculations on a key such as F5, is not implemented. Pines evaluates
  nothing in a note.

## 11. Readability and themes (v0.3.1)

Curses cannot render an individual mathematical glyph with a larger font.
Unicode subscript/superscript glyphs look small because their shape is smaller
within the same terminal cell. We therefore keep the original Unicode style
(`compact`) but default the *UI* to a full-size linear `^` / `_` representation
(`readable`). The pure Python public rendering API defaults to `compact` for
backward compatibility. Both are views: all source LaTeX stays unchanged.

Where a radical touches a following factor, the renderer inserts parentheses
around a bare radicand. This avoids displaying `\sqrt{x}y` as `√xy`, which
would be mathematically misleading. A future graphical display could supply
proper TeX layout; one-line curses cannot.

The eight built-in themes map a small set of semantic colour roles to curses
colour pairs. RGB colours are approximated with xterm palette indices, not
terminal-global palette modifications. The fallback is monochrome reverse,
bold and dim attributes, so usability is not tied to colour support. Settings
live in an XDG JSON file outside the tab-indented notebook data.

Ctrl+Enter is not an ordinary portable terminal key: many terminal emulators
send the same control character as Enter. Pines recognizes the specific
CSI-u/xterm enhanced sequences it receives; it cannot reliably distinguish
keys if the terminal sends identical bytes. A single `o` in outline mode
always adds a same-level sibling, and Ctrl-O and Insert stay compatible.

## 12. Internal clipboard and timestamps (v0.3.2)

- `Node.clone()` makes an iterative independent snapshot of a subtree, without
  copying its parents or the document root. The App clipboard holds a detached
  snapshot. Each paste clones the snapshot again, preserving values and all
  parent pointers while avoiding aliasing across repeated pastes.
- Normal-mode Ctrl-C copies an entire subtree, Ctrl-V inserts a copy after
  the selected bullet. While editing, Ctrl-C copies the whole raw line and
  Ctrl-V inserts it. These are **not** OS clipboard operations; external paste
  and multiline bracketed-paste protocols are intentionally deferred.
- Ctrl-C formerly quit. Ctrl-Q continues to quit (including the save prompt).
- Ctrl-T while editing inserts a local date/time with English three-letter
  month and ISO week (`D-Mmm-YYYY HH:MM (wk.XX)`). Ctrl-T in outline mode
  retains its original checkbox toggle.
- Compact math uses a full-height `_c` fallback for letters without true
  Unicode subscripts, and puts spaces between adjacent independently scripted
  factors; this is a legible approximation, not graphical TeX typesetting.


## v0.4.0: associative links and a second view

`links.py` builds a disposable index from all nodes, including folded ones.
Titles are raw source (with only the trailing explicit anchor removed) so a
link-only node cannot impersonate the destination through its display alias.
Node identity is preserved while moving within a session; persistent anchors
remain in the text, not an external database. Cross-file navigation caches
loaded trees and saves or cancels before switching a dirty document. The file
stat check is best effort, not a concurrent-edit transaction or merge system.
Copied branch anchors are uniquified at paste time and unique intra-copy
anchor references are rewritten. Other references are not rewritten.

`mindmap.py` lays out a visible forest iteratively: columns per depth, leaves
on separate rows, parents centred between visible children, connectors routed
through the gap between columns. The curses UI draws only the viewport, with
labels bounded in width. Folds, selection and editing are shared with the
outline; focus is local to the map view. The renderer is original Python,
inspired by the interaction of h-m-m, without incorporating its PHP code.
The view shows tree relationships only, not wiki-link edges.

## v0.4.1: create-on-follow wiki destinations

An unresolved `[[Title]]`, `[[Parent:Child]]` or `[[#anchor]]` now offers
bullet creation or a separate page. Creating a page uses a conservative
filename within the current outline's directory and an anchored heading;
the link is rewritten into a relative `[[page.txt#anchor|label]]`. The
original label survives, and F8's cross-file backlinks work without adding
a new indexing mechanism. Explicit missing file links are not rewritten.

Creation is user initiated by following the link. Existing files are never
overwritten: candidate slugs avoid existing names and file creation uses the
exclusive `x` mode as a final collision barrier. Source and target writes
are separate, so they cannot be truly atomic together. Pines saves the source
before switching and attempts to remove a just-created page if source saving
fails. Source-file external modifications are checked first. Missing file
creation is restricted to the containing notebook directory and its existing
subdirectories. It does not create arbitrary directories or execute links.

## v0.4.2: shared targets across sibling pages

F10 (or `g` in outline mode) generates/reuses the same per-document anchor as
F9, but copies an explicit `[[basename#anchor|label]]` link. F9 continues to
copy the local `[[#anchor]]` syntax, which is intentionally used by the
subtree-copy routine for retargeting links to cloned nodes. The portable
format is relative to the source file's containing directory; nested folders
are not normalized automatically.

When `[[Title]]` or `[[Parent:Title]]` does not resolve in the current tree,
Pines scans sibling `.txt`, `.pines`, and `.plf` files from the original
notebook folder and checks real node titles/paths. It never interprets
link-only bullets as matching targets. A unique hit is navigated to, while
multiple hits require user selection. Local matches have precedence.
Subsequent rename/move inside a file can break title/path-only links, so the
portable anchor format is preferable for lasting references.

F8 scans those same pages for incoming file-qualified anchors and uniquely
resolving title/path links. Only matched source documents are cached for
navigation. No SQLite/database or new file format is involved. Searches
are on demand and nonrecursive; very large folders may become slow. Loaded
files are not silently refreshed if they changed externally. Scanned pages
are read-only until the user chooses to edit them through normal navigation.


## 0.4.3: notebook-wide actions, navigation saves, possible orphans

- Cross-file navigation calls the existing atomic `App.save` on the dirty
  source document before switching. A failed save aborts navigation; no
  unsaved source state is silently discarded.
- The F3 view scans sibling pages on demand. Actions keep references to their
  originating `Node` and document key. Unopened pages are not permanently
  cached by a read-only scan. Toggling a foreign action verifies the recorded
  file stamp, changes the live tree, and saves that page atomically, reverting
  the in-memory checkbox state if the write fails.
- A wiki link is not an ownership reference. Orphan detection is a
  conservative, read-only view over single-heading anchored stubs. The F11
  review requires an explicit confirmation to move a candidate into
  `.pines-trash` and checks the source again immediately before moving. This
  prevents destructive cascade deletion, but a folder-level scan cannot
  establish that no external application or subfolder refers to the page.

## Live search and tags, v0.4.5

Search is a **read-only, disposable projection** of the same tree data as
mind map, action dashboard and wiki links. `SearchIndex` keeps references to
original nodes, not serialized copies. The index is built once on opening
search, then filtering is incremental and in-memory; no persistent index or
background watcher is required. Search results use `App.visit()` and existing
file stamps to prevent navigating through stale documents, and retain
back/forward history and automatic-save behavior.

`@tags` are tokens in ordinary text. Tag context is inherited from parent to
child only inside the index: stored file text is not mutated. Email addresses,
escaped `@`, links and mathematical spans are excluded from tag recognition.
Tags are case-folded for search while preserving original source spelling.
Terms match displayed node text rather than parent paths; tag inheritance is
separate. Search is folder-scoped, matching F3 and cross-file link lookup.

A large notebook may expose many matches; the UI caps displayed results at
1000 and reports the total. Search results are only refreshed when the search
view is reopened (not continuously while other applications modify files).
Avoid automatic mutation or orphan cleanup in search: search must be safe to
abandon using Esc without side effects.

## 0.4.6: completion and saved-search sidecar

`CompletionIndex` is a disposable read-only projection of the live notebook
trees. It uses the same folder scan and `LinkIndex` target resolution as wiki
navigation, so candidate links must be resolvable as their target type
before they can be inserted. Existing explicit anchors are preferred.
Ambiguous unanchored cross-file bullets are intentionally not proposed as
reliable targets: use F10 on the target to assign a persistent anchor.

`context_at()` detects only an incomplete `@tag` or `[[link` at the caret,
excluding escaped triggers and completed mathematical spans. The editing
popup never modifies note trees. A Tab completion is one inline-undo step;
subsequent committed edits remain subject to the normal document history.
The catalog is built lazily once per line-editing session. This avoids an
expensive folder scan during ordinary text editing.

Saved-search names and query strings are stored in a separate, optional
`.pines-searches.json` sidecar, scoped to the notebook's initial folder.
Only explicit saves create or modify this file. Atomic replacement and
file-stamp checks protect against typical failures and concurrent edits;
there is not a multi-process database lock. Inconsistent or unsupported
settings are reported rather than silently overwritten. The index remains
read-only and is rebuilt on opening the query. `is:` and `priority:` filter
by node checkbox state and priority tag respectively, never by inherited
status, so an `@research` heading plus `is:open priority:urgent` selects
only active urgent task bullets within that branch.


## Permanent deployment (v0.4.10)

Keep release ZIPs as the source/development distribution. The optional offline
`pines_update.py` helper builds a zipimport-compatible `pines.pyz` runtime
archive from the flat Python package. An independent data folder and the
existing config path remain stable. Only two application archives are managed:
current and previous. The updater validates and smoke-tests a staged archive,
rotates the rollback copy, then uses a same-filesystem `os.replace` to commit.
The two-slot rotation is not a multi-file atomic transaction; if interrupted
after rotation the current file remains intact and the previous slot contains
the old current. Unknown files are not removed. Sample notes are copied only
if absent. The updater is installed once and does not replace itself.
No editor process lock is enforced: the user must close Pines before an update.
This deployment mechanism is intentionally offline and does not authenticate
release publishers. The original source-based launch and pip installation
remain supported.
