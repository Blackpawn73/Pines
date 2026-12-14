"""Native wiki links. Indexes are disposable views of the original tree.

Syntax: [[title]], [[Parent:Child]], [[#anchor]], [[target|label]], and
[[relative.txt#anchor]]. A trailing ^anchor names a node permanently within
its document. No link is ever executed; math spans are not interpreted as links.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import re
import unicodedata
from pathlib import Path

from .mathrender import find_math
from .model import Node, Tree

_ANCHOR = re.compile(r"(?:^|\s)\^([A-Za-z][A-Za-z0-9_-]*)\s*$")
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
_LINK = re.compile(r"\[\[([^\[\]\r\n]+)\]\]")
_SUFFIXES = {".txt", ".pines", ".plf"}


@dataclass(frozen=True)
class Link:
    start: int
    end: int
    target: str
    label: str
    explicit_label: bool


def _escaped(text: str, pos: int) -> bool:
    count = 0
    while pos > 0 and text[pos - 1] == "\\":
        count += 1
        pos -= 1
    return bool(count % 2)


def find_links(text: str) -> list[Link]:
    """Return explicit links, skipping escaped openings and LaTeX spans."""
    math = find_math(text) if "[[" in text else []
    spans = iter(math)
    span = next(spans, None)
    result = []
    for match in _LINK.finditer(text):
        while span is not None and span.end <= match.start():
            span = next(spans, None)
        if (span is not None and span.start < match.end()) or _escaped(text, match.start()):
            continue
        target, sep, label = match.group(1).partition("|")
        target = target.strip()
        if not target or (sep and not label.strip()):
            continue
        result.append(Link(match.start(), match.end(), target, label.strip() if sep else target, bool(sep)))
    return result


def split_anchor(text: str) -> tuple[str, str | None]:
    """Only a final whitespace-separated ^identifier is an anchor."""
    match = _ANCHOR.search(text)
    if match is None:
        return text, None
    if any(s.start <= match.start(1) < s.end for s in find_math(text)):
        return text, None
    return text[:match.start()].rstrip(), match.group(1)


def display_parts(text: str) -> list[tuple[str, bool]]:
    """Visible text segments, with a marker for link labels (source untouched)."""
    text, _ = split_anchor(text)
    result, start = [], 0
    for link in find_links(text):
        if link.start > start:
            result.append((text[start:link.start], False))
        result.append((link.label, True))
        start = link.end
    if start < len(text):
        result.append((text[start:], False))
    return result


def display_text(text: str) -> str:
    return "".join(part for part, _ in display_parts(text))


def node_path(node: Node) -> tuple[str, ...]:
    return tuple(display_text(n.text).strip() for n in reversed([node, *[p for p in node.ancestors() if p.parent is not None]]))


def describe(node: Node) -> str:
    return " / ".join(part or "(empty)" for part in node_path(node))


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True)
class Target:
    kind: str  # title, path, anchor, file, external, invalid
    value: str
    fragment: str = ""


def parse_target(target: str) -> Target:
    """Only explicit relative text-file names can switch documents."""
    if target.startswith("#"):
        return Target("anchor", target[1:]) if _ID.fullmatch(target[1:]) else Target("invalid", target)
    # URL schemes are not hierarchical note paths. Do not execute them.
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", target) or target.lower().startswith(("mailto:", "file:")):
        return Target("external", target)
    file, sep, fragment = target.partition("#")
    path = Path(file)
    if path.suffix.lower() in _SUFFIXES:
        if path.is_absolute() or file.startswith("~") or "\x00" in file or (sep and not _ID.fullmatch(fragment)):
            return Target("invalid", target)
        return Target("file", file, fragment)
    if target.startswith(("./", "../", "/", "~")) or "\x00" in target:
        return Target("invalid", target)
    if ":" in target:
        parts = target.split(":")
        return Target("path", target) if all(part.strip() for part in parts) else Target("invalid", target)
    return Target("title", target)


class LinkIndex:
    """Rebuild after edits; no stale index, no hidden database."""
    def __init__(self, tree: Tree):
        self.nodes = list(tree.walk())
        self.anchors = defaultdict(list)
        self.titles = defaultdict(list)
        self.paths = defaultdict(list)
        self.outgoing = {}
        paths = {tree.root: ()}
        for node in self.nodes:
            title, anchor = split_anchor(node.text)
            title = normalized(title)
            path = paths[node.parent] + (title,)
            paths[node] = path
            if title:
                self.titles[title].append(node)
            self.paths[path].append(node)
            if anchor:
                self.anchors[anchor.casefold()].append(node)
            self.outgoing[node] = find_links(node.text)

    def resolve(self, target: Target | str) -> list[Node]:
        if isinstance(target, str):
            target = parse_target(target)
        if target.kind == "anchor":
            return list(self.anchors.get(target.value.casefold(), ()))
        if target.kind == "title":
            return list(self.titles.get(normalized(target.value), ()))
        if target.kind == "path":
            path = tuple(normalized(p) for p in target.value.split(":"))
            return list(self.paths.get(path, ()))
        return []

    def backlinks(self, target: Node) -> list[Node]:
        """Only uniquely resolved incoming links count; include folded nodes."""
        return [node for node, outgoing in self.outgoing.items()
                if any(self.resolve(link.target) == [target] for link in outgoing)]


def fresh_anchor(text: str, used: set[str]) -> str:
    base = unicodedata.normalize("NFKD", display_text(text)).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:48].rstrip("-") or "node"
    if not base[0].isalpha():
        base = "node-" + base
    result, count = base, 2
    while result.casefold() in used:
        result = f"{base}-{count}"
        count += 1
    return result


def page_filename(title: str) -> str:
    """Suggest a conservative, portable filename for a wiki page.

    The label stays in the source link, so filenames need not reproduce every
    accented/Unicode character. The caller must handle collisions and create
    the file exclusively rather than overwriting an existing page.
    """
    stem = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    stem = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")[:60].rstrip("-")
    return (stem or "note") + ".txt"


def prepare_paste(node: Node, tree: Tree) -> None:
    """Copied anchors must not collide. Remap unambiguous intra-copy #links.

    Leave title/path links and explicitly file-qualified links as written.
    Duplicate anchors in a source branch are not silently resolved.
    """
    used = set(LinkIndex(tree).anchors)
    branch = [node, *node.descendants()]
    counts = Counter(anchor.casefold() for item in branch if (anchor := split_anchor(item.text)[1]))
    remap = {}
    for item in branch:
        text, anchor = split_anchor(item.text)
        if anchor is None:
            continue
        key = anchor.casefold()
        if key in used:
            new = fresh_anchor(anchor, used)
            item.text = f"{text} ^{new}" if text else f"^{new}"
            if counts[key] == 1:
                remap[key] = new
            used.add(new.casefold())
        else:
            used.add(key)
    if remap:
        for item in branch:
            for link in reversed(find_links(item.text)):
                target = parse_target(link.target)
                if target.kind == "anchor" and target.value.casefold() in remap:
                    label = f"|{link.label}" if link.explicit_label else ""
                    item.text = item.text[:link.start] + f"[[#{remap[target.value.casefold()]}{label}]]" + item.text[link.end:]
