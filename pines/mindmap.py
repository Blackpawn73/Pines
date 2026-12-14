"""A native horizontal tree layout for the terminal. No second document model.

Each depth has a shared x coordinate; each leaf gets a unique y coordinate.
Parents are centred over their visible children. Iterative layout avoids
recursion limits and never allocates a canvas the size of the whole notebook.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .model import Node, Tree


@dataclass(frozen=True)
class Entry:
    node: Node
    x: int
    y: int
    label: str
    width: int


@dataclass(frozen=True)
class Segment:
    x1: int
    y1: int
    x2: int
    y2: int


@dataclass(frozen=True)
class Layout:
    entries: tuple[Entry, ...]
    segments: tuple[Segment, ...]
    width: int
    height: int


def layout(tree: Tree, selected: Node | None, focus: Node | None,
           label: Callable[[Node], str], measure: Callable[[str], int]) -> Layout:
    """Layout a folded forest, temporarily revealing the selected node's path."""
    roots = [focus] if focus is not None else tree.root.children
    selected_path = set(selected.ancestors()) if selected is not None else set()
    nodes: list[tuple[Node, int]] = []
    visible_children = {}
    labels = {}
    widths: list[int] = []
    stack = [(node, 0) for node in reversed(roots)]
    while stack:
        node, depth = stack.pop()
        nodes.append((node, depth))
        children = node.children if node.expanded or node in selected_path else []
        visible_children[node] = children
        stack.extend((child, depth + 1) for child in reversed(children))
        text = label(node) or "(empty)"
        w = measure(text)
        labels[node] = (text, w)
        if depth == len(widths):
            widths.append(w)
        else:
            widths[depth] = max(widths[depth], w)
    xs = [0]
    for w in widths:
        xs.append(xs[-1] + w + 5)
    # Assign leaves in document order, then centre each parent over its children.
    ys, next_y = {}, 0
    for node, _ in nodes:
        if not visible_children[node]:
            ys[node] = next_y
            next_y += 2
    for node, _ in reversed(nodes):
        children = visible_children[node]
        if children:
            ys[node] = (ys[children[0]] + ys[children[-1]]) // 2
    entries = tuple(Entry(node, xs[depth], ys[node], *labels[node]) for node, depth in nodes)
    lookup = {entry.node: entry for entry in entries}
    segments = []
    for entry in entries:
        children = visible_children[entry.node]
        if not children:
            continue
        first, last = lookup[children[0]], lookup[children[-1]]
        trunk = first.x - 3
        segments.append(Segment(entry.x + entry.width, entry.y, trunk, entry.y))
        segments.append(Segment(trunk, first.y, trunk, last.y))
        for child in children:
            dest = lookup[child]
            segments.append(Segment(trunk, dest.y, dest.x - 1, dest.y))
    return Layout(entries, tuple(segments),
                  max((e.x + e.width for e in entries), default=0),
                  max((e.y + 1 for e in entries), default=0))


def sibling(node: Node, delta: int, focus: Node | None) -> Node:
    if node is focus or node.parent is None:
        return node
    peers = node.parent.children
    index = node.index + delta
    return peers[index] if 0 <= index < len(peers) else node


def viewport(current: int, start: int, length: int, room: int, extent: int) -> int:
    """Keep the selected entry visible; long entries show their left edge."""
    room = max(1, room)
    if start < current or length > room:
        current = start
    elif start + length > current + room:
        current = start + length - room
    return max(0, min(current, max(0, extent - room)))


def connector_cells(segments: tuple[Segment, ...], left: int, top: int,
                    width: int, height: int) -> dict[tuple[int, int], str]:
    """Rasterise only on-screen connectors. ASCII works in every terminal."""
    cells = {}
    for s in segments:
        if s.y1 == s.y2:
            if top <= s.y1 < top + height:
                for x in range(max(left, s.x1), min(left + width, s.x2 + 1)):
                    key = (s.y1 - top, x - left)
                    cells[key] = "+" if cells.get(key) in ("|", "+") else "-"
        elif left <= s.x1 < left + width:
            for y in range(max(top, s.y1), min(top + height, s.y2 + 1)):
                key = (y - top, s.x1 - left)
                cells[key] = "+" if cells.get(key) in ("-", "+") else "|"
    return cells
