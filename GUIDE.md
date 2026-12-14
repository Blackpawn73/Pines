# Pines user guide

A small terminal outliner in Python, in the spirit of
[Tines](https://github.com/larrykollar/tines), the C/ncurses fork of hnb.

An outline is a tree of one-line nodes. Nodes fold and unfold, can carry a
checkbox, and are saved as plain text: one line per node, one tab per level.
LaTeX mathematics in a node (`$E = mc^2$`) is displayed with full-size,
legible scripts (`E = mc^2`) by default, or compact Unicode (`E = mc²`) on F5.
The file always keeps the original LaTeX. Eight built-in colour themes are
available on F6; preferences are stored separately from your notes. Pines is a
clean reimplementation of the core of Tines, not a translation; it contains
no Tines code.
[DESIGN.md](DESIGN.md) explains what was kept, what changed and what was left
out; [CHANGELOG.md](CHANGELOG.md) lists the changes per version.

## Requirements

- Python 3.9 or newer (tested on 3.13); standard library only, no other
  dependencies.
- curses, which ships with Python on Linux and macOS. On Windows, install
  `windows-curses`. Windows support remains experimental; see below.
- A UTF-8 terminal for non-ASCII text and rendered math. Elsewhere non-ASCII
  text shows as `?` and math stays LaTeX source; the file keeps everything
  intact.

## Install and update

Pines now includes `pines_update.py`, an offline Python 3.9+ installer for
trusted Pines **source release ZIPs**. It packs the application into a single
portable Python archive (`pines.pyz`), rather than extracting a new project
folder for each release. The archive runs directly with Python; no pip, venv,
network access or administrator rights are needed. Windows still needs
`windows-curses` in the Python installation used to run Pines.

Download the standalone `pines_update.py` helper (also included in this
source ZIP) and the desired release ZIP to your Downloads folder. Close all
running Pines sessions before installing, updating or rolling back.

First installation, Linux/macOS:

```sh
python3 ~/Downloads/pines_update.py install ~/Downloads/pines-v0.4.10.zip
mkdir -p ~/PinesNotes
python3 ~/apps/pines/pines.pyz ~/PinesNotes/main.txt
```

First installation, Windows PowerShell:

```powershell
py -3 -m pip install windows-curses
py -3 "$HOME\Downloads\pines_update.py" install "$HOME\Downloads\pines-v0.4.10.zip"
New-Item -ItemType Directory -Force "$HOME\PinesNotes" | Out-Null
py -3 -X utf8 "$HOME\apps\pines\pines.pyz" "$HOME\PinesNotes\main.txt"
```

`main.txt` is an example path; use the actual path of your existing notebook
if you have one. The installer **never moves or deletes old installations or
notebooks**. If your notebook is in an old release's `examples` folder, you
can continue opening it there or copy the whole notebook folder, including
its linked pages and `.pines-searches.json`, into a separate data folder.
Do not overwrite existing notes during a manual migration.

The permanent installation folder contains:

```text
~/apps/pines/
    pines.pyz             current application
    pines-previous.pyz    one rollback copy (after the second installation)
    pines_update.py       reusable updater
    examples/            sample notes; existing files are never overwritten
~/PinesNotes/            suggested independent data directory
```

Use the same launch command for all future releases. Download a new ZIP and
run the installed updater with `install <path-to-release.zip>`:

```sh
python3 ~/apps/pines/pines_update.py install ~/Downloads/pines-v0.4.10.zip
python3 ~/apps/pines/pines_update.py status
python3 ~/apps/pines/pines_update.py rollback
```

```powershell
py -3 "$HOME\apps\pines\pines_update.py" install "$HOME\Downloads\pines-v0.4.10.zip"
py -3 "$HOME\apps\pines\pines_update.py" status
py -3 "$HOME\apps\pines\pines_update.py" rollback
```

Replace the ZIP filename with the new release's filename when updating. A
same-version install is a no-op for the app. Rollback swaps the two archives
and can be reversed by running it again. It changes software only, never
undoes note edits. A first installation has no previous managed version;
older extracted projects remain available independently. `--root PATH`
(before the subcommand) selects an alternative permanent installation folder.
Use the same `--root` for later updates to a custom installation.

The updater checks ZIP paths, integrity, the Python source and the version,
and launches the staged archive with `--version` before replacing the current
application. It creates a rollback copy before the final atomic file
replacement. An updater lock prevents simultaneous updates; after a crash,
check that no updater is running before removing `.pines-update.lock`. The
updater cannot detect all running editor sessions; close Pines first. Only
trusted ZIPs should be used: these checks are not digital-signature or
malware verification. The format currently supports the flat pure-Python
package layout used by Pines source releases. Future runtime dependencies or
package resources may require an updated helper. Source, tests and development
documentation remain in the downloadable release ZIP, not the runtime archive.

## Run

```sh
python3 -m pines examples/tutorial.txt   # from this folder, no install needed
python3 -m pines examples/physics.txt    # a notebook of physics formulas
python3 -m pines                         # edits ~/.pines.txt
pip install .                            # then: pines notes.txt
```

A file that does not exist yet is created on the first save.

### Windows Terminal / PowerShell (v0.4.9)

Install the standard UTF-8-enabled `windows-curses` package and run from the
extracted project folder:

```powershell
py -3 -m pip install --upgrade windows-curses
py -3 -X utf8 -m pines examples/physics.txt
```

Pines now explicitly selects UTF-8 for its Windows curses window instead of
using the potentially legacy locale encoding (such as cp1252). This prevents
supported formulas containing symbols such as π and × from falling back to
raw LaTeX. The original source is unchanged. F4 switches source/rendered
views; F5 switches full-sized scripts/compact Unicode. A font with the
required glyphs is still necessary. The official windows-curses wheels have
wide-character and UTF-8 support. This change is covered by simulated Windows
startup tests and user-confirmed Unicode rendering on Windows. The developer
has not executed Pines natively on Windows.

If isolated characters remain after folding a branch, v0.4.9 forces a full
physical-screen repaint on Windows, rather than relying on curses' cached
screen differences. This is a targeted workaround for suspected stale cells;
native Windows confirmation of the repaint fix is pending. Press **Ctrl-R**
to force a repaint in any view, including during editing. Linux and macOS
retain incremental refresh except on resize or manual repaint. The Windows
workaround may increase screen output or flicker on some terminals.


## Keys

| Key | Action |
|---|---|
| Up, Down | previous / next row |
| Ctrl-Up or `k` | move selected bullet and all its descendants up one sibling position |
| Ctrl-Down or `j` | move selected bullet and all its descendants down one sibling position |
| Left | go to the parent; while creating a new *empty child*, cancel it without leaving a blank bullet |
| Right | go to the first child; a folded node stays folded and opens only while the cursor is inside. On a leaf: add a child |
| PgUp, PgDn / Home, End | page up / down; first / last row |
| Enter | edit the text (math shows as its LaTeX source while editing) |
| `o`, Ins, Ctrl-O | create a new sibling immediately (same outline level) |
| Ctrl-Enter (when supported) | create a sibling; while editing, accept text and begin the next sibling |
| ^N | add a child (after the existing children) |
| Del | delete the node and its subtree (asks first if it has children) |
| Tab, `>` | indent: the node becomes the last child of the node above |
| Shift-Tab, `<` | outdent: the node moves to just after its parent |
| `+`, `-` | unfold / fold |
| ^T | add or remove a checkbox |
| ^D | tick or untick the checkbox |
| F3 | show open action items from all notebook pages in the folder, grouped by priority |
| `/` or Ctrl-P | live, notebook-wide search: text, phrases, and `@tag` filters |
| `t` or `@` (outline mode) | browse notebook tags and search tagged nodes |
| `S` or F12 (outline mode) | open and manage saved notebook searches |
| F11 or uppercase `O` | review possible orphan title-only pages and move selected page to recoverable trash |
| F4 | show math rendered, or as LaTeX source |
| F5 | toggle readable (`x^2`, `L_n`) and compact (`x²`, `Lₙ`) scripts |
| F6 | theme chooser, Up/Down preview, Enter apply, Esc cancel |
| F7 | horizontal mind-map view; F7 or Esc returns |
| Ctrl-L | follow a wiki link in the selected bullet |
| Ctrl-B / Ctrl-F | back / forward through link visits |
| F8 | backlinks to the selected bullet |
| F9 | create/reuse anchor and copy local `[[#anchor]]` link |
| F10 or `g` (outline mode) | copy portable cross-page `[[page.txt#anchor|Title]]` link |
| Ctrl-C or `y` (outline mode) | copy the selected bullet **and all its children** into Pines' internal clipboard |
| Ctrl-V or `p` (outline mode) | paste an independent copy immediately below the selected bullet, at the same level |
| Ctrl-Z / Ctrl-Y | undo / redo (up to 100 committed changes, including edits in other pages via F3) |
| ^S, F2 | save |
| Ctrl-R | repaint screen, including while editing or in a dialog |
| ^Q | quit; asks whether to save unsaved changes |
| F1, `?` | list the keys |

While editing a node's text, Enter keeps it and Esc cancels; Esc on a node
that was just added removes the node again. **If a new child was created with
Right or Ctrl-N, pressing Left while its text is still empty cancels that
child and returns to the parent**, without marking the file dirty. Once text
has been typed, Left moves the text caret normally. Existing blank bullets
are never deleted by Left. Left, Right, Home (^A) and End (^E) move the caret;
Backspace and Del delete. **Ctrl-Z / Ctrl-Y inside the line editor undo / redo
recent typing**, with consecutive characters grouped into one operation. Ctrl-D inserts today's ISO date (`YYYY-MM-DD`). **Ctrl-T inserts local date,
time and ISO week**, for example `3-Dec-2026 22:10 (wk.49)`. The timestamp
uses English month abbreviations independently of locale and adds spaces at
word boundaries when needed. In outline mode, Ctrl-T still toggles a checkbox.
While editing, **Ctrl-C copies the entire line's raw source text** (there is
no selection UI yet) and **Ctrl-V inserts that text at the caret**.
Typing `[ ] ` or `[x] ` at the start of the text gives the node a checkbox.
Typing `@` or `[[` now offers suggestions from the notebook; Tab accepts one.
Ctrl-Enter while editing accepts the current bullet and starts the next one,
**only if your terminal reports a distinct Ctrl-Enter key**. Many terminals
send the same code for Enter and Ctrl-Enter, making distinction impossible in
curses. In that case use `o` in outline mode, or Ins / Ctrl-O.


## Reordering bullets (v0.4.7)

In outline mode or the F7 mind map, Ctrl-Up and Ctrl-Down swap the selected
bullet with its adjacent sibling. `k` moves up and `j` moves down; use these
single-key alternatives on the Linux text console or any terminal that does
not report Ctrl-arrow separately from ordinary arrows. Ordinary Up/Down still
navigate. The whole subtree moves as one unit; indentation, checkbox state,
folds, anchors and selection are preserved. No move crosses a parent boundary.
Ctrl-Z / Ctrl-Y undo and redo moves, and Ctrl-S / F2 saves the new order.
While editing text, `j` and `k` are ordinary letters.

## Autocomplete and saved searches (v0.4.6)

Try `python3 -m pines examples/046-work.txt` and open its companion
`examples/046-physics.txt` via a wiki link.

**Autocomplete while editing a bullet:**

- Type `@`, optionally followed by a prefix, such as `@AS`. Pines offers
  existing tags from this notebook folder, preserving their original spelling
  (e.g. `@ASTR`). It does **not** create a tag registry or change another note.
- Type `[[` and part of a title, path, anchor or filename, such as `[[Ham`.
  Pines suggests **existing** nodes and pages, showing the owning filename.
  Whenever possible, it generates a durable anchor-qualified link such as
  `[[046-physics.txt#hamiltonian|Hamiltonian]]`. For a target without an anchor,
  it uses a title/path link only if currently unambiguous. Create permanent
  anchors for long-lived cross-page links using F10 on the destination.
- **Up/Down** cycles through suggestions; **Tab** inserts the selected item;
  **Esc** first closes the suggestions and a second Esc cancels editing.
  **Enter** always commits the edited bullet, not the highlighted suggestion.
  Type a closing `]]` yourself when referring to a new, nonexistent title;
  follow it with Ctrl-L to create the destination using the existing workflow.
- Suggestions are read-only and loaded on demand, including unsaved edits
  from the active document. Only sibling `.txt`, `.pines` and `.plf` notebooks
  plus already-opened pages are searched, not an entire directory tree. Large
  notebook folders may take longer on the first `@` or `[[` during an edit.
  Link completions cannot guarantee title-only links will survive later
  renaming or another node acquiring the same name. Neither autocomplete
  nor opening the popup writes any page to disk.

**Saved searches:**

1. Press **`/`** for notebook-wide search and type a query, for example
   `@research is:open priority:urgent`.
2. Press **Ctrl-S inside the search screen** to give the query a name, such
   as `Urgent research`. In the main editor, Ctrl-S still saves the note.
3. Press **`S`** (uppercase) or **F12** in outline mode, select a saved
   search with Up/Down, and press Enter to run it. `d` deletes a named search
   only after confirmation; Esc returns without making changes.
4. Queries are stored under the notebook folder in **`.pines-searches.json`**,
   created only when you explicitly save a query. This human-readable sidecar
   is separate from the note files, supports backups/version control, and
   uses atomic writes with best-effort concurrent-edit protection.

New filters in v0.4.6: `is:open` matches unchecked `[ ]` tasks;
`is:done` matches completed `[x]` tasks;
`priority:urgent`, `priority:high`, `priority:medium` and `priority:low`
match explicitly prioritized tasks. Filters combine with ordinary text and
inherited `@tags`, so `@research is:open priority:urgent` excludes completed
or unrelated urgent tasks. Unrecognized `is:` and `priority:` terms remain
ordinary search terms rather than silently changing the meaning of a query.

## Live notebook search and @tags (v0.4.5)

Try `python3 -m pines examples/045-research.txt`, then press `/` to
search its bullets and those in `examples/045-quantum.txt`. Tag-based search
works across both pages. No database or new file format is involved.

- Press **`/`** or **Ctrl-P** from outline or mind-map mode for a live
  search field. As you type, results update; press Up/Down (or PgUp/PgDn)
  to select, **Enter** to jump directly to a bullet (including in a folded
  subtree or another page), **Esc** to close, and **Ctrl-U** to clear the query.
  The normal Ctrl-B navigation history returns to where you were.
- Case-insensitive terms are ANDed: `Ge current` matches a line containing
  both terms; `"dark current"` requires the exact phrase. Unicode search
  is supported. Search matches the *visible node text* (including wiki-link
  labels) but not invisible note content or ancestors' text.
- Put **`@ASTR`**, **`@TUT`**, **`@research`** or **`@project-a`** anywhere
  in an ordinary bullet by editing it. Search `/` with `@tut`,
  `@research @simulation` or `detector @TUT` to filter by tags and words.
  Tag names are case-insensitive, allow Unicode letters, digits,
  hyphens and underscores; a name must begin with a letter. `@` inside
  email addresses, escaped text, wiki links and LaTeX is not considered a tag.
- **A tag on a heading applies to all its child bullets** in the search
  index. For example, `Tutorials @TUT` tags an entire course outline without
  rewriting each child. Moving the branch changes which tags it inherits.
  A bullet can also have its own additional `@tags`.
- Press **`t`** or **`@`** in normal outline mode to browse all available
  tags with the number of matching bullets, then Enter to open filtered
  search. In editing mode, `@` remains an ordinary typed character.
- Search and tag browsing are **read-only**. They include unsaved edits
  from the active document; following a result in another page uses the
  existing automatic-save and external-modification safeguards. No changes
  occur when browsing, and no search indexes are stored on disk.
- Scope is the same as the F3 dashboard: sibling `.txt`, `.pines` and
  `.plf` notebook files in the **current folder** plus opened pages, not
  recursive subfolders. The first 1000 results are shown for broad queries;
  the total number of hits is displayed so you can refine your query.
  Documents changed outside Pines during the scan must be reopened.

## Undo and redo (v0.4.4)

- **Ctrl-Z** undoes a committed note edit; **Ctrl-Y** redoes it. Supported
  operations include editing a node, inserting or deleting branches,
  indenting/outdenting, checkboxes, pasting, assigning anchors, creating
  link-target bullets, and completing tasks through the F3 dashboard.
- The journal keeps at most **100 committed operations** in the current Pines
  session. It stores compact changes to the tree while preserving node
  identities, so link history and existing backlinks survive undo/redo.
- If the most recent operation occurred in a different page, undo/redo switches
  to that page and restores its content. A dirty current page is automatically
  saved before switching, respecting Pines' existing external-change check.
  Undoing an already-saved change makes that page **unsaved** again until you
  press Ctrl-S (or navigate away and auto-save). The program does not silently
  rewrite saved files just because you pressed Undo.
- Ctrl-Z / Ctrl-Y **while typing** undo/redo text edits inside that one-line
  editor. When you accept the line with Enter, the whole edit is one journal
  step in the main outline; Esc still discards that uncommitted edit.
- Non-document operations such as theme changes, navigation, and copying do
  not consume undo steps. Deleting a file, moving a possible orphan page to
  trash, and **creating a new page file** are deliberately not reversible
  with Ctrl-Z. If link creation also rewrote a source link, that *text rewrite*
  is undoable, but the new file remains on disk for recovery. The journal
  does not persist after Pines exits.

## Wiki links and anchors (v0.4.2)

Try `python3 -m pines examples/linked-notes.txt` for existing links,
`python3 -m pines examples/shared-quantum.txt` for multiple pages referring
to the same target, or `python3 -m pines examples/link-creation.txt` to
practice creating destinations.
Every bullet can be a destination, even when folded several levels deep.
Type links in the normal one-line editor; the outline underlines their labels.
The original text, including LaTeX and link markup, remains in the UTF-8 file.

| Syntax | Meaning |
|---|---|
| `[[Hamiltonian]]` | Find a bullet locally first, then in sibling notebook files if missing locally |
| `[[Physics:Quantum mechanics:Hamiltonian]]` | Full root-to-node path (colon-separated) |
| `[[#hamiltonian]]` | Permanent local anchor |
| `[[#hamiltonian\|Energy operator]]` | Link with custom display label (vertical bar separates target and label) |
| `[[other.txt#hamiltonian]]` | Anchor in another outline; can create a missing file/anchor after confirmation |
| `[[other.txt]]` | Open another outline at its first bullet; can create missing files |

Add a trailing ` ^hamiltonian` to a target node, or select the node and press
**F9** to generate a unique anchor and copy `[[#hamiltonian]]` into the internal
text clipboard for links **within the same file**. To link from other pages,
press **F10** (or **g** in outline mode) on the destination instead. This
copies a portable `[[physics.txt#hamiltonian|Hamiltonian]]` link, which can be
pasted with Ctrl-V into any sibling file in the same folder. F9 and F10 share
one anchor; neither creates duplicate target nodes. Edit another node and
press Ctrl-V to insert the link. Save the destination file if Pines assigned
it an anchor before following from another page.
Anchors start with an ASCII letter and contain letters, digits, hyphens or
underscores. The trailing anchor is hidden in reading mode, but visible when
editing. Keep it unchanged when renaming or moving its bullet within a file.
Titles and path links can break when renamed; explicit anchors are recommended.

**Ctrl-L** follows a link. If several links occur in the bullet, choose one
with Up/Down and Enter. Duplicate titles or paths open a disambiguation list;
duplicate anchors are refused. If an unqualified `[[Title]]` or `[[Parent:Title]]` has no match in the
current file, Ctrl-L also searches sibling `.txt`, `.pines` and `.plf` files
in the notebook folder for existing targets. If exactly one match exists it
navigates to that same node; if several exist it asks you to choose. It does
**not** create a duplicate page when a matching target is found. Local
matches take priority. For renamed or moved nodes, file-qualified anchors
copied using F10/g are more durable than title links. Folder-wide searches
are performed on demand; large folders may take time. The scan is not
recursive, and invalid or unreadable files may be skipped.

If the destination is not found locally or in the notebook folder, choose:

- **B**: create a bullet in the current outline, then jump to it. An unqualified
  `[[Name]]` creates a top-level bullet. `[[Parent:Child]]` creates or reuses
  the hierarchy, but refuses ambiguous parent names. A missing `[[#anchor]]`
  can also create a bullet with that permanent anchor.
- **P**: create a separate `.txt` page next to the current file, then jump to
  it. For example, following `[[Carrier Lifetime]]` and choosing P creates
  `carrier-lifetime.txt` and updates *just that link* to
  `[[carrier-lifetime.txt#carrier-lifetime|Carrier Lifetime]]`.
  The anchor makes backlinks work across files. The label stays the same.
- **Esc**, **N** or any other key: cancel without creating anything.

If the link already explicitly names a missing file, e.g. `[[work.txt]]`,
Ctrl-L offers to create that page; the original link is unchanged. For an
existing file with a missing `#anchor`, Ctrl-L offers to create an anchored
bullet within that file. New filenames are conservatively slugified. Existing
files are never overwritten, and a conflicting generated filename gets `-2`,
`-3`, etc. Pines will not create explicit file links outside the notebook
directory; it does not create missing subdirectories automatically.

**Following a link to another page automatically saves the current note**,
without a confirmation prompt. A new page also triggers an automatic source
save, including any updated link. A failed save or an external-edit conflict
*aborts navigation/creation*, leaving the current unsaved document in memory
and preserving the external file. Do not edit the same file concurrently from
two applications. Two separate files cannot be committed as a single filesystem
transaction; a failed write is handled conservatively with rollback where
possible. Simply typing `[[...]]` does not create files; Ctrl-L triggers the
creation workflow.

**Ctrl-B / Ctrl-F** visit link history; history is session-local. **F8**
scans sibling notebook files for incoming links, including folded nodes and
cross-file links that haven't yet been opened in the current session.
Unqualified title links count only when they resolve to a unique destination
under the same local-first resolution rule. Ambiguous links do not count as
backlinks until the target is made unique.

Cross-file links must use relative UTF-8 `.txt`, `.pines` or `.plf` files,
resolved relative to the containing file. When leaving a modified page via
a link, Back, Forward, or the actions dashboard, Pines automatically saves it.
Only quitting still asks what to do with unsaved edits. Files are cached
during the session, not merged with external edits. Pines uses a
best-effort file-stat check to refuse saving or reopening an externally changed
file. If a save conflicts with an external edit, Pines attempts to preserve
unsaved edits in a separate `*.recovery-*.txt` file beside the original. The
original is untouched; the current document stays dirty. Restart after external
modifications; do not edit the same file concurrently.
Backlinks do not recursively scan the whole filesystem or count whole-file links without an anchor.
Web URLs are copied into Pines' internal clipboard when followed, not executed.
CamelCase auto-linking, PDF launching, persistent indexing, link autocomplete and
cross-file anchor rename/refactoring are deferred.

When pasting a branch, colliding anchors are renamed to unique identifiers and
unambiguous internal `[[#anchor]]` references within that copy are updated.
Title links, file-qualified links and links to nodes outside the copied subtree
are left unchanged. Check such links when pasting between different documents.
A pasted anchor link copied with F9 is local to the original document; use
F10/g to copy a file-qualified link if pasting into a different document.
Portable links are relative to the source file's containing directory. If
linking between different subfolders, adjust the relative path manually;
Pines does not yet support notebook-root-relative targets.

## Mind-map view (v0.4.0)

**F7** opens a horizontal tree map of the same outline. The selected branch is
expanded on entry. Branches reuse the existing outline's folding state; changing
folds is a view operation, not a document edit. Node labels are limited to 32
terminal columns in the map; Enter opens the normal editor with the full source.
The map scrolls automatically to keep the selection visible.

| Key | Action in mind-map view |
|---|---|
| Left / Right | Parent / first child (does not add nodes on a leaf) |
| Up / Down | Previous / next sibling |
| `+` / `-` | Expand / collapse the selected node |
| `*` | Expand all nodes in the current focus |
| `f` | Focus the selected subtree |
| `u` | Widen focus to its parent |
| `a` | Return to whole-outline map |
| Enter | Edit selected bullet; returns to the map after editing |
| `o` / Ctrl-N | Add sibling / child using the regular editor |
| Ctrl-L | Follow a wiki link and return to outline view |
| F2 / Ctrl-S | Save |
| F4 / F5 / F6 | LaTeX display, math style, theme |
| Esc / F7 / `q` | Return to the outline at the selected bullet |

The native renderer uses ASCII connectors and terminal-cell-aware clipping;
it works with monochrome and existing colour schemes. There is no separate map
file, PHP dependency or h-m-m source code. This is a hierarchical mind map,
not a graph of cross-links. Graph visualization, freely positioned nodes,
independent panning, multiline labels and graphical exports are later work.

## Copy and paste (v0.3.2)

Pines has an **internal clipboard**, not the operating system clipboard.
This means Ctrl-C and Ctrl-V work **within one running Pines instance**;
they do not exchange data automatically with other programs or with a
separate Pines process.

- In outline mode, select a node and press Ctrl-C (`y` also works). It copies
  the complete subtree, including checkboxes, fold state, LaTeX source and
  action tags. Navigate to another node and press Ctrl-V (`p` also works).
  The copy is inserted as its next sibling and receives its own independent
  children. Repeat Ctrl-V to duplicate it again.
- If the outline is empty, Ctrl-V creates a top-level node from the clipboard.
- In text-edit mode, Ctrl-C copies the *whole editing line*, and Ctrl-V inserts
  its text at the cursor. Text copied from an outline node uses the original
  text, not its rendered equation. Only the line text is pasted when editing,
  not child nodes.
- Desktop clipboards (typically Ctrl-Shift-C / Ctrl-Shift-V in Linux
  terminals) are controlled by the terminal emulator, not by Pines; paste
  multiline external text cautiously, since bracketed paste is not yet
  implemented.

**Changed shortcut:** Ctrl-C formerly quit the application. It now copies;
use **Ctrl-Q** to quit. No cut command has been added yet.

## Date and time stamps (v0.3.2)

Within a line, Ctrl-D still inserts `YYYY-MM-DD`. New **Ctrl-T** inserts the
current *machine-local* time as `D-Mmm-YYYY HH:MM (wk.XX)`; e.g.,
`3-Dec-2026 22:10 (wk.49)`. `wk.XX` is the ISO-8601 week number, which starts
on Monday and can cross calendar-year boundaries. If the machine has the
wrong timezone configured, the inserted time will be wrong too.

## Action items

Any open checkbox node is an action item. Add a plain-text priority tag anywhere
in its text:

```
[ ] Send form to Tejus #high
[ ] Fix save bug #urgent
[x] Call gardener #low
```

Press **F3** to show open actions from the current page and sibling `.txt`,
`.pines`, and `.plf` notebook files, grouped as urgent, high, medium, low and
untagged. When multiple pages are present, tasks display their source filename.
Enter jumps to the actual node, changing pages if needed. Space marks the item
done: edits to other pages are checked for outside changes and saved
immediately; edits to the current page follow normal save behaviour. F4
switches math between rendered and source, and Esc or q returns to the
outline. The dashboard is only a view over the plain-text files; there is no
separate database. Folder scans are on demand and non-recursive. Other pages
are never rewritten merely by opening F3.

## Possible orphan page review (F11 / uppercase O)

Removing a wiki link **does not delete its target**. Pages can have multiple
incoming links, references from folders Pines does not scan, or valuable
content of their own. Auto-deleting a link target would risk data loss.

Press **F11** or uppercase **O** in outline mode to inspect *possible orphan
stubs* in the same folder. Pines lists only pages with a single plain anchored
heading, no children, a filename matching that heading's generated slug, and
no incoming wiki link found in the notebook scan. It deliberately excludes
pages containing notes, tasks or multiple bullets. It also excludes the
currently open page. Pages created in previous versions may qualify.

Select a candidate and explicitly confirm to **move**, not delete, its file
into `.pines-trash/` under the notebook folder. Existing trash files are never
intentionally overwritten; collision-safe names are used. You may restore a
page manually by moving it back to its original location. Moving a page does
not change links in other documents. The link index is only folder-scoped:
these are *possible* orphans, not a proof of global unreferenced status.
If you edited links just before invoking F11, Pines saves the current note
before scanning; it aborts the review if that save fails.

## Colour themes and comfortable mathematical notation (v0.3.1)

Pines starts with **Solarized Dark** and **readable maths**. On a normal
terminal, all characters use the same font size. Unicode's dedicated
superscripts/subscripts can therefore look unusually small. Pines offers two
rendering modes without changing the saved LaTeX:

```text
LaTeX source                 Readable (default)         Compact (F5)
$E = mc^2$                  E = mc^2                  E = mc²
$L_n = \sqrt{D_n\tau_n}$    L_n = √(D_(n) τ_n)       Lₙ = √(Dₙ τₙ)
$x_{ij}$                    x_(ij)                   x_(ij)
```

F5 toggles between styles; F4 still shows the exact LaTeX source. `^` and `_`
are ordinary, full-height glyphs in readable mode. For genuine larger
mathematical typesetting, a graphical renderer would be required.

Press **F6** to preview and select one of these themes:
Solarized Dark, Solarized Light, Gruvbox Dark, Nord, PalmLeaf, Amber CRT,
Phosphor Green, or Graphite. Colour themes change only the terminal view.
They do not change the outline file or mark it dirty. Math style and theme
selection persist in `~/.config/pines/config.json` (or
`$XDG_CONFIG_HOME/pines/config.json`). You can also edit this simple JSON
configuration by hand.

The curses theme engine uses the nearest colours supported by the terminal:
256-colour terminals give the best approximation. Limited-colour and
monochrome terminals get a graceful fallback. It does not redefine your
terminal's global colour palette. For consistent colour and glyph rendering,
set the terminal to a UTF-8 locale and use a font with good mathematical
coverage.

## Mathematics

Put LaTeX between `$...$` or `\(...\)` anywhere in a node, or a whole
equation between `$$...$$`. The outline and the action list show it as
readable notation by default; the file and the editor keep the LaTeX
exactly as typed:

```text
You type                                 The outline shows (readable mode)
Diffusion: $L_n = \sqrt{D_n\tau_n}$      Diffusion: L_n = √(D_(n) τ_n)
Poisson: $\nabla^2\phi = -\frac{\rho}{\epsilon}$
                                         Poisson: ∇^(2)ϕ = −(ρ/ϵ)
$J_n = qD_n\frac{dn}{dx}$                 J_n = qD_(n)(dn/dx)
$\langle\psi|\hat{H}|\psi\rangle$       ⟨ψ|Ĥ|ψ⟩
$\int_0^\infty e^{-x}\,dx = 1$          ∫_0^∞ e^(−x) dx = 1
```

- Enter opens the editor on the LaTeX source; Enter renders the edited node,
  Esc cancels. Other rows stay rendered while you edit.
- F5 toggles between readable and compact mathematical scripts.
  Neither mode alters the stored LaTeX.
- F4 switches the whole view, outline and action list, between rendered math
  and LaTeX source; the status line shows `[LaTeX]` while the source is shown.
  The switch changes only the view: never the tree, the file or the
  unsaved-changes marker.
- Anything the renderer does not support stays as written, delimiters
  included, so nothing is shown wrong or silently dropped.

### Delimiters

- `\(...\)` is unambiguous; use it wherever a dollar could be a price.
- `$$...$$` is display math, shown on the node's one line. A pair of dollars
  is always this delimiter, never two inline ones: write `$x$ $y$` or
  `\(x\)\(y\)`, not `$x$$y$`. Three or more dollars in a row are plain text.
- `$...$` follows Pandoc's rule for prices: the opening `$` must be followed
  by a non-space, the closing `$` must follow a non-space and must not be
  followed by a digit, and it is the very next dollar sign. So
  `Costs $5 and $10` and `$5-$10` stay text, while
  `I paid $5 for a $\alpha$-particle` renders only `α`.
- A dollar or `\(` after an odd number of backslashes is escaped (`\$5`);
  after an even number it is a delimiter (`\\$x$`). Escapes are shown as
  typed, since text outside math is never changed.
- A span never continues into another node, and spans with only white space
  inside are not math.

### What is rendered

- Greek letters, `\alpha` to `\Omega`. Glyphs follow LaTeX's output, so
  `\phi` is ϕ and `\varphi` φ, `\epsilon` is ϵ and `\varepsilon` ε.
- Operators and relations: `+ - \pm \times \cdot \div`, `= \ne \le \ge \ll
  \approx \sim \equiv \propto`, arrows (`\to \Rightarrow \iff \mapsto`
  ...), set symbols (`\in \subset \cup \cap` ...), logic (`\forall \exists
  \neg \land`).
- Scripts: `x^2`, `x_n`, `x_{ij}`, primes `f'`, degrees `90^\circ`, daggers
  `a^\dagger`.
- `\frac`, `\dfrac`, `\tfrac`; `\sqrt`, `\sqrt[3]`, `\sqrt[4]`.
- `\sum \prod \int \iint \iiint \oint` and `\lim` with limits;
  `\partial \nabla \infty \hbar \ell \cdots`.
- `\sin \cos \tan \log \ln \exp \det \max \min` and the other standard
  function names, plus `\operatorname{...}`.
- Accents on one symbol: `\hat \bar \vec \dot \ddot \tilde \check \overline`.
- `\mathbf{E}` (𝐄), `\mathbb{R}` (ℝ), `\mathcal{L}` (ℒ), `\mathrm`, `\text`.
- Bra-kets: `\langle \rangle |`, `\bra{}`, `\ket{}`, `\braket{a|b}`;
  delimiters with `\left \right \middle \big`; spacing `\, \; \quad ~`.

The complete grammar and symbol tables are in `pines/mathrender.py`.

How the linear form keeps the meaning:

- Spacing follows TeX's rules, not the spaces in the source:
  `E=mc^2` and `E = mc^2` both show as `E = mc^2` in readable
  mode, or `E = mc²` in compact mode.
- In compact mode, a script uses Unicode super/subscripts only if every character has one;
  otherwise it is written `^(...)` or `_(...)`: `e^(iπ)`, `x_(ij)`.
  For a *single* unsupported letter, compact mode uses the simpler full-size
  fallback `_c`, `_g`, etc. Unicode has no genuine subscript c/g, so a
  completely typographic rendition is impossible in a character terminal.
  The renderer now separates independently scripted factors (e.g. `N_c Nᵥ`)
  to prevent them from running together.
- Fractions become `a/b`, with parentheses around compound numerators or
  denominators (`h/(2π)`, `(a+b)/(c+d)`), and around a fraction beside
  neighbouring factors (`(1/2)mv^2`, `−(ρ/ϵ)`).
- `\sqrt` puts parentheses around compounds, and around a single
  radicand if the next factor would otherwise be included accidentally:
  `\sqrt{x}y` is shown as `√(x)y`, not `√xy`.
- Readable scripts gain parentheses where another factor would otherwise
  make them ambiguous: `e^xy` shows as `e^(x)y`.

### Limitations

- One screen row per node: no stacked fractions, matrices or multi-line
  derivations. Long rows are cut at the window edge as before; the editor
  and F4 show the full source.
- Shown as LaTeX source (unsupported): environments (`\begin{...}`), `&`,
  `\\`, `\binom`, `\over`, `\boldsymbol`, `\mathfrak`, user macros
  (`\newcommand`, `\def`), accents over several symbols (`\vec{AB}`), roots
  other than square, cube and fourth, `\braket{a}` and `\braket{a}{b}`
  (they mean different things in the braket and physics packages), and
  `\[...\]` delimiters.
- Unicode has no subscript capitals, and some letters have no superscript
  form (q, C, F, Q, S, X, Y, Z), so those scripts use `_(...)` and `^(...)`.
- Bold, script and double-struck letters come from Unicode's mathematical
  alphabets. A font without them shows boxes; F4 shows the source.
- Math symbols are assumed to be one column wide. Terminals that draw
  East Asian "ambiguous width" characters double-width will misalign rows.
- Very long nodes (over 4000 characters), formulas over 1000 characters and
  nesting deeper than 20 levels are shown as source.
- A terminal whose encoding cannot show a rendering (for example `LANG=C`)
  gets the source for that formula.
- Notes are data: nothing in a note is executed or expanded. There is no
  macro definition, file inclusion or evaluation.

## File format

```
Groceries
<tab>[ ] milk
<tab>[x] bread
<tab><tab>wholemeal
Ideas
```

- Each leading tab is one level; a node's parent is the nearest line above
  with fewer tabs. A line indented deeper than one level below that line is
  simply its child.
- `[ ] ` marks an open item and `[x] ` a done one (`[X] ` is read too). The
  space is required, so `[1] note` stays plain text; an item without text is
  written `[ ]` or `[x]`.
- Text is kept verbatim, spaces and backslashes included, so LaTeX is stored
  exactly as typed. A blank line is an empty node.
- `\n`, `\r\n` and `\r` line endings are read, `\n` is written. Files are
  UTF-8; a byte order mark is ignored.
- Fold state is not saved: an outline always opens folded.

A file in this form reads back identically after a save, byte for byte, and
`loads(dumps(tree))` rebuilds any tree's texts, checkboxes and shape. (Files
in other forms, with CRLF endings, a byte order mark or `[X]`, are written in
this form.) Saving is atomic: the text goes to a temporary file in the same
folder, which then replaces the original (its permissions are kept, and a
symlink is followed). The full specification is the docstring of
`pines/textfile.py`.

The model, the file format and the math renderer work without curses:

```python
from pines import load, render_math, save

tree = load("examples/physics.txt")
for node in tree.walk():
    print("  " * node.depth + render_math(node.text))
save(tree, "copy.txt")
```

## Tests

```sh
python3 -m unittest discover -v
```

The UI tests drive the real `App` with scripted key presses against a fake
screen, so no terminal is needed; they are skipped if curses is missing.
`tests/test_mathrender.py` also checks the renderer on thousands of random
formulas and random input.

## Layout

```
pyproject.toml
README.md
CHANGELOG.md
DESIGN.md              Tines analysis, decisions, what was left out
examples/tutorial.txt  a tutorial outline: open it first
examples/physics.txt   semiconductor physics, quantum mechanics, optics, EM
examples/linked-notes.txt  wiki links, anchors, mind map demo
examples/linear-algebra.txt  cross-file link target
pines/
  __init__.py          public API: Node, Status, Tree, load(s), save, dumps,
                       collect_actions, render_math
  __main__.py          command line: pines [FILE]
  model.py             Node, Status, Tree: structure and edits, no I/O
  textfile.py          the text format and atomic saving
  actions.py           action items and notebook-wide priorities (F3)
  mathrender.py        LaTeX math to Unicode: delimiters, parser, symbol tables
  links.py             wiki-link parsing, indexing and anchor-safe paste
  mindmap.py           native horizontal tree layout and viewport
  orphans.py           conservative orphan-stub identification (F11)
  ui.py                curses: key table, outline view, line editor, prompts
tests/
  test_model.py
  test_textfile.py
  test_actions.py
  test_mathrender.py
  test_ui.py
  test_031.py
  test_032.py
  test_links.py
  test_mindmap.py
  test_043.py
```
