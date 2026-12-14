"""The Pines file format: plain text, one node per line.

A line's leading tabs give the node's depth; its parent is the nearest line
above it with fewer tabs. An optional checkbox follows the tabs:

    Groceries
    <tab>[ ] milk
    <tab>[x] bread
    Ideas

This is the ASCII format of Tines (file_ascii.c) plus the "[X]" checkbox
output that Tines has switched off with #if 0. Details:

* Text is kept verbatim, spaces included. A blank line is an empty
  top-level node; deeper empty nodes keep their tabs.
* "[ ] " marks an open item, "[x] " or "[X] " a done one. The space is
  required, except on an item without text, written "[ ]" or "[x]".
* A line indented several levels below the line above it is simply a child
  of that line. (Tines nests such lines one level per line instead.)
* Line endings \\n, \\r\\n and \\r are all read; \\n is written. Files are
  UTF-8, and a byte order mark is ignored.
* Fold state is not stored: a loaded outline starts fully collapsed.

loads(dumps(tree)) rebuilds `tree` (texts, checkboxes and shape), except
that a plain node whose text begins with a checkbox marker comes back as a
checkbox item. dumps() raises ValueError for text that would break the line
structure: a line break, or a plain node's text starting with a tab.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil

from .model import Node, Status, Tree

_MARKERS = {"[ ]": Status.TODO, "[x]": Status.DONE, "[X]": Status.DONE}
_WRITTEN = {Status.TODO: "[ ]", Status.DONE: "[x]"}
_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def split_checkbox(line: str) -> tuple[Status, str]:
    """Split a leading checkbox marker off `line`.

    >>> split_checkbox("[ ] buy milk")
    (<Status.TODO: 'todo'>, 'buy milk')
    >>> split_checkbox("[X] pay rent")
    (<Status.DONE: 'done'>, 'pay rent')
    >>> split_checkbox("[x]")
    (<Status.DONE: 'done'>, '')
    >>> split_checkbox("[1] a reference; [ ]x is no marker either")
    (<Status.NONE: 'none'>, '[1] a reference; [ ]x is no marker either')
    """
    status = _MARKERS.get(line[:3])
    if status is not None and line[3:4] in ("", " "):
        return status, line[4:]
    return Status.NONE, line


def loads(source: str) -> Tree:
    """Parse outline text into a Tree."""
    tree = Tree()
    lines = _LINE_BREAK.split(source)
    if lines[-1] == "":  # a final line break ends the last line, it does not start one
        lines.pop()
    open_nodes = [(-1, tree.root)]  # (tabs, node) for each line that may still get children
    for line in lines:
        body = line.lstrip("\t")
        tabs = len(line) - len(body)
        while open_nodes[-1][0] >= tabs:
            open_nodes.pop()
        status, text = split_checkbox(body)
        node = open_nodes[-1][1].append(Node(text, status))
        open_nodes.append((tabs, node))
    return tree


def dumps(tree: Tree) -> str:
    """Render a Tree as outline text."""
    lines = []
    for number, node in enumerate(tree.walk(), start=1):
        if "\n" in node.text or "\r" in node.text:
            raise ValueError(f"line {number}: the text contains a line break")
        if node.status is Status.NONE:
            if node.text.startswith("\t"):
                raise ValueError(f"line {number}: the text starts with a tab")
            body = node.text
        else:
            marker = _WRITTEN[node.status]
            body = f"{marker} {node.text}" if node.text else marker
        lines.append("\t" * node.depth + body + "\n")
    return "".join(lines)


def load(path: str | os.PathLike[str]) -> Tree:
    """Read an outline file."""
    with open(path, encoding="utf-8-sig") as file:
        return loads(file.read())


def save(tree: Tree, path: str | os.PathLike[str]) -> None:
    """Write an outline file, atomically.

    The text goes to a temporary file next to the target, which then
    replaces the target in one step: a failed save leaves the old file as it
    was. A symlink is followed (the link stays), and the file keeps its mode.
    """
    data = dumps(tree)  # a ValueError here happens before anything is touched
    target = os.path.realpath(path)
    folder, name = os.path.split(target)
    temp = os.path.join(folder, f".{name}.{os.getpid()}.tmp")
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        with contextlib.suppress(FileNotFoundError):
            shutil.copymode(target, temp)
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise
