"""How big the download will be, from the formats the preview already fetched.

yt-dlp picks the formats, not us: the same `format` and `format_sort` the download
will use go through yt-dlp's own sorter and selector, offline, on the formats list
of the preview. Changing the quality, the frame rate or audio only re-runs this in
milliseconds, with no new request to the site.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("videodl")

# Building a YoutubeDL costs ~50 ms, most of it in __init__. One is kept and its
# params swapped per estimate: sorting and selecting read nothing else from it.
_ydl: Any = None
# The preview thread and the UI thread both estimate; the shared params must not mix.
_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class SizeEstimate:
    size: int
    # The site gave no exact size for some part (yt-dlp's filesize_approx), or the
    # file is converted after the download: show it with "~".
    approximate: bool


def _selector_ydl():
    global _ydl
    if _ydl is None:
        from yt_dlp import YoutubeDL

        _ydl = YoutubeDL({"quiet": True, "no_warnings": True})
    return _ydl


def _part_size(fmt: dict) -> tuple[int | None, bool]:
    if fmt.get("filesize"):
        return int(fmt["filesize"]), False
    if fmt.get("filesize_approx"):
        return int(fmt["filesize_approx"]), True
    return None, False


def select_format(
    formats: list[dict], format_spec: str, format_sort: list[str] | None, sort_fields=None
) -> dict | None:
    """The format yt-dlp would download for `format_spec`, or None if nothing matches."""
    if not formats or not format_spec:
        return None
    # Copies: sorting annotates the dicts, and the preview keeps the originals.
    candidates = [dict(f) for f in formats]
    with _lock:
        ydl = _selector_ydl()
        ydl.params["format_sort"] = format_sort or []
        ydl.sort_formats({"formats": candidates, "_format_sort_fields": sort_fields})
        selector = ydl.build_format_selector(format_spec)
        chosen = list(
            selector(
                {
                    "formats": candidates,
                    "has_merged_format": any("none" not in (f.get("acodec"), f.get("vcodec")) for f in candidates),
                    "incomplete_formats": all(f.get("vcodec") == "none" for f in candidates)
                    or all(f.get("acodec") == "none" for f in candidates),
                }
            )
        )
    return chosen[0] if chosen else None


def estimate_size(
    info: dict,
    ydl_opts: dict,
    *,
    fraction: float = 1.0,
    converted: bool = False,
) -> SizeEstimate | None:
    """Estimated size of what `ydl_opts` would download from `info`, or None when unknown.

    `fraction` scales it for a cut range; `converted` marks a file the app will
    re-encode afterwards, whose final size can only be guessed.
    """
    try:
        chosen = select_format(
            info.get("formats") or [],
            ydl_opts.get("format") or "",
            ydl_opts.get("format_sort"),
            info.get("_format_sort_fields"),
        )
    except Exception as e:
        # A format spec yt-dlp refuses, or a formats list it cannot sort: no size,
        # not a broken preview.
        logger.debug("Size estimate failed: %s", e)
        return None
    if chosen is None:
        return None
    parts = chosen.get("requested_formats") or [chosen]
    total = 0
    approximate = converted or fraction < 1
    for part in parts:
        size, approx = _part_size(part)
        if size is None:
            return None
        total += size
        approximate = approximate or approx
    if total <= 0:
        return None
    return SizeEstimate(size=int(total * max(0.0, min(fraction, 1.0))), approximate=approximate)


def format_size(estimate: SizeEstimate) -> str:
    """'~120 MB', '1.4 GB', '850 KB': decimal units, like file managers show."""
    size = float(estimate.size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            break
        size /= 1000
    number = f"{size:.0f}" if size >= 10 or unit in ("B", "KB") else f"{size:.1f}".removesuffix(".0")
    text = f"{number} {unit}"
    return f"~{text}" if estimate.approximate else text
