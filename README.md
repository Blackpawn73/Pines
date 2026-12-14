# Pines

**A plain-text outliner for the terminal.** Keep a derivation, a reading list and a set of lecture notes in ordinary UTF-8 files. Link a question in one outline to its answer in another. Switch to a mind map whenever you want to see how the ideas fit together.

[Download the public beta](https://github.com/Blackpawn73/Pines/releases/tag/v0.4.10) · [User guide](GUIDE.md) · [Keyboard shortcuts](GUIDE.md#keys) · [Report a problem](https://github.com/Blackpawn73/Pines/issues)

![Pines shows a shot-noise calculation, reveals the LaTeX source, follows a backlink and focuses a mind map on one branch.](Pines-demo.gif)

The demo uses [optics.txt](examples/optics.txt). Pines displays supported LaTeX as Unicode and keeps the original formula in the file. The outline uses one line per bullet and one tab per level.

## Try it in a minute

Download [pines-v0.4.10.zip](https://github.com/Blackpawn73/Pines/releases/download/v0.4.10/pines-v0.4.10.zip), extract it and open a UTF-8 terminal in the folder containing `pyproject.toml`. Use Python 3.9 or newer.

**Linux and macOS** with Python and curses

```sh
python3 -m pines examples/optics.txt
```

**Windows PowerShell** — experimental support

```powershell
py -3 -m pip install windows-curses
py -3 -X utf8 -m pines examples/optics.txt
```

1. Press **+** on *Photons*, move down to *Shot noise* and press **+** again.
2. Press **F4** to switch between the LaTeX formula and its readable form.
3. With *Shot noise* selected, press **F8** to see which lecture links to it. Press **Esc** to return.
4. Press **F7** for the mind map, then **f** to focus on the selected branch. **Esc** returns to the outline.

Press **F1** for help, **F2** to save and **Ctrl+Q** to quit. To start your own notebook, replace `examples/optics.txt` with a path such as `notes.txt`. The first save creates the file.

## Working across pages

- Follow wiki links with **Ctrl+L** and go back with **Ctrl+B**.
- Press **/** to search text and tags across the notebook folder. Save a frequent query with **Ctrl+S** in search.
- Press **F3** to review open tasks across pages by priority.
- Choose one of eight themes with **F6**. Theme settings live outside the notes.

For an installation that stays in one folder across upgrades, see [Install and update](GUIDE.md#install-and-update). Use the named release ZIP with `pines_update.py`. GitHub’s automatic source archives have a different folder layout.

## Beta status

The Linux test suite covers editing, storage, navigation and updates. Native Windows repaint behaviour and installer rollback still need verification. Keep backups of important notes and avoid editing the same file in multiple sessions. When reporting a problem, include your OS, terminal, Python version and the shortest sequence of keys that reproduces it. Use fictional notes in public reports.

## Project and credits

[Padmakumar R. Rao](https://github.com/Blackpawn73) created and maintains Pines as an independent project. He defined the requirements, guided the design and tested the editor. [Research profile at TU Delft](https://ei.tudelft.nl/People/bio.php?id=818).

OpenAI’s ChatGPT (Codex) wrote much of the Python implementation and helped with testing, debugging and documentation under Rao’s direction.

Pines is a Python reimplementation inspired by [Tines](https://github.com/larrykollar/tines) and hnb. See the [design notes](DESIGN.md) for the differences and the [changelog](CHANGELOG.md) for the release history.

[MIT licence](LICENSE) · [Citation](CITATION.cff)
