"""The outline model: nodes in a tree, independent of files and terminals.

Tines links every node to its neighbours with four raw pointers (up/down are
siblings, left is the parent, right the first child) and has no root object,
so an empty document needs a placeholder "temp" node and every edit is pointer
surgery. Pines gives each node a list of children and hangs the top level off
an invisible root node, so an outline may be empty and every structural edit
is a list operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterable, Iterator


class Status(Enum):
    """A node's checkbox (Tines: attributes type="todo" and done="yes"/"no")."""

    NONE = "none"
    TODO = "todo"
    DONE = "done"


@dataclass(eq=False)  # nodes compare and hash by identity
class Node:
    """One outline entry: a line of text, an optional checkbox, a fold state."""

    text: str = ""
    status: Status = Status.NONE
    expanded: bool = False
    children: list[Node] = field(default_factory=list, repr=False)
    parent: Node | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        for child in self.children:
            child.parent = self

    def clone(self) -> Node:
        """Independent deep copy of this node and all its descendants.

        Copying is iterative so even unusually deep outlines avoid Python's
        recursion limit. The copied root is detached; each copied child is
        linked only to its copied parent. Never copy the invisible Tree root.
        """
        root = Node(self.text, self.status, self.expanded)
        stack = [(self, root)]
        while stack:
            original, destination = stack.pop()
            for child in original.children:
                duplicate = destination.append(Node(child.text, child.status, child.expanded))
                stack.append((child, duplicate))
        return root

    # -- relatives ---------------------------------------------------------

    def ancestors(self) -> Iterator[Node]:
        """Parent, grandparent, ... up to and including the invisible root."""
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def descendants(self) -> Iterator[Node]:
        """Every node below this one, in document order."""
        return _preorder(self.children, lambda node: True)

    @property
    def depth(self) -> int:
        """Nesting level: 0 for top-level nodes."""
        return sum(1 for _ in self.ancestors()) - 1

    @property
    def index(self) -> int:
        """Position among its siblings."""
        return self.parent.children.index(self)

    @property
    def prev_sibling(self) -> Node | None:
        i = self.index
        return self.parent.children[i - 1] if i > 0 else None

    # -- linking -----------------------------------------------------------

    def insert(self, index: int, child: Node) -> Node:
        """Attach `child` (with its subtree) at `index` among this node's children.

        `child` is detached from its old parent first; `index` refers to the
        children list after that.
        """
        if child is self or child in self.ancestors():
            raise ValueError("a node cannot be moved into its own subtree")
        child.detach()
        child.parent = self
        self.children.insert(index, child)
        return child

    def append(self, child: Node) -> Node:
        return self.insert(len(self.children), child)

    def detach(self) -> Node:
        """Unlink this node (and its subtree) from its parent."""
        if self.parent is not None:
            self.parent.children.remove(self)
            self.parent = None
        return self

    # -- checkbox ----------------------------------------------------------

    def toggle_todo(self) -> None:
        """Add an unticked checkbox, or remove the checkbox (Tines: toggle_todo)."""
        self.status = Status.TODO if self.status is Status.NONE else Status.NONE

    def toggle_done(self) -> None:
        """Tick or untick the checkbox; plain nodes are left alone (Tines: toggle_done)."""
        if self.status is not Status.NONE:
            self.status = Status.TODO if self.status is Status.DONE else Status.DONE


class Tree:
    """An outline. Top-level nodes are the children of an invisible root."""

    def __init__(self, nodes: Iterable[Node] = ()) -> None:
        self.root = Node(expanded=True)
        for node in nodes:
            self.root.append(node)

    # -- traversal ---------------------------------------------------------

    def walk(self) -> Iterator[Node]:
        """Every node, depth-first in document order."""
        return self.root.descendants()

    def visible(self, focus: Node | None = None) -> list[Node]:
        """The rows of the outline view, top to bottom.

        A node's children are shown when it is expanded. The ancestors of
        `focus` count as expanded too: as in Tines, the cursor can step into a
        collapsed branch, which folds up again once the cursor leaves it.
        """
        path = set(focus.ancestors()) if focus is not None else set()
        return list(_preorder(self.root.children, lambda node: node.expanded or node in path))

    # -- structural edits --------------------------------------------------

    def insert_sibling(self, node: Node, text: str = "") -> Node:
        """Add a node right after `node` and return it (Tines: insert_below).

        Next to a checkbox item the new node gets an unticked checkbox too.
        """
        status = Status.NONE if node.status is Status.NONE else Status.TODO
        return node.parent.insert(node.index + 1, Node(text, status))

    def insert_child(self, parent: Node, text: str = "") -> Node:
        """Append a node as the last child of `parent`, expanded so it shows.

        Pass `tree.root` to add a top-level node. Children of a checkbox item
        start with an unticked checkbox (as Tines does).
        """
        status = Status.NONE if parent.status is Status.NONE else Status.TODO
        parent.expanded = True
        return parent.append(Node(text, status))

    def delete(self, node: Node) -> Node | None:
        """Remove `node` and its subtree, and return the node to focus next.

        That is the next sibling, else the previous one, else the parent;
        None when a top-level node leaves no siblings behind.
        """
        parent, i = node.parent, node.index
        node.detach()
        siblings = parent.children
        if i < len(siblings):
            return siblings[i]
        if i > 0:
            return siblings[i - 1]
        return None if parent is self.root else parent

    def move_sibling(self, node: Node, direction: int) -> bool:
        """Swap a node with its previous (-1) or next (+1) sibling.

        The parent, descendants, fold state and node identities stay intact.
        At either end of the sibling list, leave the tree unchanged.
        """
        if direction not in (-1, 1):
            raise ValueError("direction must be -1 or +1")
        if node.parent is None:
            return False
        siblings = node.parent.children
        i = node.index
        j = i + direction
        if not 0 <= j < len(siblings):
            return False
        siblings[i], siblings[j] = siblings[j], siblings[i]
        return True

    def indent(self, node: Node) -> bool:
        """Make `node` the last child of the sibling above it (Tines: movenode right).

        The new parent is expanded so the node stays in view. Returns False,
        changing nothing, when there is no sibling above.
        """
        above = node.prev_sibling
        if above is None:
            return False
        above.expanded = True
        above.append(node)
        return True

    def outdent(self, node: Node) -> bool:
        """Move `node` to just after its parent (Tines: movenode left).

        Siblings below it stay with the old parent. Returns False, changing
        nothing, for a top-level node.
        """
        parent = node.parent
        if parent is self.root:
            return False
        parent.parent.insert(parent.index + 1, node)
        return True


def _preorder(nodes: list[Node], descend: Callable[[Node], bool]) -> Iterator[Node]:
    """Depth-first walk over `nodes`, entering a node's children only when
    descend(node) is true. Iterative, so deep outlines cannot hit the
    recursion limit."""
    stack = list(reversed(nodes))
    while stack:
        node = stack.pop()
        yield node
        if descend(node):
            stack.extend(reversed(node.children))
