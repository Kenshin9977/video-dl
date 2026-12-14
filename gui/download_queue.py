"""The download queue: links waiting their turn, each with where it stands.

Pure state, no Flet: the window draws it, the download loop moves items along.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from utils.parse_util import validate_url

WAITING = "waiting"
DOWNLOADING = "downloading"
DONE = "done"
ERROR = "error"

_ids = itertools.count(1)


@dataclass
class QueueItem:
    url: str
    status: str = WAITING
    progress: float = 0.0
    # The error for ERROR, the title of what was downloaded for DONE.
    message: str = ""
    id: int = field(default_factory=lambda: next(_ids))


class DownloadQueue:
    def __init__(self) -> None:
        self.items: list[QueueItem] = []

    def add_text(self, text: str) -> tuple[int, int]:
        """Queue every link in `text`, one per line. Returns (added, skipped as not a link).

        A link already waiting is not queued twice.
        """
        added = skipped = 0
        for line in (text or "").splitlines():
            url = line.strip()
            if not url:
                continue
            if not validate_url(url):
                skipped += 1
                continue
            if self.is_pending(url):
                continue
            self.add(url)
            added += 1
        return added, skipped

    def add(self, url: str, *, front: bool = False) -> QueueItem:
        item = QueueItem(url)
        if front:
            self.items.insert(0, item)
        else:
            self.items.append(item)
        return item

    def get(self, item_id: int) -> QueueItem | None:
        return next((item for item in self.items if item.id == item_id), None)

    def remove(self, item_id: int) -> bool:
        """Drop an item, unless it is downloading: Cancel is how that one stops."""
        item = self.get(item_id)
        if item is None or item.status == DOWNLOADING:
            return False
        self.items.remove(item)
        return True

    def retry(self, item_id: int) -> bool:
        item = self.get(item_id)
        if item is None or item.status != ERROR:
            return False
        item.status, item.message, item.progress = WAITING, "", 0.0
        return True

    def is_pending(self, url: str) -> bool:
        return any(item.url == url and item.status in (WAITING, DOWNLOADING) for item in self.items)

    def next_waiting(self) -> QueueItem | None:
        return next((item for item in self.items if item.status == WAITING), None)

    def waiting_urls(self) -> list[str]:
        return [item.url for item in self.items if item.status == WAITING]

    def unfinished_count(self) -> int:
        """What the badge counts: everything not done yet, failures included."""
        return sum(item.status != DONE for item in self.items)

    def has_finished(self) -> bool:
        return any(item.status == DONE for item in self.items)

    def clear_finished(self) -> None:
        self.items = [item for item in self.items if item.status != DONE]

    def clear(self) -> None:
        """Everything but the download in progress."""
        self.items = [item for item in self.items if item.status == DOWNLOADING]

    # The download loop's side.

    @staticmethod
    def start(item: QueueItem) -> None:
        item.status, item.progress, item.message = DOWNLOADING, 0.0, ""

    @staticmethod
    def finish(item: QueueItem, title: str = "") -> None:
        item.status, item.progress, item.message = DONE, 1.0, title

    @staticmethod
    def fail(item: QueueItem, message: str) -> None:
        item.status, item.message = ERROR, message

    @staticmethod
    def put_back(item: QueueItem) -> None:
        """A cancelled download waits again, for the next Download."""
        item.status, item.progress, item.message = WAITING, 0.0, ""
