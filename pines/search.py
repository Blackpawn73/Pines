"""Read-only full-notebook search and tag indexing.

The index is rebuilt on opening search, using the live (possibly dirty)
current page and the existing folder scan. Search results point to original
Node instances, so selecting one jumps to the exact sub-bullet, even when it
is folded. Nothing is written and no private database is created.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata
from typing import Mapping

from . import links
from .model import Node, Tree, Status
from .actions import priority_of, PRIORITIES
from .tags import canonical, is_tag_token, tags_in

# Handles both complete and half-typed quoted search phrases.
_TOKENS = re.compile(r'"[^"\n]*"?|\S+')


def normalized(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


@dataclass(frozen=True)
class SearchQuery:
    terms: tuple[str, ...]
    tags: frozenset[str]
    status: Status | None = None
    priority: str | None = None


def parse_query(query: str) -> SearchQuery:
    """Space-separated terms AND together; double quotes group phrases.

    @tag filters by effective tags (including ancestors), case-insensitively.
    An incomplete quote is accepted during live incremental typing.
    """
    words: list[str] = []
    tag_filters: set[str] = set()
    status = None
    priority = None
    for token in _TOKENS.findall(query):
        if token.casefold() == "is:open":
            status = Status.TODO
            continue
        if token.casefold() == "is:done":
            status = Status.DONE
            continue
        if token.casefold().startswith("priority:") and token[9:].casefold() in PRIORITIES:
            priority = token[9:].casefold()
            continue
        if token == "@":
            continue  # transient start of a tag filter during live typing
        if is_tag_token(token):
            tag_filters.add(canonical(token[1:]))
        else:
            token = token.strip('"')
            if token:
                words.append(normalized(token))
    return SearchQuery(tuple(words), frozenset(tag_filters), status, priority)


@dataclass(frozen=True)
class SearchHit:
    document_key: str
    node: Node
    text: str
    path: tuple[str, ...]
    tags: frozenset[str]
    folded_text: str
    status: Status
    priority: str

    @property
    def label(self) -> str:
        parent = " / ".join(self.path)
        context = f"{parent} / " if parent else ""
        return f"{Path(self.document_key).name}: {context}{self.text or '(empty)'}"


class SearchIndex:
    """Snapshot of all live note nodes; no disk writes or node copies."""

    def __init__(self, pages: Mapping[str, Tree], current: str) -> None:
        self.hits: list[SearchHit] = []
        # Put current document first, followed by pages in alphabetical order.
        ordered = sorted(pages, key=lambda p: (p != current, Path(p).name.casefold(), p))
        for key in ordered:
            inherited = {pages[key].root: frozenset()}
            paths = {pages[key].root: ()}
            for node in pages[key].walk():
                own = tags_in(node.text)
                active = inherited[node.parent] | own
                inherited[node] = active
                text = links.display_text(node.text).strip()
                path = paths[node.parent]
                paths[node] = (*path, text or "(empty)")
                if text:  # an inherited tag does not make an empty bullet searchable
                    self.hits.append(SearchHit(key, node, text, path, active, normalized(text),
                                               node.status, priority_of(node.text)))

    def find(self, query: str, *, limit: int = 1000) -> tuple[list[SearchHit], int]:
        """Find matches and total count; cap visible results for large notebooks."""
        parsed = parse_query(query)
        if not (parsed.terms or parsed.tags or parsed.status is not None or parsed.priority):
            return [], 0
        found: list[SearchHit] = []
        count = 0
        for hit in self.hits:
            if not parsed.tags.issubset(hit.tags):
                continue
            if parsed.status is not None and parsed.status != hit.status:
                continue
            if parsed.priority is not None and (hit.status is Status.NONE or
                                                hit.priority != parsed.priority):
                continue
            if not all(term in hit.folded_text for term in parsed.terms):
                continue
            count += 1
            if len(found) < limit:
                found.append(hit)
        return found, count

    def tag_counts(self) -> list[tuple[str, int]]:
        """Count tagged bullets; inherited tags count on each descendant."""
        counts = Counter(tag for hit in self.hits for tag in hit.tags)
        return sorted(counts.items())
