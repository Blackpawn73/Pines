"""Action item extraction for Pines.

Actions are ordinary outline nodes with an open checkbox. Priority is encoded
as a plain text tag in the node text: #urgent, #high, #medium or #low.
The source of truth remains the outline tree; this module builds only a view.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
import re

from .model import Node, Status, Tree

PRIORITIES = ("urgent", "high", "medium", "low")
PRIORITY_ORDER = {name: index for index, name in enumerate(PRIORITIES)}
UNTAGGED = "untagged"
_PRIORITY_RE = re.compile(r"(?<!\w)#(urgent|high|medium|low)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ActionItem:
    """A parsed action item, pointing back to its source node."""

    node: Node
    text: str
    priority: str
    path: tuple[str, ...]


def priority_of(text: str) -> str:
    """Return the first priority tag in text, or 'untagged'."""
    match = _PRIORITY_RE.search(text)
    return match.group(1).lower() if match else UNTAGGED


def clean_text(text: str) -> str:
    """Text shown in the action dashboard, without priority tags."""
    text = _PRIORITY_RE.sub("", text)
    return " ".join(text.split())


def node_path(node: Node) -> tuple[str, ...]:
    """Human-readable ancestor text, top level first, excluding the node itself."""
    parents = []
    parent = node.parent
    while parent is not None and parent.parent is not None:  # skip invisible root
        parents.append(parent.text)
        parent = parent.parent
    return tuple(reversed(parents))


def collect_actions(tree: Tree) -> list[ActionItem]:
    """All open action items, grouped order-ready by priority and document order."""
    items = [
        ActionItem(node, clean_text(node.text), priority_of(node.text), node_path(node))
        for node in tree.walk()
        if node.status is Status.TODO
    ]
    return sorted(items, key=lambda item: PRIORITY_ORDER.get(item.priority, len(PRIORITIES)))


@dataclass(frozen=True)
class NotebookActionItem(ActionItem):
    """An action in a specific notebook page, with its live source node."""

    document_key: str


def collect_notebook_actions(pages: Mapping[str, Tree], current: str) -> list[NotebookActionItem]:
    """Combine open tasks from notebook pages, preserving source identity.

    Priority is the primary sort. Within each priority group, the current
    page comes first, then other pages alphabetically, retaining node order.
    No user file is modified to construct this read-only view.
    """
    combined = []
    for key, tree in pages.items():
        for item in collect_actions(tree):
            combined.append(NotebookActionItem(
                item.node, item.text, item.priority, item.path, key))
    return sorted(combined, key=lambda item: (
        PRIORITY_ORDER.get(item.priority, len(PRIORITIES)),
        0 if item.document_key == current else 1,
        "" if item.document_key == current else Path(item.document_key).name.casefold(),
    ))
