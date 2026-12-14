from __future__ import annotations

import contextvars
import threading
from typing import Protocol

# The stop signal of the download attempt running in this thread. core/download.py
# runs each attempt in a worker thread with its own copy of the context and sets
# this there, so code deep inside yt-dlp's call stack can tell whether *its* attempt
# was told to stop, on every OS, without knowing which attempt it belongs to. An
# attempt abandoned by a cancel keeps its own signal, even after the next one starts.
attempt_abort: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("attempt_abort", default=None)


def attempt_aborted() -> bool:
    """Whether the download attempt running in this thread has been told to stop."""
    event = attempt_abort.get()
    return event is not None and event.is_set()


class ProgressCallback(Protocol):
    """Called by download/encode to report progress updates."""

    def on_download_progress(self, status: dict) -> None: ...
    def on_process_progress(self, status: dict) -> None: ...


class CancelToken(Protocol):
    """Checked by download/encode to see if cancellation was requested."""

    def is_cancelled(self) -> bool: ...


class StatusCallback(Protocol):
    """Called to update status text (e.g. 'Extracting cookies...')."""

    def on_status(self, message: str) -> None: ...
