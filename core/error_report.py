from __future__ import annotations

import re
import traceback
from dataclasses import dataclass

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
    err_msg = raw.removeprefix("ERROR: ")
    first_line = err_msg.splitlines()[0] if err_msg else err_msg
    short = f"{gt(GF.dl_error)} {first_line}"
    return ErrorReport(
        short_message=short,
        detail=detail,
        color="red",
        should_break=False,
        has_detail=True,
    )
