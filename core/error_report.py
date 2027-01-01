from __future__ import annotations

import json
import re
import traceback
from dataclasses import dataclass, replace

import runtime
from core.exceptions import (
    DownloadCancelled,
    DownloadTimeout,
    FFmpegNoValidEncoderFound,
    PlaylistNotFound,
)
from i18n.lang import GuiField as GF
from i18n.lang import get_text as gt

# yt-dlp says "Chrome" here for every Chromium browser (Brave, Edge, Opera...).
_CHROME_COOKIE_LOCKED = "Could not copy Chrome cookie database"
_CHROME_DPAPI_FAILED = "Failed to decrypt with DPAPI"
_UNABLE_TO_EXTRACT = "Unable to extract"
# YouTube's own wording, often with a typographic apostrophe: "confirm you’re not a
# bot". It is a verdict on the connection (too many requests, a flagged IP or IPv6
# block), not a need for an account, and it usually lifts by itself.
BOT_CHECK = re.compile(r"confirm you.{0,3}re not a bot", re.IGNORECASE)
# yt-dlp ends every "this needs an account" error (age check, private or members-only
# video) with how to pass cookies on its command line: "Use --cookies-from-browser
# or --cookies ...". Those flags mean nothing to someone using the app.
_NEEDS_COOKIES = "--cookies"

# A bug, in the app or in yt-dlp: their text ("'NoneType' object is not
# subscriptable") is for a developer. It stays in the details.
_BUGS = (
    TypeError,
    AttributeError,
    LookupError,
    NameError,
    AssertionError,
    ArithmeticError,
    NotImplementedError,
    RecursionError,
    UnicodeError,
    json.JSONDecodeError,
)
# What yt-dlp wraps around the part worth reading.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ERROR_PREFIX = re.compile(r"^(?:\s*ERROR:\s*)+")
_REPORT_REQUEST = re.compile(r"[;,.]?\s*please report this issue on\s.*", re.IGNORECASE | re.DOTALL)
_CAUSED_BY = re.compile(r"\s*\(caused by .*\)\s*$", re.DOTALL)


def _root_cause(exc: BaseException) -> BaseException:
    """The error inside yt-dlp's wrappers: DownloadError.exc_info, then ExtractorError.cause."""
    seen = {id(exc)}
    while True:
        # An ExtractorError has both, and its exc_info is often (None, None, None).
        exc_info = getattr(exc, "exc_info", None)
        wrapped = (getattr(exc, "cause", None), *(exc_info if isinstance(exc_info, tuple) else ()))
        inner = next((e for e in wrapped if isinstance(e, BaseException) and id(e) not in seen), None)
        if inner is None:
            return exc
        seen.add(id(inner))
        exc = inner


def _is_bug(exc: BaseException) -> bool:
    root = _root_cause(exc)
    # Several arguments to a ValueError print as a tuple, command output included.
    return isinstance(root, _BUGS) or (isinstance(root, ValueError) and len(root.args) > 1)


def _readable(raw: str) -> str:
    """The first line of an error, without what yt-dlp adds around it."""
    text = _ERROR_PREFIX.sub("", _ANSI.sub("", raw))
    text = _CAUSED_BY.sub("", _REPORT_REQUEST.sub("", text)).strip()
    return text.splitlines()[0].strip() if text else ""


def is_bot_check(exc: BaseException) -> bool:
    return bool(BOT_CHECK.search(str(exc)))


@dataclass(frozen=True, slots=True)
class ErrorReport:
    short_message: str
    detail: str
    color: str
    should_break: bool
    has_detail: bool
    # The fix is on the user's side: sign in through a browser, or hand over a
    # cookies.txt. The window then offers its login help next to the message.
    # Never on Android, which has no browser to borrow a login from.
    needs_login: bool = False


def build_error_report(exc: BaseException, browser: str = "Chrome") -> ErrorReport:
    """Classify an exception into a structured report for the UI.

    `browser` is the one the cookies were read from: yt-dlp's errors do not name it.
    """
    if isinstance(exc, DownloadCancelled):
        return ErrorReport(
            short_message=gt(GF.dl_cancel),
            detail="",
            color="yellow",
            should_break=True,
            has_detail=False,
        )
    if isinstance(exc, PlaylistNotFound):
        return ErrorReport(
            short_message=gt(GF.playlist_not_found),
            detail="",
            color="yellow",
            should_break=False,
            has_detail=False,
            needs_login=not runtime.is_android(),
        )
    if isinstance(exc, DownloadTimeout):
        return ErrorReport(
            short_message=f"{gt(GF.dl_error)} Timeout: {exc.url}",
            detail="",
            color="yellow",
            should_break=False,
            has_detail=False,
        )
    if isinstance(exc, FFmpegNoValidEncoderFound):
        return ErrorReport(
            short_message=gt(GF.no_encoder),
            detail="",
            color="red",
            should_break=False,
            has_detail=False,
        )
    tb = traceback.format_exception(type(exc), exc, exc.__traceback__)
    detail = "".join(tb)
    raw = str(exc)
    if _CHROME_DPAPI_FAILED in raw:
        return ErrorReport(
            short_message=gt(GF.error_chrome_dpapi).format(browser=browser),
            detail=detail,
            color="red",
            should_break=True,
            has_detail=True,
            needs_login=True,
        )
    if _CHROME_COOKIE_LOCKED in raw:
        return ErrorReport(
            short_message=gt(GF.error_chrome_cookies_locked).format(browser=browser),
            detail=detail,
            color="red",
            should_break=True,
            has_detail=True,
            needs_login=True,
        )
    if BOT_CHECK.search(raw):
        # The desktop app can answer it with browser cookies; the Android app has none.
        android = runtime.is_android()
        hint = "" if android else gt(GF.error_bot_check_desktop_hint)
        return ErrorReport(
            short_message=gt(GF.error_bot_check) + hint,
            detail=detail,
            color="yellow",
            should_break=False,
            has_detail=True,
            needs_login=not android,
        )
    if _UNABLE_TO_EXTRACT in raw or _NEEDS_COOKIES in raw:
        android = runtime.is_android()
        return ErrorReport(
            short_message=gt(GF.error_login_required_android if android else GF.error_login_required),
            detail=detail,
            color="yellow",
            should_break=False,
            has_detail=True,
            needs_login=not android,
        )
    message = "" if _is_bug(exc) else _readable(raw)
    short = f"{gt(GF.dl_error)} {message}" if message else gt(GF.error_unexpected)
    return ErrorReport(
        short_message=short,
        detail=detail,
        color="red",
        should_break=False,
        has_detail=True,
    )


def build_cookie_error_report(exc: BaseException, browser: str) -> ErrorReport:
    """Report on a video that needs a login when the browser's cookies could not be read.

    However the reading failed: a missing profile, a damaged database or a bad
    cookies.txt fails in ways nobody listed, and the user's way out is the same.
    """
    report = build_error_report(exc, browser)
    raw = str(exc)
    if _CHROME_DPAPI_FAILED not in raw and _CHROME_COOKIE_LOCKED not in raw:
        report = replace(report, short_message=gt(GF.error_cookies_unreadable).format(browser=browser))
    return replace(report, should_break=False, has_detail=True, needs_login=True)
