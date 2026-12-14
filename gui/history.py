"""The last downloads: what, when, where it landed, from where, with which options.

A JSON file next to the config, newest first, bounded. Never cookies, a cookies
file, a proxy (it can carry a password) or credentials in a link: only what it
takes to find the file again or download it once more.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from core.config_types import DownloadedFile

logger = logging.getLogger("videodl")

MAX_ENTRIES = 100
HISTORY_FILENAME = "history.json"


@dataclass(frozen=True)
class HistoryEntry:
    title: str
    # Local time, ISO 8601 to the second.
    date: str
    path: str
    url: str
    options: dict[str, Any] = field(default_factory=dict)


def without_credentials(url: str) -> str:
    """The link minus any user:password@ part."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if "@" not in parts.netloc:
        return url
    host = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))


def history_file() -> str:
    """Next to the config file, wherever that is (the UI tests move it)."""
    from gui.config import _get_config_filename

    return os.path.join(os.path.dirname(_get_config_filename()), HISTORY_FILENAME)


class DownloadHistory:
    def __init__(self, path: str, limit: int = MAX_ENTRIES):
        self.path = path
        self.limit = limit
        self.entries: list[HistoryEntry] = self._load()

    def _load(self) -> list[HistoryEntry]:
        try:
            with open(self.path, encoding="utf-8") as fp:
                raw = json.load(fp)
            entries = [
                HistoryEntry(
                    title=str(item.get("title", "")),
                    date=str(item.get("date", "")),
                    path=str(item.get("path", "")),
                    url=str(item.get("url", "")),
                    options=dict(item.get("options") or {}),
                )
                for item in raw
                if isinstance(item, dict)
            ]
            return entries[: self.limit]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError, AttributeError) as e:
            # A damaged history is not worth an error: start a new one.
            logger.info("History unreadable, starting over: %s", e)
            return []

    def _save(self) -> None:
        # Write aside, then swap in, like the config: a failed write never empties it.
        tmp = f"{self.path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump([asdict(entry) for entry in self.entries], fp, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError as e:
            logger.warning("Could not save the history: %s", e)

    def add(self, files: list[DownloadedFile], options: dict[str, Any], when: datetime | None = None) -> None:
        """Record the files of one download, newest first, and forget the oldest past the limit."""
        if not files:
            return
        date = (when or datetime.now()).isoformat(timespec="seconds")
        new = [
            HistoryEntry(
                title=f.title or os.path.basename(f.path),
                date=date,
                path=f.path,
                url=without_credentials(f.url),
                options=dict(options),
            )
            for f in files
        ]
        # The same file downloaded again moves to the top instead of showing twice.
        paths = {entry.path for entry in new}
        kept = [entry for entry in self.entries if entry.path not in paths]
        self.entries = (list(reversed(new)) + kept)[: self.limit]
        self._save()

    def clear(self) -> None:
        self.entries = []
        self._save()
