"""A link shared to video-dl from Android's share sheet lands in the link field.

The Android half (the share sheet entry, the intents) is Java in
extensions/videodl-share-target and only runs on a phone. What is tested here is
everything after the text reaches Python: finding the link in it, and the hook that
puts it in the field, against the real Flet and the real window.
"""

import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest


def _imported_against_a_mock() -> bool:
    flet = sys.modules.get("flet")
    app = sys.modules.get("gui.app")
    return isinstance(flet, MagicMock) or (app is not None and isinstance(getattr(app, "ft", None), MagicMock))


# As in test_gui_builds: other test modules mock flet, and gui.* may have been
# imported against the mock. Import them again against the real Flet, but only then:
# a second real Flet next to the one test_gui_builds already holds breaks its checks.
if _imported_against_a_mock():
    for _name in [
        name
        for name in list(sys.modules)
        if name.startswith(("flet", "gui")) or name in {"darkdetect", "sys_vars", "i18n", "i18n.lang"}
    ]:
        del sys.modules[_name]

import importlib  # noqa: E402

import runtime  # noqa: E402
from gui import share_target  # noqa: E402
from gui.share_target import first_url  # noqa: E402


class TestFirstUrl:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("https://youtu.be/dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"),
            ("Check this out https://youtu.be/dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"),
            (
                "  https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42\n",
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42",
            ),
            ("Title of the video\nhttps://youtu.be/abc?si=xyz", "https://youtu.be/abc?si=xyz"),
            ("Look at this: https://example.com/video.", "https://example.com/video"),
            ("(see https://example.com/v)", "https://example.com/v"),
            ('"https://example.com/v",', "https://example.com/v"),
            ("<https://example.com/v>", "https://example.com/v"),
            ("https://en.wikipedia.org/wiki/Foo_(bar)", "https://en.wikipedia.org/wiki/Foo_(bar)"),
            ("first https://a.example/1 then https://b.example/2", "https://a.example/1"),
            ("HTTP://EXAMPLE.COM/V", "HTTP://EXAMPLE.COM/V"),
            ("http:// not a link, https://example.com/v", "https://example.com/v"),
        ],
    )
    def test_takes_the_first_link_out_of_shared_text(self, text, expected):
        assert first_url(text) == expected

    @pytest.mark.parametrize(
        "text", [None, "", "no link here", "ftp://example.com/file", "https://", "www.example.com"]
    )
    def test_text_without_a_link_gives_nothing(self, text):
        assert first_url(text) is None

    def test_what_it_finds_passes_the_apps_own_validation(self):
        from utils.parse_util import validate_url

        assert validate_url(first_url("watch https://youtu.be/x now") or "")


class TestHandleSharedText:
    def test_the_link_is_passed_on(self):
        got = []
        share_target.handle_shared_text("Check this out https://youtu.be/x", got.append)
        assert got == ["https://youtu.be/x"]

    @pytest.mark.parametrize("data", [None, "", "just words", 42])
    def test_text_without_a_link_is_ignored(self, data):
        got = []
        share_target.handle_shared_text(data, got.append)
        assert got == []


@pytest.fixture
def page():
    page = MagicMock()
    page.services = []
    page.overlay = []
    page.controls = []
    return page


@pytest.fixture
def mods():
    """gui.app and gui.share_target as they are in sys.modules when the test runs.

    test_gui_builds imports them again at collection, so the ones imported at the top
    of this file may no longer be the ones gui.app reaches for.
    """
    return SimpleNamespace(app=importlib.import_module("gui.app"), share=importlib.import_module("gui.share_target"))


@pytest.fixture
def android(monkeypatch):
    monkeypatch.setattr(runtime, "_is_android", True)


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setattr(runtime, "_is_android", False)


class TestTheHook:
    def test_on_android_the_mobile_app_listens_for_shared_links(self, page, android, mods, monkeypatch):
        app = MagicMock()
        monkeypatch.setattr(mods.app, "VideodlApp", lambda page, mobile: app)

        mods.app._videodl_fletgui_mobile(page)

        targets = [s for s in page.services if isinstance(s, mods.share.ShareTarget)]
        assert len(targets) == 1
        assert isinstance(targets[0], mods.share.ft.Service)
        assert targets[0].on_text is not None

        handler: Any = targets[0].on_text
        handler(SimpleNamespace(data="Check this out https://youtu.be/x"))

        assert app.media_link.value == "https://youtu.be/x"
        app._url_validate.assert_called_once_with("https://youtu.be/x")

    def test_a_share_without_a_link_leaves_the_field_alone(self, page, android, mods, monkeypatch):
        app = MagicMock()
        app.media_link.value = "https://already.example/there"
        monkeypatch.setattr(mods.app, "VideodlApp", lambda page, mobile: app)

        mods.app._videodl_fletgui_mobile(page)
        target = next(s for s in page.services if isinstance(s, mods.share.ShareTarget))
        handler: Any = target.on_text
        handler(SimpleNamespace(data="nothing to see"))

        assert app.media_link.value == "https://already.example/there"
        app._url_validate.assert_not_called()

    def test_the_desktop_is_left_alone(self, page, desktop, mods):
        assert mods.share.attach(page, MagicMock()) is None
        assert page.services == []
        page.update.assert_not_called()

    def test_the_link_lands_in_the_real_link_field(self, page, mods, monkeypatch):
        """Against the real window: the field takes the link and turns green, as a paste does."""
        app = mods.app.VideodlApp(page)
        previews = []
        monkeypatch.setattr(app, "_schedule_preview", previews.append)

        mods.share.fill_link_field(app, "https://youtu.be/x")

        assert app.media_link.value == "https://youtu.be/x"
        assert app.media_link.border_color == "green"
        assert previews == ["https://youtu.be/x"]
