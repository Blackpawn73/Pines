"""Read-only autocomplete for existing notebook @tags and [[wiki links]].

Candidates are built from the same trees as notebook search.  They never
create targets, change anchors, or write files.  Link completions prefer
permanent anchors; unanchored cross-file bullets are suggested only if a
name/path is currently unambiguous in the notebook.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Mapping

from . import links, mathrender
from .model import Tree
from .tags import canonical, find_tag_mentions

_TAG_CARET = re.compile(r"(?<![\w@])@([^\W\d_][\w-]*|)$", re.UNICODE)
_LINK_CARET = re.compile(r"\[\[([^\[\]\n\r|]*)$")


def _escaped(text: str, position: int) -> bool:
    slashes = 0
    while position > slashes and text[position - slashes - 1] == "\\":
        slashes += 1
    return bool(slashes % 2)


@dataclass(frozen=True)
class CompletionContext:
    kind: str  # "tag" | "link"
    start: int  # source text start, including @ or [[
    end: int    # exclusive; may include a suffix to replace
    prefix: str


@dataclass(frozen=True)
class Suggestion:
    label: str
    replacement: str
    search_terms: tuple[str, ...] = ()


def context_at(text: str, pos: int) -> CompletionContext | None:
    """Find the incomplete token ending at the caret, ignoring math/escapes."""
    if not 0 <= pos <= len(text):
        return None
    before = text[:pos]
    opening = _LINK_CARET.search(before)
    if opening and not _escaped(before, opening.start()):
        if not any(span.start <= opening.start() < span.end for span in mathrender.find_math(text)):
            end = pos + 2 if text[pos:pos + 2] == "]]" else pos
            return CompletionContext("link", opening.start(), end, opening.group(1))
    match = _TAG_CARET.search(before)
    if match is None or _escaped(before, match.start()):
        return None
    if any(link.start <= match.start() < link.end for link in links.find_links(text)):
        return None
    if any(span.start <= match.start() < span.end for span in mathrender.find_math(text)):
        return None
    end = pos
    # A completion in the middle of a tag must replace its suffix as well.
    while end < len(text) and (text[end].isalnum() or text[end] in "_-"):
        end += 1
    return CompletionContext("tag", match.start(), end, match.group(1))


class CompletionIndex:
    """Autocomplete derived from loaded notebook pages, without file writes."""

    def __init__(self, pages: Mapping[str, Tree], current: str):
        self.tags: dict[str, str] = {}
        self.links: list[Suggestion] = []
        ordered = sorted(pages, key=lambda p: (p != current, Path(p).name.casefold(), p))
        # Preserve a user's spelling of @ASTR rather than always lowercasing.
        for page in ordered:
            for node in pages[page].walk():
                for _, _, name in find_tag_mentions(node.text):
                    self.tags.setdefault(canonical(name), name)
        indexes = {key: links.LinkIndex(tree) for key, tree in pages.items()}
        global_titles = Counter()
        global_paths = Counter()
        for index in indexes.values():
            global_titles.update({k: len(v) for k, v in index.titles.items()})
            global_paths.update({k: len(v) for k, v in index.paths.items()})

        seen: set[str] = set()
        for page in ordered:
            index = indexes[page]
            relative = os.path.relpath(page, Path(current).parent).replace(os.sep, "/")
            for node in pages[page].walk():
                raw_title, anchor = links.split_anchor(node.text)
                title = links.display_text(raw_title).strip()
                if not title:
                    continue
                path = links.node_path(node)
                title_key = links.normalized(raw_title)
                path_key = tuple(links.normalized(part) for part in path)
                full_path = ":".join(path)
                clean_label = "[[" not in title and "]]" not in title
                file_target = links.parse_target(relative).kind == "file"

                # The completion must mean what the existing resolver says it
                # means, including titles containing colons or `.txt`.
                local_title = (links.parse_target(title).kind == "title" and
                               index.resolve(title) == [node])
                local_path = (links.parse_target(full_path).kind == "path" and
                              index.resolve(full_path) == [node])
                if anchor and len(index.anchors[anchor.casefold()]) == 1 and (page == current or file_target):
                    target = f"#{anchor}" if page == current else f"{relative}#{anchor}"
                    markup = f"[[{target}|{title}]]" if clean_label else f"[[{target}]]"
                elif page != current and node is pages[page].root.children[0] and file_target:
                    # A file-only link always selects the first bullet.
                    markup = f"[[{relative}]]"
                elif page == current:
                    if local_title:
                        markup = f"[[{title}]]"
                    elif local_path:
                        markup = f"[[{full_path}]]"
                    else:
                        continue  # explicit anchor needed
                elif (local_title and global_titles[title_key] == 1 and
                      title_key not in indexes[current].titles):
                    markup = f"[[{title}]]"
                elif (local_path and global_paths[path_key] == 1 and
                      path_key not in indexes[current].paths):
                    markup = f"[[{full_path}]]"
                else:
                    continue  # no safe unambiguous name-based link
                if markup in seen:
                    continue
                seen.add(markup)
                label = f"{title}   ({Path(page).name}: {' / '.join(path[:-1]) or 'root'})"
                self.links.append(Suggestion(label, markup, (title, ":".join(path),
                                                            anchor or "", relative)))
            if (page != current and pages[page].root.children and
                    links.parse_target(relative).kind == "file"):
                markup = f"[[{relative}]]"
                if markup not in seen:
                    seen.add(markup)
                    self.links.append(Suggestion(f"Page: {relative}", markup, (relative,)))

    def suggest(self, context: CompletionContext, limit: int = 8) -> list[Suggestion]:
        prefix = context.prefix.casefold()
        if context.kind == "tag":
            found = [Suggestion("@" + name, "@" + name)
                     for name in self.tags.values()
                     if name.casefold().startswith(prefix)]
            return sorted(found, key=lambda s: s.label.casefold())[:limit]
        if context.kind == "link":
            if not prefix:
                return self.links[:limit]
            first = []
            secondary = []
            for suggestion in self.links:
                # Match title, path, filename and anchor via display/markup.
                terms = [term.casefold() for term in suggestion.search_terms if term]
                if any(term.startswith(prefix) for term in terms):
                    first.append(suggestion)
                elif len(prefix) > 1 and any(prefix in term for term in terms):
                    secondary.append(suggestion)
            return (first + secondary)[:limit]
        return []
