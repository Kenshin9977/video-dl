"""Build the real window, with the real Flet, and no display.

Every other test in this suite replaces flet with a MagicMock, which means a Flet
release can rename half its API and the suite stays green. That is not theoretical:
flet 0.85 removed `ft.padding.only`, the app died at startup on a red error screen,
and 463 tests passed anyway. So did `--selftest`, because importing flet still works.
Only opening the window showed it.

This constructs the whole control tree against the installed Flet, with a stand-in
for Page. It needs no display and takes milliseconds, and it fails on exactly that
kind of break.
"""

import sys
from unittest.mock import MagicMock

import pytest

# Other test modules put MagicMocks in sys.modules in place of flet. Dropping those is
# not enough: gui.app may already have been imported while flet was a mock, and its
# module level `import flet as ft` stays bound to it. Drop gui.* too, so it is imported
# again, against the real Flet.
for _name in [
    name
    for name in list(sys.modules)
    if name.startswith(("flet", "gui")) or name in {"darkdetect", "sys_vars", "i18n", "i18n.lang"}
]:
    del sys.modules[_name]

import flet as ft  # noqa: E402

from gui.app import VideodlApp  # noqa: E402


@pytest.fixture
def page():
    """A stand-in for Page: the app talks to it, nothing is drawn.

    Not `spec=ft.Page`. The app reaches for things a Page only grows once a window
    exists behind it. What keeps this test honest is not the fake page, it is that
    every control the app builds is a real Flet control, asserted below.
    """
    page = MagicMock()
    page.services = []
    page.overlay = []
    page.controls = []
    return page


class TestTheWindowStillBuilds:
    def test_the_control_tree_builds_against_the_installed_flet(self, page):
        app = VideodlApp(page)

        assert app.media_link is not None
        assert app.download_button is not None
        assert app.quality is not None

    def test_the_widgets_are_real_flet_controls(self, page):
        """Guard the guard: if flet were mocked here, everything below would pass hollow."""
        app = VideodlApp(page)

        assert isinstance(app.media_link, ft.Control)
        assert isinstance(app.download_progress_bar, ft.Control)
        assert not isinstance(ft.Text, MagicMock)

    def test_switching_language_touches_every_translated_label(self, page):
        """The refresh path runs against real controls, so a renamed property raises here."""
        app = VideodlApp(page)

        app._current_language_name = "🇬🇧"
        app._refresh_labels()
        english = app.download_button.content

        app._current_language_name = "🇫🇷"
        app._refresh_labels()

        assert app.download_button.content != english


class TestPreviewDebounce:
    def test_a_burst_of_changes_fetches_one_preview_for_the_last_link(self, monkeypatch):
        import threading
        import time
        from types import SimpleNamespace

        import gui.app

        monkeypatch.setattr(gui.app, "PREVIEW_DELAY", 0.05)
        fetched = []
        done = threading.Event()
        fake = SimpleNamespace(_preview_timer=None, _fetch_video_preview=lambda url: (fetched.append(url), done.set()))

        for url in ("https://a", "https://ab", "https://abc"):
            VideodlApp._schedule_preview(fake, url)  # ty: ignore[invalid-argument-type]
        assert done.wait(2)
        time.sleep(0.1)  # room for a stray second fetch to show up

        assert fetched == ["https://abc"]


def _all_controls(control):
    """Every control reachable from `control`, itself included."""
    yield control
    for name in ("content", "controls", "actions"):
        child = getattr(control, name, None)
        if isinstance(child, ft.Control):
            yield from _all_controls(child)
        elif isinstance(child, list):
            for item in child:
                if isinstance(item, ft.Control):
                    yield from _all_controls(item)


class TestLoginHelpOnlyInContext:
    """The Chrome cookies instructions used to fill the main screen whenever Chrome was picked."""

    def _built(self, page):
        app = VideodlApp(page)
        app.build_gui()
        added = [c for call in page.add.call_args_list for c in call.args]
        return app, {id(c) for top in added for c in _all_controls(top)}

    def test_the_main_screen_does_not_carry_the_instructions(self, page):
        app, on_screen = self._built(page)

        assert id(app._chrome_cookies_info) not in on_screen
        assert id(app._chrome_cookies_pick_btn) not in on_screen
        assert id(app._login_help_icon) in on_screen

    def test_an_error_a_login_would_fix_offers_the_help(self, page):
        from core.error_report import ErrorReport

        app, _ = self._built(page)
        report = ErrorReport("needs an account", "trace", "yellow", False, True, needs_login=True)

        app._show_error(report)
        assert app.login_help_button.visible
        app._open_login_help(None)
        page.show_dialog.assert_called_with(app._login_help_dialog)

        app._show_status("Preparing download...", None)
        assert not app.login_help_button.visible

    def test_the_error_has_its_own_line_and_the_window_makes_room(self, page):
        from core.error_report import ErrorReport

        app, _ = self._built(page)
        before = app._compute_window_height()
        top_level = [c for call in page.add.call_args_list for c in call.args]
        assert any(c is app.download_status_banner for c in top_level)

        app._show_error(ErrorReport("locked", "trace", "red", True, True))
        assert page.window.height == before + app._height_error

        app._show_status("Preparing download...", None)
        assert page.window.height == before

    def test_a_warning_stays_readable_when_the_theme_changes(self, page):
        from core.error_report import ErrorReport

        app, _ = self._built(page)
        app._change_attribute_based_on_theme(True)
        app._show_error(ErrorReport("needs an account", "trace", "yellow", False, True))
        dark = app._download_error_text.color

        app._change_attribute_based_on_theme(False)

        assert app._download_error_text.color not in (dark, "yellow")

    def test_the_error_dialog_scrolls_and_holds_message_and_trace(self, page):
        from core.error_report import ErrorReport

        app, _ = self._built(page)
        app._show_error(ErrorReport("short message", "the trace", "red", False, True))
        app._show_error_dialog(None)

        dialog = page.show_dialog.call_args.args[0]
        column = dialog.content.content
        texts = [c.value for c in _all_controls(column) if isinstance(c, ft.Text)]
        assert column.scroll == ft.ScrollMode.AUTO
        assert texts == ["short message", "the trace"]

    def test_other_errors_do_not(self, page):
        from core.error_report import ErrorReport

        app, _ = self._built(page)
        app._show_error(ErrorReport("HTTP Error 404", "trace", "red", False, True))

        assert not app.login_help_button.visible

    def test_changing_login_from_refreshes_the_hint(self, page, monkeypatch):
        from types import SimpleNamespace

        app, _ = self._built(page)
        refreshed = []
        monkeypatch.setattr(app, "_update_login_help_hint", lambda: refreshed.append(True))
        app.cookies.value = "Chrome"

        app._option_change(SimpleNamespace(control=app.cookies))

        assert refreshed == [True]

    def test_picking_a_cookies_file_selects_chrome_which_is_what_reads_it(self, page, tmp_path):
        from gui.config import CK_COOKIES, CK_COOKIES_FILE, USER_OPTIONS

        app, _ = self._built(page)
        app.cookies.value = "Firefox"
        cookies = tmp_path / "cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n")

        app._store_cookies_file(str(cookies))

        assert app.cookies.value == "Chrome"
        options = app.tomlconfig.config[USER_OPTIONS]
        assert options[CK_COOKIES] == "Chrome"
        assert options[CK_COOKIES_FILE] == str(cookies)


class TestTheEndOfADownload:
    def _app(self, page, monkeypatch):
        import gui.app

        sent = []
        monkeypatch.setattr(gui.app, "notify", lambda platform, title, body: sent.append((title, body)))
        app = VideodlApp(page)
        app.build_gui()
        return app, sent

    def test_no_notification_while_the_user_is_looking(self, page, monkeypatch):
        from core.config_types import DownloadedFile

        app, sent = self._app(page, monkeypatch)

        app._notify_end([DownloadedFile("/dl/clip.mp4", "A clip")], None)

        assert sent == []

    def test_a_notification_once_the_window_has_lost_focus(self, page, monkeypatch):
        from types import SimpleNamespace

        from core.config_types import DownloadedFile
        from core.error_report import ErrorReport

        app, sent = self._app(page, monkeypatch)
        page.window.on_event(SimpleNamespace(type=ft.WindowEventType.BLUR))

        app._notify_end([DownloadedFile("/dl/clip.mp4", "A clip")], None)
        app._notify_end([DownloadedFile("/dl/1.mp4"), DownloadedFile("/dl/2.mp4")], None)
        app._notify_end([], ErrorReport("HTTP Error 404", "trace", "red", False, True))

        from gui.app import GF, gt

        assert sent == [
            (gt(GF.notify_done), "A clip"),
            (gt(GF.notify_done), gt(GF.notify_done_many).format(count=2)),
            (gt(GF.notify_failed), "HTTP Error 404"),
        ]

        page.window.on_event(SimpleNamespace(type=ft.WindowEventType.FOCUS))
        app._notify_end([DownloadedFile("/dl/clip.mp4", "A clip")], None)
        assert len(sent) == 3

    def test_a_cancel_is_not_announced(self, page, monkeypatch):
        app, sent = self._app(page, monkeypatch)
        app._window_focused = False
        app._cancel_requested.set()

        app._notify_end([], None)

        assert sent == []

    def test_android_has_none(self, page, monkeypatch):
        import gui.app

        sent = []
        monkeypatch.setattr(gui.app, "notify", lambda platform, title, body: sent.append((title, body)))
        app = VideodlApp(page, mobile=True)
        app._window_focused = False

        app._notify_end([], None)

        assert sent == []

    def test_one_file_can_be_opened_several_are_shown_in_their_folder(self, page, monkeypatch):
        from core.config_types import DownloadedFile

        app, _ = self._app(page, monkeypatch)

        app._show_file_actions([DownloadedFile("/dl/clip.mp4")])
        assert app.open_file_button.visible and app.open_folder_button.visible

        app._show_file_actions([DownloadedFile("/dl/1.mp4"), DownloadedFile("/dl/2.mp4")])
        assert not app.open_file_button.visible and app.open_folder_button.visible

    def test_show_in_folder_selects_the_file_that_was_made(self, page, monkeypatch, tmp_path):
        import gui.app
        from core.config_types import DownloadedFile

        app, _ = self._app(page, monkeypatch)
        paths = MagicMock()
        monkeypatch.setattr(gui.app.runtime, "get_paths", lambda: paths)
        made = tmp_path / "clip.mp4"
        made.write_bytes(b"")

        app._show_file_actions([DownloadedFile(str(made))])
        app._open_folder_clicked(None)
        app._open_file_clicked(None)

        paths.reveal_file.assert_called_once_with(str(made))
        paths.open_file.assert_called_once_with(str(made))


class TestPreviewCard:
    """The size follows the options without asking the site again."""

    def _app(self, page):
        from tests.test_size_estimate import INFO

        app = VideodlApp(page)
        app.build_gui()
        app.load_config()
        app._preview_info = INFO
        app._populate_original_dropdowns(INFO["formats"])
        app.nle_ready.value = True
        app.quality.value = "1080p"
        app.audio_only.value = False
        app._refresh_preview_meta()
        return app

    def test_duration_and_size_for_the_options_picked(self, page):
        app = self._app(page)

        assert app._preview_meta.visible
        assert app._preview_meta.value == "1:40  ·  52 MB"

    def test_changing_the_quality_updates_the_size_without_a_fetch(self, page, monkeypatch):
        from types import SimpleNamespace

        app = self._app(page)
        monkeypatch.setattr(app, "_fetch_video_preview", lambda url: pytest.fail("fetched again"))

        app.quality.value = "720p"
        app._option_change(SimpleNamespace(control=app.quality))
        assert app._preview_meta.value == "1:40  ·  22 MB"

        app.audio_only.value = True
        app._audio_only_checkbox_change(SimpleNamespace(control=app.audio_only))
        assert app._preview_meta.value == "1:40  ·  ~3 MB"

    def test_a_lossless_conversion_hides_the_size_rather_than_guess(self, page):
        app = self._app(page)
        app.audio_only.value = True
        app.audio_codec.value = "WAV"

        app._refresh_preview_meta()

        assert app._preview_meta.value == "1:40"

    def test_a_new_link_forgets_the_old_formats(self, page, monkeypatch):
        app = self._app(page)
        monkeypatch.setattr(app, "_schedule_preview", lambda url: None)

        app._url_validate("https://example.com/other")

        assert app._preview_info is None


class TestPresets:
    def _app(self, page):
        app = VideodlApp(page)
        app.build_gui()
        app.load_config()
        return app

    def test_defaults_read_as_for_editing(self, page):
        assert self._app(page).preset.value == "editing"

    def test_music_sets_audio_only_and_is_saved(self, page):
        from types import SimpleNamespace

        from gui.config import CK_AUDIO_ONLY, CK_PRESET, USER_OPTIONS

        app = self._app(page)
        app.preset.value = "music"
        app._preset_change(SimpleNamespace(control=app.preset))

        assert app.audio_only.value is True
        assert app.quality.disabled  # audio only greys the video options out
        options = app.tomlconfig.config[USER_OPTIONS]
        assert options[CK_AUDIO_ONLY] is True
        assert options[CK_PRESET] == "music"

    def test_a_change_by_hand_makes_it_custom_and_back(self, page):
        from types import SimpleNamespace

        app = self._app(page)

        app.quality.value = "720p"
        app._option_change(SimpleNamespace(control=app.quality))
        assert app.preset.value == "custom"

        app.quality.value = "1080p"
        app._option_change(SimpleNamespace(control=app.quality))
        assert app.preset.value == "editing"

    def test_best_quality_turns_nle_ready_off(self, page):
        from types import SimpleNamespace

        app = self._app(page)
        app.preset.value = "best"
        app._preset_change(SimpleNamespace(control=app.preset))

        assert app.nle_ready.value is False
        assert app.quality.value == "4320p"
        assert app.audio_only.value is False

    def test_picking_custom_changes_nothing(self, page):
        from types import SimpleNamespace

        app = self._app(page)
        app.preset.value = "custom"
        app._preset_change(SimpleNamespace(control=app.preset))

        assert app.quality.value == "1080p" and app.nle_ready.value is True

    def test_the_choice_comes_back_after_a_restart(self, page):
        from types import SimpleNamespace

        app = self._app(page)
        app.preset.value = "music"
        app._preset_change(SimpleNamespace(control=app.preset))

        # The saved options, not the file: other test modules may stand a mock in for
        # tomlkit, and what is under test here is what load_config makes of them.
        restarted = VideodlApp(page)
        restarted.tomlconfig = app.tomlconfig
        restarted.build_gui()
        restarted.load_config()
        assert restarted.preset.value == "music"
        assert restarted.audio_only.value is True


class TestPasteUrl:
    """Flet 1.x has no page.get_clipboard: the only way to read it is to await Clipboard().get()."""

    @pytest.fixture
    def clipboard(self, monkeypatch):
        import gui.app

        content = {"text": None}

        class FakeClipboard:
            async def get(self):
                return content["text"]

        monkeypatch.setattr(gui.app, "Clipboard", FakeClipboard)
        return content

    def test_pasting_puts_the_stripped_clipboard_in_the_link_field(self, page, clipboard):
        import asyncio

        app = VideodlApp(page)
        clipboard["text"] = "  not a link  \n"

        asyncio.run(app._paste_url(None))

        assert app.media_link.value == "not a link"
        assert app.media_link.border_color == "red"

    def test_an_empty_clipboard_leaves_the_field_alone(self, page, clipboard):
        import asyncio

        app = VideodlApp(page)
        app.media_link.value = "kept"

        asyncio.run(app._paste_url(None))

        assert app.media_link.value == "kept"


class TestLinkFromClipboard:
    """The empty link field takes a link just copied, and nothing else."""

    @pytest.fixture
    def clipboard(self, monkeypatch):
        import gui.app

        content = {"text": None}

        class FakeClipboard:
            async def get(self):
                return content["text"]

        monkeypatch.setattr(gui.app, "Clipboard", FakeClipboard)
        return content

    def _app(self, page, monkeypatch):
        app = VideodlApp(page)
        app.build_gui()
        app.load_config()
        monkeypatch.setattr(app, "_schedule_preview", lambda url: None)
        return app

    def _offer(self, app):
        import asyncio

        asyncio.run(app._offer_clipboard_link())

    def test_an_empty_field_takes_a_copied_link(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        clipboard["text"] = "https://example.com/watch?v=1\n"

        self._offer(app)

        assert app.media_link.value == "https://example.com/watch?v=1"
        assert not app.download_button.disabled

    def test_what_the_user_typed_is_never_replaced(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        app.media_link.value = "https://typed.example.com/"
        clipboard["text"] = "https://example.com/watch?v=1"

        self._offer(app)

        assert app.media_link.value == "https://typed.example.com/"

    def test_cleared_by_the_user_it_stays_cleared(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        clipboard["text"] = "https://example.com/watch?v=1"
        self._offer(app)

        app._clear_url(None)
        self._offer(app)

        assert app.media_link.value == ""

    def test_a_downloaded_link_is_not_offered_again(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        app.media_link.value = "https://example.com/watch?v=2"
        monkeypatch.setattr(app.page, "run_task", lambda *a, **k: None)
        app._download_clicked(None)
        app.media_link.value = ""
        clipboard["text"] = "https://example.com/watch?v=2"

        app._set_controls_enabled(True)
        self._offer(app)

        assert app.media_link.value == ""

    def test_it_can_be_turned_off(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        app.clipboard_link.value = False
        clipboard["text"] = "https://example.com/watch?v=1"

        self._offer(app)

        assert app.media_link.value == ""

    def test_not_while_a_download_runs(self, page, monkeypatch, clipboard):
        app = self._app(page, monkeypatch)
        app._set_controls_enabled(False)
        clipboard["text"] = "https://example.com/watch?v=1"

        self._offer(app)

        assert app.media_link.value == ""

    def test_the_window_coming_back_looks_at_the_clipboard(self, page, monkeypatch):
        from types import SimpleNamespace

        app = self._app(page, monkeypatch)
        page.run_task.reset_mock()

        page.window.on_event(SimpleNamespace(type=ft.WindowEventType.FOCUS))

        page.run_task.assert_called_once_with(app._offer_clipboard_link)


class TestQueue:
    """The batch runs through the queue, and the list shows where each link stands."""

    def _app(self, page, monkeypatch, outcomes):
        import gui.app
        from core.config_types import DownloadedFile

        app = VideodlApp(page)
        app.build_gui()
        monkeypatch.setattr(app, "_schedule_preview", lambda url: None)
        monkeypatch.setattr(gui.app, "notify", lambda *a: None)
        monkeypatch.setattr(gui.app, "create_ydl", lambda *a: MagicMock())
        tried = []

        def fake_download(ydl, config, cancel, progress_cb):
            tried.append(config.url)
            outcome = outcomes.get(config.url, "ok")
            if isinstance(outcome, Exception):
                raise outcome
            if callable(outcome):
                outcome()
            return [DownloadedFile(f"/dl/{len(tried)}.mp4", f"Title {len(tried)}", config.url)]

        monkeypatch.setattr(gui.app, "download", fake_download)
        return app, tried

    def _run(self, app, include_main=True):
        import asyncio

        app._include_main = include_main
        app._cancel_requested.clear()
        asyncio.run(app._run_download_async())

    def test_one_failure_does_not_stop_the_batch(self, page, monkeypatch):
        from gui.download_queue import DONE, ERROR

        app, tried = self._app(page, monkeypatch, {"https://b.example/2": Exception("HTTP Error 404")})
        app._queue.add_text("https://a.example/1\nhttps://b.example/2\nhttps://c.example/3")

        self._run(app)

        assert tried == ["https://a.example/1", "https://b.example/2", "https://c.example/3"]
        assert [i.status for i in app._queue.items] == [DONE, ERROR, DONE]
        assert "HTTP Error 404" in app._queue.items[1].message
        assert app._queue.items[0].message == "Title 1"
        assert app.queue_button.badge.label == "1"

    def test_the_link_in_the_field_goes_first_and_shows_in_the_list(self, page, monkeypatch):
        app, tried = self._app(page, monkeypatch, {})
        app.media_link.value = "https://main.example/v"
        app._queue.add_text("https://a.example/1")

        self._run(app)

        assert tried == ["https://main.example/v", "https://a.example/1"]
        assert [i.url for i in app._queue.items] == ["https://main.example/v", "https://a.example/1"]

    def test_a_single_download_stays_out_of_the_list(self, page, monkeypatch):
        app, tried = self._app(page, monkeypatch, {})
        app.media_link.value = "https://main.example/v"

        self._run(app)

        assert tried == ["https://main.example/v"]
        assert app._queue.items == []

    def test_a_link_added_while_it_runs_is_downloaded_too(self, page, monkeypatch):
        holder = {}
        app, tried = self._app(
            page, monkeypatch, {"https://a.example/1": lambda: holder["app"]._queue.add("https://late.example/2")}
        )
        holder["app"] = app
        app._queue.add_text("https://a.example/1")

        self._run(app)

        assert tried == ["https://a.example/1", "https://late.example/2"]

    def test_retry_when_idle_downloads_just_that_one(self, page, monkeypatch):
        from gui.download_queue import WAITING

        app, tried = self._app(page, monkeypatch, {"https://a.example/1": Exception("HTTP Error 500")})
        app.media_link.value = "https://main.example/v"
        app._queue.add_text("https://a.example/1")
        self._run(app)
        failed = app._queue.items[-1]
        started = []
        monkeypatch.setattr(app, "_start_download", lambda include_main: started.append(include_main))

        app._retry_queue_item(failed.id)

        assert failed.status == WAITING
        assert started == [False]

    def test_a_cancel_leaves_the_rest_waiting(self, page, monkeypatch):
        from core.exceptions import DownloadCancelled
        from gui.download_queue import WAITING

        holder = {}

        def cancel():
            holder["app"]._cancel_requested.set()
            raise DownloadCancelled

        app, tried = self._app(page, monkeypatch, {"https://a.example/1": cancel})
        holder["app"] = app
        app._queue.add_text("https://a.example/1\nhttps://b.example/2")

        self._run(app)

        assert tried == ["https://a.example/1"]
        assert [i.status for i in app._queue.items] == [WAITING, WAITING]

    def test_the_dialog_lists_each_link_with_its_actions(self, page, monkeypatch):
        app, _ = self._app(page, monkeypatch, {"https://b.example/2": Exception("HTTP Error 404")})
        app._queue.add_text("https://a.example/1\nhttps://b.example/2")
        self._run(app)

        app._open_queue_dialog(None)

        rows = app._queue_list.controls
        assert len(rows) == 2
        from gui.app import GF, gt

        tooltips = [[c.tooltip for c in row.controls if isinstance(c, ft.IconButton)] for row in rows]
        assert tooltips == [[gt(GF.queue_remove)], [gt(GF.queue_retry), gt(GF.queue_remove)]]
        page.show_dialog.assert_called_with(app._queue_dialog)

    def test_closing_the_dialog_queues_what_was_left_in_the_box(self, page, monkeypatch):
        app, _ = self._app(page, monkeypatch, {})
        app._queue_textfield.value = "https://a.example/1\nnope"

        app._close_queue_dialog(None)

        assert app._queue.waiting_urls() == ["https://a.example/1"]
        assert not app.download_button.disabled


def test_the_desktop_window_scrolls_rather_than_overflow(page):
    """With presets, Advanced open no longer fits a 700 px tall screen (the UI tests' window)."""
    app = VideodlApp(page)
    app.build_gui()

    assert page.scroll == ft.ScrollMode.AUTO


class TestHistory:
    """Each download lands in the history, which can open it, show it, or do it again."""

    def _app(self, page, monkeypatch):
        import gui.app
        from core.config_types import DownloadedFile

        app = VideodlApp(page)
        app.build_gui()
        monkeypatch.setattr(app, "_schedule_preview", lambda url: None)
        monkeypatch.setattr(gui.app, "notify", lambda *a: None)
        monkeypatch.setattr(gui.app, "create_ydl", lambda *a: MagicMock())
        files = {}

        def fake_download(ydl, config, cancel, progress_cb):
            if "fail" in config.url:
                raise Exception("HTTP Error 404")
            return [files.get(config.url) or DownloadedFile("/nowhere/v.mp4", "A video", config.url)]

        monkeypatch.setattr(gui.app, "download", fake_download)
        return app, files

    def _run(self, app, url):
        import asyncio

        app.media_link.value = url
        app._include_main = True
        app._cancel_requested.clear()
        asyncio.run(app._run_download_async())

    def test_a_download_is_recorded_with_its_options_a_failure_is_not(self, page, monkeypatch):
        from gui.config import CK_AUDIO_ONLY, CK_VQUALITY

        app, _ = self._app(page, monkeypatch)
        app.quality.value = "720p"

        self._run(app, "https://example.com/fail")
        self._run(app, "https://example.com/v")

        assert [e.url for e in app._history.entries] == ["https://example.com/v"]
        assert app._history.entries[0].options[CK_VQUALITY] == "720p"
        assert app._history.entries[0].options[CK_AUDIO_ONLY] is False

    def test_the_button_sits_in_the_top_row(self, page, monkeypatch):
        app, _ = self._app(page, monkeypatch)

        top_row = page.add.call_args.args[0]
        assert app.history_button in list(_all_controls(top_row))

    def test_rows_open_show_and_download_again(self, page, monkeypatch, tmp_path):
        from core.config_types import DownloadedFile
        from gui.app import GF, gt

        app, files = self._app(page, monkeypatch)
        real = tmp_path / "here.mp4"
        real.write_bytes(b"x")
        files["https://example.com/here"] = DownloadedFile(str(real), "Here", "https://example.com/here")
        self._run(app, "https://example.com/gone")
        self._run(app, "https://example.com/here")

        app._open_history_dialog(None)

        page.show_dialog.assert_called_with(app._history_dialog)
        here, gone = app._history_list.controls
        buttons = [c for c in here.controls if isinstance(c, ft.IconButton)]
        assert [b.tooltip for b in buttons] == [gt(GF.open_file), gt(GF.open_folder), gt(GF.history_again)]
        assert not buttons[0].disabled
        gone_open = next(c for c in gone.controls if isinstance(c, ft.IconButton))
        assert gone_open.disabled
        assert gone_open.tooltip == gt(GF.history_missing)

    def test_show_in_folder_falls_back_to_the_folder(self, page, monkeypatch, tmp_path):
        from gui.history import HistoryEntry

        app, _ = self._app(page, monkeypatch)
        paths = MagicMock()
        monkeypatch.setattr("gui.app.runtime.get_paths", lambda: paths)

        app._show_history_entry(HistoryEntry("t", "d", str(tmp_path / "deleted.mp4"), "u"))

        paths.open_folder.assert_called_once_with(str(tmp_path))
        paths.reveal_file.assert_not_called()

    def test_download_again_restores_link_and_options_then_starts(self, page, monkeypatch):
        from gui.config import CK_ACODEC, CK_AUDIO_ONLY, CK_ORIGINAL, CK_VQUALITY
        from gui.history import HistoryEntry
        from gui.presets import PRESET_MUSIC

        app, _ = self._app(page, monkeypatch)
        started = []
        monkeypatch.setattr(app, "_start_download", lambda include_main: started.append(include_main))
        entry = HistoryEntry(
            "Song",
            "2026-01-01T10:00:00",
            "/dl/song.opus",
            "https://example.com/song",
            {CK_AUDIO_ONLY: True, CK_ACODEC: "Auto", CK_VQUALITY: "not a quality", CK_ORIGINAL: True},
        )

        app._download_again(entry)

        assert app.media_link.value == "https://example.com/song"
        assert app.audio_only.value is True
        assert app.original_checkbox.value is False
        assert app.quality.value != "not a quality"
        assert app.preset.value == PRESET_MUSIC
        from gui.config import USER_OPTIONS

        assert app.tomlconfig.config[USER_OPTIONS][CK_AUDIO_ONLY] is True
        assert started == [True]
        page.pop_dialog.assert_called()

    def test_clear(self, page, monkeypatch):
        app, _ = self._app(page, monkeypatch)
        self._run(app, "https://example.com/v")

        app._clear_history_clicked(None)

        assert app._history.entries == []
        assert app._history_empty_text.visible
        assert not app._history_clear_button.visible


class TestUnreadableCookies:
    """Brave open on Windows failed every download, public videos included."""

    def _create(self, monkeypatch):
        from unittest.mock import PropertyMock

        import gui.app

        calls = []

        def create(opts, *_a):
            calls.append(opts)
            ydl = MagicMock()
            if "cookiesfrombrowser" in opts:
                type(ydl).cookiejar = PropertyMock(side_effect=RuntimeError("Could not copy Chrome cookie database"))
            return ydl

        monkeypatch.setattr(gui.app, "create_ydl", create)
        return gui.app, calls

    def test_the_download_goes_on_without_them(self, monkeypatch):
        module, calls = self._create(monkeypatch)

        _ydl, error = module._open_ydl({"verbose": True, "cookiesfrombrowser": ["brave"]}, None)

        assert "Could not copy" in str(error)
        assert calls[-1] == {"verbose": True}

    def test_readable_cookies_are_kept(self, monkeypatch):
        module, calls = self._create(monkeypatch)

        _ydl, error = module._open_ydl({"verbose": True}, None)

        assert error is None
        assert len(calls) == 1

    def test_other_errors_still_surface(self, monkeypatch):
        import gui.app

        monkeypatch.setattr(gui.app, "create_ydl", MagicMock(side_effect=ValueError("bad option")))

        with pytest.raises(ValueError, match="bad option"):
            gui.app._open_ydl({"verbose": True}, None)


class TestMainWindowLabels:
    def test_the_button_and_the_advanced_groups_follow_the_language(self, page):
        import gui.app

        app = VideodlApp(page)
        names = gui.app.get_available_languages_name()
        seen = []
        for name in names[:2]:
            app._current_language_name = name
            app._refresh_labels()
            seen.append([app.download_button.content, *(h.value for h, _ in app._advanced_headings)])

        assert seen[0] == ["Download", "Format", "Login and network", "Links and playlists", "Excerpt"]
        assert seen[1] == ["Télécharger", "Format", "Connexion et réseau", "Liens et playlists", "Extrait"]

        app._current_language_name = names[0]
        app._refresh_labels()

    def test_advanced_does_not_force_a_window_taller_than_the_screen(self, page):
        app = VideodlApp(page)
        app.advanced_section.expanded = True

        app._resize_window()

        assert page.window.height == app._height_collapsed + app._height_advanced
        assert page.window.min_height == app._height_collapsed
