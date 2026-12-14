"""Links shared to video-dl from Android's share sheet.

The Android side is a Flet user extension, extensions/videodl-share-target: it puts
video-dl in the share sheet for text, and hands what is shared to the ShareTarget
service below, both the text that launched the app and the text shared while it is
open. This module turns that text into a link in the link field.

Shared text is often more than a link ("Check this out https://youtu.be/..."), so the
first URL in it is taken. On the desktop nothing here runs.
"""

import logging
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import flet as ft

import runtime
from utils.parse_util import validate_url

if TYPE_CHECKING:
    from gui.app import VideodlApp

logger = logging.getLogger("videodl")

# Up to the first whitespace or character that cannot be part of a link in running
# text. The punctuation that ends a sentence is stripped afterwards.
_URL_CANDIDATE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_TRAILING = ".,;:!?…»”’"
_CLOSERS = {")": "(", "]": "[", "}": "{"}


def first_url(text: str | None) -> str | None:
    """Return the first link in shared text, or None if it holds none."""
    for match in _URL_CANDIDATE.finditer(text or ""):
        url = _strip_trailing(match.group(0))
        if validate_url(url):
            return url
    return None


def _strip_trailing(url: str) -> str:
    """Drop what ends the sentence around a link, and keep what belongs to it.

    A closing bracket stays when the link opened it, as in a Wikipedia title.
    """
    while url:
        last = url[-1]
        unbalanced = last in _CLOSERS and url.count(_CLOSERS[last]) < url.count(last)
        if last not in _TRAILING and not unbalanced:
            break
        url = url[:-1]
    return url


@ft.control("ShareTarget")
class ShareTarget(ft.Service):
    """The text shared to the app, from the videodl_share_target Flutter extension."""

    on_text: ft.ControlEventHandler["ShareTarget"] | None = None
    """Called with the shared text in `data`."""


def handle_shared_text(text: Any, on_link: Callable[[str], None]) -> None:
    """Pass the first link in `text` to `on_link`. Text without one is ignored."""
    url = first_url(text if isinstance(text, str) else None)
    if url is None:
        logger.info("Shared text holds no link, ignored")
        return
    on_link(url)


def fill_link_field(app: "VideodlApp", url: str) -> None:
    """Put the link in the link field, as pasting it would."""
    app.media_link.value = url
    app._url_validate(url)


def attach(page: ft.Page, app: "VideodlApp") -> ShareTarget | None:
    """Fill the link field with every link shared to the app. Android only."""
    if not runtime.is_android():
        return None
    target = ShareTarget(on_text=lambda e: handle_shared_text(e.data, lambda url: fill_link_field(app, url)))
    page.services.append(target)
    page.update()
    return target
