# Changelog

## 0.4.10 (2026-12-06): permanent installation and offline updates

- Add a standalone standard-library updater for existing Pines source ZIPs.
- Build a portable Python application archive in a stable installation folder,
  with one previous version retained for reversible rollback.
- Validate release layout, syntax, CRCs, version and startup before replacing
  the current app. Serialize updates and preserve the installed app on failure.
- Existing notes, edited examples, configuration and old source folders are
  never overwritten or removed by the updater. No new editor dependencies or
  note-format changes. Close Pines before updates; native Windows updater
  execution is not yet verified.

## 0.4.9 (2026-12-06): Windows screen repaint

- Address reported leftover characters after drawing or folding Unicode math
  on Windows: force a complete physical repaint at every screen refresh,
  including modal views. The underlying math renderer and source are unchanged.
- Ctrl-R requests a repaint in any view without changing notes, cursor or
  undo history. Resize also requests a repaint. POSIX otherwise retains its
  incremental refresh path to keep older machines responsive.
- Add simulated stale-screen and keyboard regressions. Native Windows
  confirmation is pending; full repaint may increase flicker on Windows.
- No new dependencies or note-format changes.

## 0.4.8 (2026-12-06): Windows Unicode rendering

- Explicitly select UTF-8 for the Windows curses screen, matching the
  official UTF-8-enabled windows-curses wheels. A legacy locale code page
  no longer causes otherwise supported formulas to remain raw LaTeX or
  other Unicode characters to become question marks.
- Preserve the existing non-UTF-8 terminal fallback on Linux and macOS.
- Add regression tests for simulated Windows startup, both math styles,
  raw-source toggling and non-math Unicode. Native Windows testing is pending.
- No new dependencies or note-format changes.

## 0.4.7 (2026-12-04): reorder sibling bullets

- Ctrl-Up / Ctrl-Down swap the selected node with its adjacent sibling in
  the outline and mind-map views. The entire subtree, node identities,
  anchors, folds and checkbox states are retained. Moves are undoable.
- `k` / `j` provide portable one-key up/down reordering for consoles
  without distinct modified arrows. Normal arrows and text editing are
  unchanged. Boundary moves do nothing and create no history entry.
- Accept xterm-style Ctrl-arrow escape sequences and ncurses extended
  key names; preserve subsequent input after a recognized sequence.
- Fix Ctrl-Z undo on Linux consoles whose terminfo maps it to KEY_SUSPEND.
- No new dependencies or file-format changes.

## 0.4.6 (2026-12-03): tag/link autocomplete and named searches

- **Live autocomplete while editing:** `@` suggests notebook tags (original
  capitalization retained), and `[[` suggests existing bullets and pages.
  Up/Down selects, Tab inserts, and Esc dismisses suggestions before ending
  the edit. Enter continues to accept the raw typed line. User text is never
  silently replaced, and suggestions cause no file writes.
- Existing anchored cross-page targets receive file-qualified links;
  non-anchored targets use name/path links only where currently unique and
  resolvable by Pines' actual link parser. Malformed or ambiguous targets
  are not guessed. The original plain-text node format is unchanged.
- **Named saved searches:** `/` then Ctrl-S names the current query. `S` or
  F12 opens the saved-search picker; Enter runs, `d` deletes after
  confirmation. Explicitly saved queries live in `.pines-searches.json`
  in the notebook folder, separate from note text. Settings writes are
  atomic and detect typical concurrent edits; invalid settings are preserved
  rather than silently reset.
- **Task-query operators:** `is:open`, `is:done`, and
  `priority:urgent|high|medium|low` combine with text and inherited @tags.
- Added `pines/completion.py`, `pines/saved_searches.py`, two examples and
  regression tests. No third-party dependencies or changes to `.txt` files.

## 0.4.5 (2026-12-03): live search and @tags

- **`/` / Ctrl-P** opens a live search across the current notebook folder.
  The results include folded sub-bullets and unopened sibling files. Enter
  navigates to the matching node and records link history; Esc leaves notes
  unchanged. Results update incrementally as the query is edited.
- Case-insensitive text terms, quoted phrases and AND-combined inline
  `@tag` filters. A tag on a parent heading is inherited for search by its
  descendants. Tag matching ignores email addresses, wiki links, math spans
  and escaped `@`.
- **`t` / `@`** opens a tag browser with counts and one-key navigation
  into filtered search. There is no separate tag database or file-format
  change; tag spelling is retained verbatim in the original UTF-8 notes.
- Search uses in-memory current-page changes and retains nodes by identity.
  Automatic-save, external-change checks, undo/redo and cross-page history
  are preserved. Only selected foreign pages are loaded into the active
  document cache.
- New `pines/search.py`, `pines/tags.py`, example notebooks and regression
  tests. No third-party dependencies.

## 0.4.4 (2026-12-03): undo/redo and empty-child Left

- **Ctrl-Z / Ctrl-Y in outline mode:** undo and redo up to 100 committed
  operations per session. Supports editing, insertion/deletion of complete
  branches, moves, checkbox changes, pasting, anchor creation, link-target
  bullet insertion and F3 task completion across notebook pages.
- Undo uses a new identity-preserving `history.py` journal; patches hold only
  changed nodes and preserve backlinks and existing navigation references.
  Undo/redo automatically switches to the source file when necessary, without
  overwriting externally modified files. Previously saved changes must be
  saved again after undo to persist the reversal.
- **Ctrl-Z / Ctrl-Y within text editing** undo and redo inline text changes.
  Consecutive typing/backspaces are grouped; a pasted text block and a
  date/time insertion each undo in one step.
- **Left on a provisional empty child** cancels the new child and returns to
  its parent, restoring the former fold state and leaving no undo entry.
  Existing blank bullets and nonempty text are unaffected.
- Page creation and orphan-page archiving are not undone automatically;
  undo of a page-creation link rewrite intentionally leaves the created file.
- Updated help, docs, and regression tests; still no new dependencies or
  changes to the plain-text document format.

## 0.4.3 (2026-12-03): automatic link saves, notebook-wide actions, orphan review

- Cross-file wiki-link navigation and link-history navigation now **save the
  current page automatically**, without prompting. Creating a linked page
  also saves the source first. A failed/conflicting save blocks the switch;
  the original on-disk contents are not overwritten.
- F3 collects open checkbox actions from sibling notebook pages, not only
  the active page. It identifies source filenames, allows Enter to jump into
  the owning document, and lets Space mark foreign-page tasks complete with
  an immediate atomic save and external-change guard. Foreign pages are not
  modified simply by viewing the dashboard.
- Added F11 / uppercase O: a **manual review** of *possible* unreferenced,
  title-only anchored pages. Confirmation moves a selected page to the
  recoverable `.pines-trash/` directory, never hard-deletes it. Removing a
  link alone never removes the destination page. Only same-folder references
  are checked; content-bearing pages are excluded.
- Note serialization and existing key bindings remain backward compatible.
  The full test suite is extended with regression tests for these workflows.

## 0.4.2 (shared wiki targets)

- Unqualified `[[Title]]` and `[[Parent:Title]]` now search the current
  notebook folder when no matching node is found in the current outline.
  Existing targets are reused; ambiguous matches require explicit selection.
- F10 (or `g` in outline mode) creates/reuses an anchor on the selected node
  and copies a stable `[[filename.txt#anchor|Title]]` link for other pages.
  F9 intentionally remains local-only, preserving subtree-copy remapping.
- F8 now finds backlinks from sibling notebook files without opening them
  individually; unqualified links count only when the target is unique.
- Read-only folder scans. No changes to note serialization, theme settings,
  mathematical rendering, or action-item handling.
- Search scope is sibling notebooks in one folder, not a recursive library
  index. A link pasted into a different directory may need its path adjusted.


## 0.4.1 (2026-12-03): create missing wiki destinations

- Following a missing title, path or anchor link now offers **B** (create a
  bullet) or **P** (create a linked page). The existing **Y** confirmation for
  simple bullet creation remains accepted.
- A newly created page is a separate, human-readable UTF-8 `.txt` outline;
  its heading has a stable anchor. Only the followed link is rewritten into
  a relative, anchor-qualified page link, preserving its display label and
  enabling cross-file backlinks.
- Missing explicit file links offer page creation. Missing anchors in existing
  linked files offer anchored-bullet creation.
- Hierarchical `[[Parent:Child]]` targets can create missing ancestor bullets,
  refusing ambiguous duplicate parents rather than guessing.
- Creation is opt-in. Pending edits require save confirmation; generated
  filenames never overwrite existing files; new explicit page paths may not
  escape the containing notebook directory. Page writes use exclusive file
  creation; an unsuccessful source-link save triggers a best-effort rollback.
- No changes to the underlying note format, terminal rendering, or dependencies.

## 0.4.0: wiki links and native mind-map view

- Explicit `[[title]]`, path, anchor, alias and relative outline file links.
- F9 assigns a unique permanent node anchor and copies a local wiki link.
- Ctrl-L follows links; Ctrl-B/Ctrl-F navigate history; F8 lists backlinks.
- Duplicate titles require a selection; duplicate anchors are refused.
- Cross-file navigation requires saving dirty documents or cancelling.
- Pasting copied branches avoids anchor collisions and remaps internal anchor links.
- F7 switches to a horizontal, theme-aware tree map; focus, folding, editing and insertion reuse the existing tree.
- No new runtime dependencies, note format changes or second document store.
- Backlinks are session-scoped; no automatic CamelCase links or full knowledge graph.
- Existing help is now scrollable. Added two linked examples and 34 regression tests.

## 0.3.2 (2026-12-03): branch clipboard, timestamp, compact formula spacing

- **Ctrl-C / Ctrl-V in outline mode:** copy a selected bullet including its
  entire subtree, then paste independent copies as siblings. `y` and `p` are
  one-key alternatives. The clipboard remains internal to one running Pines
  instance. Copy does not dirty the note, paste does.
- **Text copy/paste while editing:** Ctrl-C copies the entire raw editing line
  (no text selection yet); Ctrl-V inserts it at the caret. Copying an outline
  node makes its source text available to the line editor.
- **Ctrl-Q is now the sole Quit shortcut.** Ctrl-C previously quit; this is
  an intentional shortcut change.
- **Ctrl-T in edit mode:** inserts local date/time and two-digit ISO week,
  e.g. `3-Dec-2026 22:10 (wk.49)`. Keeps Ctrl-D for ISO date and Ctrl-T
  for checkboxes in normal outline mode. Adds word-boundary spacing as needed.
- **Compact math fallback:** a missing Unicode single-letter script is now
  shown as `_c`/`_g` rather than `_(c)`/`_(g)`; independently scripted factors
  receive separation, so `$n_i^2 = N_c N_v e^{-E_g/kT}$` renders as
  `nᵢ² = N_c Nᵥ e^(−E_g/kT)` in compact view.
- Added `Node.clone()` using iterative traversal, avoiding shared descendants
  and recursion-limit failures on unusually deep outlines.
- Original text-file format, LaTeX source and themes are unchanged.
- Tests expanded to 226, including branch copying, independent repeated
  pastes, editing clipboard, timestamp formatting and source preservation.


## 0.3.1 (2026-12-03): readable maths, easier bullets, colours

- **Readable maths by default.** F5 toggles between full-size baseline scripts
  (`E = mc^2`, `L_n`) and the compact Unicode style (`E = mc²`, `Lₙ`).
  Source is unchanged; the math renderer cache separates the two modes.
- Addressed a mathematical ambiguity in radicals: `\sqrt{x}y` now shows
  `√(x)y`, not `√xy`, in both rendering modes.
- **Fast new sibling:** press `o` in outline mode; original Ins / Ctrl-O
  bindings remain. Ctrl+Enter is also recognized where a terminal sends a
  distinct CSI-u / modifyOtherKeys sequence. While editing, such a Ctrl+Enter
  commits the current bullet and begins the next; multiple bullets are
  created iteratively (not recursively). Many terminals do not distinguish
  Ctrl+Enter from plain Enter, so `o` is the reliable fallback.
- **F6 colour themes:** Solarized Dark/Light, Gruvbox Dark, Nord, PalmLeaf,
  Amber CRT, Phosphor Green and Graphite. Live preview, Enter to save, Esc
  to cancel. Curses colour pairs approximate RGB values in 256-, 16- or
  8-colour terminals, with a monochrome fallback. Does not alter the terminal
  palette. Priority labels and action headings use semantic colours.
- Theme and math-style preferences are saved atomically to the XDG config
  directory, never in the outline.
- Updated help, status hints, documentation and tests. The original Curses
  tree and plain-text file format remain unchanged.


## 0.3.0 (2026-12-03): LaTeX mathematics

### Added

- LaTeX mathematics in node text, shown as Unicode in the outline and in the
  F3 action list: inline `$...$` and `\(...\)`, display `$$...$$` (shown on
  the node's one row). The new module `pines/mathrender.py` uses the standard
  library only and has no curses or tree dependency. It recognizes a fixed,
  documented subset: Greek, operators, relations, arrows, scripts, fractions,
  roots, big operators with limits, functions, accents, bold, blackboard and
  calligraphic letters, `\text`, and bra-ket notation. Anything else is shown
  exactly as written.
- Conservative delimiter rules: `$$` is read before `$`; `$` follows
  Pandoc's rule for prices (`Costs $5 and $10` stays text); escapes count
  backslashes; a span never crosses nodes.
- F4 switches the outline and the action list between rendered math and
  LaTeX source. The status line shows `[LaTeX]` while the source is shown,
  and the key hints and help include F4. The switch changes only the view:
  never the tree, the file or the unsaved-changes flag.
- Fallbacks that never show math wrongly: an unsupported or malformed
  formula, one over the size or nesting limits, or one the terminal's
  encoding cannot display is shown as source. Scripts without Unicode forms
  are written `^(...)` and `_(...)`.
- `pines.render_math` in the public API.
- `examples/physics.txt`: semiconductor physics, quantum mechanics, optics
  and electromagnetism, with action items that contain math.
- 67 tests, 177 in all: `tests/test_mathrender.py` (with randomized checks
  that no symbol is dropped and that random input cannot break the
  renderer) and fake-screen UI tests for F4, editing, resizing, narrow and
  non-UTF-8 terminals, Ctrl-D, F2 and the action list.

### Changed

- The editor still opens on the LaTeX source. Enter renders the edited node
  and Esc cancels, as before.
- The hint line shows `F4 LaTeX` / `F4 math` in place of `^N child`. ^N
  still adds a child, and F1 lists every key.
- The action list status line mentions F4. Node text in the action list now
  has control characters replaced, as in the outline.
- The version number is 0.3.0. Release 0.2 still reported 0.1.0.
- The test fake screen models combining marks, wide characters, terminal
  encodings and resizing.

### Unchanged

- File format, model, saving, the other keys, and how action priorities are
  parsed. Notes are data: nothing in them is executed or expanded.

## 0.2.0 ("v0.2-actions"; reported version 0.1.0)

- F3 action list: open checkbox items grouped by `#urgent`, `#high`,
  `#medium` and `#low` tags. Enter jumps to the node, Space ticks it, and
  Esc or q returns.
- Ctrl-D in the line editor inserts today's ISO date.

## 0.1.0

- First version: outline model, tab-indented text format with checkboxes,
  atomic saving, and the curses outline view with folding, editing,
  indenting, checkboxes and a help screen.
