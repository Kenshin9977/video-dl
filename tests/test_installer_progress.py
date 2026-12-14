"""The installer windows show their progress as text, against the real Flet.

Flet 1.x has no ProgressBar.label: setting it raised nothing and showed nothing, so
the percentage and "Download complete" never reached the screen.
"""

import io
import json
import sys
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest

# Other test modules put a MagicMock in place of flet, and the installers may already
# have been imported against it. Import them again, against the real Flet.
if isinstance(sys.modules.get("flet"), MagicMock):
    for _name in [name for name in list(sys.modules) if name.startswith("flet")]:
        del sys.modules[_name]
for _name in ("utils.ffmpeg_install", "utils.quickjs_install"):
    sys.modules.pop(_name, None)

import flet as ft  # noqa: E402

from utils import ffmpeg_install, quickjs_install  # noqa: E402


class _InlineThread:
    """Runs the install on the calling thread, so the test sees it end."""

    def __init__(self, target, daemon=None):
        self._target = target

    def start(self):
        self._target()


def _fake_retrieve(names):
    """Write a zip holding names, reporting halfway then done like urlretrieve does."""

    def retrieve(url, path, reporthook):
        reporthook(1, 50, 100)
        with ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, b"binary")
        reporthook(2, 50, 100)

    return retrieve


@pytest.fixture
def page():
    page = MagicMock()
    page.shown = []

    def record(*_args):
        page.shown.append([c.value for c in page.add.call_args.args if isinstance(c, ft.Text)])

    page.update.side_effect = record
    return page


def _progress_texts(page):
    """What the line under the bar showed, update after update."""
    return [values[-1] for values in page.shown]


def test_the_ffmpeg_window_shows_the_percentage_then_completion(page, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ffmpeg_install, "ARCHITECTURE", "x86_64")
    monkeypatch.setattr(ffmpeg_install.threading, "Thread", _InlineThread)
    release = {"assets": [{"name": "ffmpeg-win64-gpl-shared.zip", "browser_download_url": "https://example"}]}
    monkeypatch.setattr(ffmpeg_install.urllib.request, "urlopen", lambda url: io.BytesIO(json.dumps(release).encode()))
    monkeypatch.setattr(
        ffmpeg_install.urllib.request, "urlretrieve", _fake_retrieve(["root/bin/ffmpeg.exe", "root/bin/ffprobe.exe"])
    )

    ffmpeg_install.ffmpeg_progress_page(page)

    texts = _progress_texts(page)
    assert "50.00%" in texts
    assert texts[-1] == "Download complete"


def test_the_quickjs_window_shows_the_percentage_then_completion(page, monkeypatch, tmp_path):
    monkeypatch.setattr(quickjs_install, "get_quickjs_install_folder", lambda: str(tmp_path))
    monkeypatch.setattr(quickjs_install.threading, "Thread", _InlineThread)
    monkeypatch.setattr(
        quickjs_install.urllib.request, "urlopen", lambda url: io.BytesIO(json.dumps({"version": "1"}).encode())
    )
    monkeypatch.setattr(quickjs_install.urllib.request, "urlretrieve", _fake_retrieve(["qjs.exe"]))

    quickjs_install.quickjs_progress_page(page)

    texts = _progress_texts(page)
    assert "50.00%" in texts
    assert texts[-1] == "Download complete"
