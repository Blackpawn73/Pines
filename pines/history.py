"""Bounded, identity-preserving undo/redo for changes to Pines outline trees.

Each edit captures its document before and after the operation, then retains
only *changed nodes* as a reversible patch. The temporary whole-tree scans
keep the integration straightforward, while patches avoid keeping a whole
copy of the notebook for each keystroke. Restoring in place preserves link and
navigation references to nodes, including deleted/reinserted subtrees.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .model import Node, Status, Tree


@dataclass(frozen=True)
class NodeState:
    text: str
    status: Status
    expanded: bool
    children: Tuple[Node, ...]


Snapshot = Dict[Node, NodeState]
Patch = Dict[Node, Optional[NodeState]]


def capture(tree: Tree) -> Snapshot:
    """Record all reachable nodes, using original node identities."""
    return {node: NodeState(node.text, node.status, node.expanded,
                            tuple(node.children))
            for node in (tree.root, *tree.walk())}


@dataclass
class Change:
    document_key: str
    before: Patch
    after: Patch
    cursor_before: Optional[Node]
    cursor_after: Optional[Node]
    description: str

    def restore(self, redo: bool = False) -> None:
        """Apply the selected side of a patch without replacing the tree."""
        target = self.after if redo else self.before
        # First restore content and child lists, clearing obsolete attachments.
        for node, state in target.items():
            if state is None:
                continue
            for child in node.children:
                if child not in state.children and child.parent is node:
                    child.parent = None
            node.text, node.status, node.expanded = (
                state.text, state.status, state.expanded)
            node.children = list(state.children)
        # Then establish all parent pointers, after all child lists are final.
        for node, state in target.items():
            if state is not None:
                for child in state.children:
                    child.parent = node
        for node, state in target.items():
            if state is None:
                node.parent = None


def difference(document_key: str, before: Snapshot, after: Snapshot,
               cursor_before: Optional[Node], cursor_after: Optional[Node],
               description: str) -> Optional[Change]:
    """Return a compact patch, or None if the tree is unchanged."""
    changed = {node for node in before.keys() | after.keys()
               if before.get(node) != after.get(node)}
    if not changed:
        return None
    return Change(document_key,
                  {node: before.get(node) for node in changed},
                  {node: after.get(node) for node in changed},
                  cursor_before, cursor_after, description)


class History:
    """Session-wide journal, newest first; recording edits invalidates redo."""

    def __init__(self, limit: int = 100) -> None:
        if limit < 1:
            raise ValueError("undo history limit must be positive")
        self.limit = limit
        self.undo_stack: list[Change] = []
        self.redo_stack: list[Change] = []

    def record(self, change: Optional[Change]) -> None:
        if change is not None:
            self.undo_stack.append(change)
            del self.undo_stack[:-self.limit]
            self.redo_stack.clear()

    def discard_page(self, key: str) -> None:
        """Forget edits to a page that was archived outside the journal."""
        self.undo_stack = [item for item in self.undo_stack if item.document_key != key]
        self.redo_stack = [item for item in self.redo_stack if item.document_key != key]
