"""Notebook-local named search queries, independent from the notes themselves.

Stored only on an explicit Save Search action as .pines-searches.json.  The
file is JSON so it can be inspected or version-controlled.  Writes use an
atomic replacement and compare the prior file stamp to avoid overwriting
another editor's changes during a session.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import tempfile

FILE_NAME = ".pines-searches.json"
MAX_SAVED = 100


def stamp(path: Path) -> tuple | None:
    try:
        st = path.stat()
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return None


class SavedSearchError(Exception):
    """Unreadable, unsafe or concurrently changed saved-search settings."""


class SavedSearches:
    def __init__(self, folder: Path):
        self.path = folder / FILE_NAME
        self.entries: dict[str, str] = {}
        self.version = None
        self.reload()

    def reload(self) -> None:
        path = self.path
        if path.is_symlink():
            raise SavedSearchError("Saved search file is a symlink; refusing to follow it.")
        self.version = stamp(path)
        if self.version is None:
            self.entries = {}
            return
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError, OSError) as exc:
            raise SavedSearchError(f"Cannot load saved searches: {exc}") from exc
        if not isinstance(content, dict) or content.get("version") != 1:
            raise SavedSearchError("Saved search file has an unsupported format.")
        items = content.get("searches")
        if (not isinstance(items, dict) or len(items) > MAX_SAVED or
                any(not isinstance(name, str) or not isinstance(query, str)
                    or not name.strip() or len(name) > 80 or not query.strip()
                    or len(query) > 500 for name, query in items.items())):
            raise SavedSearchError("Saved search file contains invalid entries.")
        if stamp(path) != self.version:
            raise SavedSearchError("Saved searches changed while reading; reopen the list.")
        self.entries = items

    def update(self, name: str, query: str | None) -> None:
        name = name.strip()
        if not name or len(name) > 80 or "\n" in name:
            raise SavedSearchError("Search name must be 1–80 characters on one line.")
        if query is not None and (not query.strip() or len(query) > 500):
            raise SavedSearchError("Search query must be 1–500 characters.")
        if query is not None and name not in self.entries and len(self.entries) >= MAX_SAVED:
            raise SavedSearchError("Saved search limit reached (100).")
        if self.path.is_symlink() or stamp(self.path) != self.version:
            raise SavedSearchError("Saved searches changed externally; reopen before editing.")
        entries = dict(self.entries)
        if query is None:
            entries.pop(name, None)
        else:
            entries[name] = query.strip()
        temp = None
        try:
            fd, temp = tempfile.mkstemp(prefix=".pines-searches-", suffix=".tmp",
                                        dir=self.path.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"version": 1, "searches": entries}, file,
                          indent=2, ensure_ascii=False)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            if self.path.is_symlink() or stamp(self.path) != self.version:
                raise SavedSearchError("Saved searches changed externally during write.")
            os.replace(temp, self.path)
            temp = None
        except OSError as exc:
            raise SavedSearchError(f"Could not save search: {exc}") from exc
        finally:
            if temp is not None:
                with contextlib.suppress(OSError):
                    os.unlink(temp)
        self.entries, self.version = entries, stamp(self.path)
