from __future__ import annotations

from core.error_report import ErrorReport, build_error_report
from core.exceptions import (
    DownloadCancelled,
    DownloadTimeout,
    FFmpegNoValidEncoderFound,
    PlaylistNotFound,
)


class TestBuildErrorReport:
    def test_download_cancelled(self):
        report = build_error_report(DownloadCancelled())
        assert report.color == "yellow"
        assert report.should_break is True
        assert report.has_detail is False
        assert report.detail == ""

    def test_playlist_not_found(self):
        report = build_error_report(PlaylistNotFound())
        assert report.color == "yellow"
        assert report.should_break is False
        assert report.has_detail is False

    def test_no_valid_encoder(self):
        report = build_error_report(FFmpegNoValidEncoderFound())
        assert report.color == "red"
        assert report.should_break is False
        assert report.has_detail is False

    def test_generic_exception(self):
        try:
            raise ValueError("something went wrong")
        except ValueError as e:
            report = build_error_report(e)
        assert report.color == "red"
        assert report.should_break is False
        assert report.has_detail is True
        assert "something went wrong" in report.short_message
        assert "ValueError" in report.detail
        assert "something went wrong" in report.detail

    def test_generic_exception_strips_error_prefix(self):
        try:
            raise RuntimeError("ERROR: video unavailable")
        except RuntimeError as e:
            report = build_error_report(e)
        assert "ERROR:" not in report.short_message
        assert "video unavailable" in report.short_message

    def test_generic_exception_has_traceback(self):
        try:
            raise TypeError("bad type")
        except TypeError as e:
            report = build_error_report(e)
        assert "Traceback" in report.detail
        assert "TypeError: bad type" in report.detail

    def test_download_timeout(self):
        report = build_error_report(DownloadTimeout("https://example.com/video"))
        assert report.color == "yellow"
        assert report.should_break is False
        assert report.has_detail is False
        assert "Timeout" in report.short_message
        assert "example.com" in report.short_message

    def test_chrome_cookies_locked(self):
        try:
            raise RuntimeError(
                "Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271"
            )
        except RuntimeError as e:
            report = build_error_report(e)
        assert report.color == "red"
        assert report.should_break is True
        assert report.has_detail is True
        assert "Chrome" in report.short_message

    def test_cookie_errors_name_the_browser_in_use(self):
        """yt-dlp says "Chrome" whatever the Chromium browser."""
        for message in ("Could not copy Chrome cookie database", "Failed to decrypt with DPAPI"):
            short = build_error_report(RuntimeError(message), "Brave").short_message
            assert "Brave" in short
            assert "Chrome" not in short

    def test_unable_to_extract(self):
        try:
            raise RuntimeError("ERROR: [SomeSite] abc123: Unable to extract title")
        except RuntimeError as e:
            report = build_error_report(e)
        assert report.color == "yellow"
        assert report.should_break is False
        assert report.has_detail is True
        assert "login" in report.short_message.lower() or "cookie" in report.short_message.lower()

    def test_report_is_frozen(self):
        report = build_error_report(DownloadCancelled())
        assert isinstance(report, ErrorReport)
        try:
            report.color = "green"  # ty: ignore[invalid-assignment]
            raise AssertionError("should have raised")
        except AttributeError:
            pass


# Other test files swap modules in sys.modules; go through the objects
# core.error_report actually uses, not whatever "runtime" or "i18n" is now.
import core.error_report as er  # noqa: E402


class TestAccountAndBotErrors:
    """yt-dlp's own words end with "Use --cookies-from-browser or --cookies": flags that
    mean nothing in the app, and on Android point at an option that is not there."""

    BOT = (
        "ERROR: [youtube] ch8J7uVEddc: Sign in to confirm you’re not a bot. Use --cookies-from-browser or "
        "--cookies for the authentication. See  https://github.com/yt-dlp/yt-dlp/wiki/FAQ  for how to manually pass cookies"
    )
    AGE = (
        "ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate for some users. "
        "Use --cookies-from-browser or --cookies for the authentication."
    )
    PRIVATE = (
        "ERROR: [youtube] abc: Private video. Sign in if you've been granted access to this video. "
        "Use --cookies-from-browser or --cookies for the authentication."
    )

    def test_a_bot_check_says_what_it_is_and_what_to_try(self, monkeypatch):
        monkeypatch.setattr(er.runtime, "is_android", lambda: False)
        report = build_error_report(Exception(self.BOT))

        assert report.short_message == er.gt(er.GF.error_bot_check) + er.gt(er.GF.error_bot_check_desktop_hint)
        assert "--cookies" not in report.short_message
        assert report.color == "yellow"
        assert report.has_detail is True

    def test_on_android_it_does_not_point_at_an_option_that_is_not_there(self, monkeypatch):
        monkeypatch.setattr(er.runtime, "is_android", lambda: True)

        assert build_error_report(Exception(self.BOT)).short_message == er.gt(er.GF.error_bot_check)

    def test_videos_that_need_an_account_say_so(self, monkeypatch):
        for android, field in ((False, er.GF.error_login_required), (True, er.GF.error_login_required_android)):
            monkeypatch.setattr(er.runtime, "is_android", lambda android=android: android)
            for message in (self.AGE, self.PRIVATE):
                assert build_error_report(Exception(message)).short_message == er.gt(field)


class TestLoginHelpIsOfferedWhenItCanHelp:
    """The window shows its login help next to these errors, and only these."""

    DPAPI = "ERROR: Failed to decrypt with DPAPI. See https://github.com/yt-dlp/yt-dlp/issues/10927"
    LOCKED = "ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271"

    def test_cookie_and_account_errors_offer_it_on_desktop(self, monkeypatch):
        monkeypatch.setattr(er.runtime, "is_android", lambda: False)
        for message in (self.DPAPI, self.LOCKED, TestAccountAndBotErrors.AGE, TestAccountAndBotErrors.BOT):
            assert build_error_report(Exception(message)).needs_login, message
        assert build_error_report(PlaylistNotFound()).needs_login

    def test_android_has_no_browser_to_borrow_a_login_from(self, monkeypatch):
        monkeypatch.setattr(er.runtime, "is_android", lambda: True)
        for message in (TestAccountAndBotErrors.AGE, TestAccountAndBotErrors.BOT):
            assert not build_error_report(Exception(message)).needs_login
        assert not build_error_report(PlaylistNotFound()).needs_login

    def test_other_errors_do_not(self, monkeypatch):
        monkeypatch.setattr(er.runtime, "is_android", lambda: False)
        for exc in (Exception("HTTP Error 404: Not Found"), DownloadCancelled(), DownloadTimeout("u")):
            assert not build_error_report(exc).needs_login


class TestNoRawMessages:
    """ "'NoneType' object is not subscriptable" reached the window as is."""

    def _wrapped(self, cause):
        """The cause as yt-dlp hands it over: in an ExtractorError, in a DownloadError."""
        from yt_dlp.utils import DownloadError, ExtractorError

        inner = ExtractorError("An extractor error has occurred.", cause=cause, video_id="abc", ie="youtube")
        return DownloadError(f"ERROR: {inner}", (ExtractorError, inner, None))

    def test_a_bug_is_not_quoted_but_kept_in_the_details(self):
        for bug in (
            TypeError("'NoneType' object is not subscriptable"),
            KeyError("videoDetails"),
            AttributeError("x has no attribute y"),
            ValueError("ffprobe", b"out", b"err"),
        ):
            report = build_error_report(bug)
            assert report.short_message == er.gt(er.GF.error_unexpected), bug
            assert report.has_detail
            assert type(bug).__name__ in report.detail

    def test_a_bug_inside_yt_dlp_wrappers_is_found(self):
        report = build_error_report(self._wrapped(KeyError("videoDetails")))

        assert report.short_message == er.gt(er.GF.error_unexpected)

    def test_a_network_error_keeps_its_message_without_the_wrapping(self):
        report = build_error_report(self._wrapped(ConnectionError("reset")))

        assert "An extractor error has occurred" in report.short_message
        for noise in ("ERROR:", "caused by", "please report"):
            assert noise not in report.short_message

    def test_repeated_prefixes_and_colors_are_removed(self):
        report = build_error_report(RuntimeError("\x1b[0;31mERROR:\x1b[0m ERROR: video unavailable"))

        assert report.short_message == f"{er.gt(er.GF.dl_error)} video unavailable"

    def test_an_empty_error_still_says_something(self):
        assert build_error_report(RuntimeError()).short_message == er.gt(er.GF.error_unexpected)

    def test_unreadable_cookies_read_the_same_however_they_failed(self):
        for exc in (
            TypeError("'NoneType' object is not subscriptable"),
            FileNotFoundError("no brave cookies"),
            OSError(),
        ):
            report = er.build_cookie_error_report(exc, "Brave")
            assert report.short_message == er.gt(er.GF.error_cookies_unreadable).format(browser="Brave")
            assert report.needs_login
            assert not report.should_break

    def test_known_cookie_failures_keep_their_own_advice(self):
        for message in ("Could not copy Chrome cookie database", "Failed to decrypt with DPAPI"):
            exc = RuntimeError(message)
            report = er.build_cookie_error_report(exc, "Brave")
            assert report.short_message == build_error_report(exc, "Brave").short_message
            assert not report.should_break
