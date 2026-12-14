"""Command line entry point: ``pines [FILE]`` or ``python -m pines [FILE]``."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .model import Tree
from .textfile import load

DEFAULT_FILE = "~/.pines.txt"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pines", description="A minimal terminal outliner inspired by Tines."
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=DEFAULT_FILE,
        help=f"tab-indented outline to edit, created on first save (default: {DEFAULT_FILE})",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    path = os.path.expanduser(parser.parse_args(argv).file)

    try:
        tree = load(path)
    except FileNotFoundError:
        tree = Tree()  # a new outline
    except (OSError, UnicodeDecodeError) as exc:
        return fail(f"cannot read {path}: {exc}")
    try:
        import curses

        from .ui import run
    except ImportError as exc:  # e.g. Windows without the windows-curses package
        return fail(f"the terminal UI needs curses: {exc}")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("needs an interactive terminal")
    try:
        curses.setupterm()  # report an unknown $TERM here, not from inside curses
    except curses.error as exc:
        return fail(f"cannot use this terminal: {exc}")
    run(tree, path)
    return 0


def fail(message: str) -> int:
    print(f"pines: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
