"""Inline @tags for Pines: annotations, not a second store.

Tag names start with a Unicode letter and continue with letters, digits,
underscores or hyphens. Comparison is case-insensitive. An @tag on a parent
also applies to its descendants in search (the plain-text nodes are never
rewritten to propagate tags).

Occurrences in wiki links, LaTeX spans, escaped text, and email addresses
are not tags. A node may contain several tags.
"""

from __future__ import annotations

import re
import unicodedata

from . import links, mathrender

# Negative lookbehind prevents interpreting user@example.com as a tag.
_TAG = re.compile(r"(?<![\w@])@([^\W\d_][\w-]*)", re.UNICODE)
_TAG_TOKEN = re.compile(r"@([^\W\d_][\w-]*)\Z", re.UNICODE)


def canonical(name: str) -> str:
    """Normalize a tag for matching without altering stored spelling."""
    return unicodedata.normalize("NFC", name).casefold()


def is_tag_token(value: str) -> bool:
    return _TAG_TOKEN.fullmatch(value) is not None


def find_tag_mentions(text: str) -> list[tuple[int, int, str]]:
    """Return valid explicit @tags with original spelling and source spans."""
    if "@" not in text:
        return []
    blocked = [(link.start, link.end) for link in links.find_links(text)]
    blocked.extend((span.start, span.end) for span in mathrender.find_math(text))
    mentions = []
    for match in _TAG.finditer(text):
        start = match.start()
        if any(begin <= start < end for begin, end in blocked):
            continue
        slashes = 0
        while start > slashes and text[start - slashes - 1] == "\\":
            slashes += 1
        if slashes % 2:
            continue
        mentions.append((match.start(), match.end(), match.group(1)))
    return mentions


def tags_in(text: str) -> frozenset[str]:
    """Read explicit @tags from free text; ignore links, math and escapes."""
    return frozenset(canonical(name) for _, _, name in find_tag_mentions(text))
