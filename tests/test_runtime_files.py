"""Opening a downloaded file, and showing it in its folder, on each desktop platform."""

import pytest

import runtime.desktop as desktop
from runtime.android import AndroidPaths


@pytest.fixture
def launched(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(desktop.os, "startfile", lambda path: calls.append(("startfile", path)), raising=False)
    return calls


class TestRevealFile:
    def test_windows_selects_the_file_in_explorer(self, monkeypatch, launched):
        monkeypatch.setattr(desktop, "PLATFORM", "Windows")

        desktop.DesktopPaths().reveal_file("C:/Users/me/Downloads/a clip.mp4")

        assert launched == [f'explorer /select,"{desktop.os.path.normpath("C:/Users/me/Downloads/a clip.mp4")}"']

    def test_macos_selects_the_file_in_finder(self, monkeypatch, launched):
        monkeypatch.setattr(desktop, "PLATFORM", "Darwin")

        desktop.DesktopPaths().reveal_file("/Users/me/Downloads/clip.mp4")

        assert launched == [["open", "-R", "/Users/me/Downloads/clip.mp4"]]

    def test_linux_opens_the_folder_that_holds_it(self, monkeypatch, launched):
        monkeypatch.setattr(desktop, "PLATFORM", "Linux")

        desktop.DesktopPaths().reveal_file("/home/me/Downloads/clip.mp4")

        assert launched == [["xdg-open", "/home/me/Downloads"]]


class TestOpenFile:
    def test_the_system_picks_the_application(self, monkeypatch, launched):
        monkeypatch.setattr(desktop, "PLATFORM", "Linux")

        desktop.DesktopPaths().open_file("/home/me/Downloads/clip.mp4")

        assert launched == [["xdg-open", "/home/me/Downloads/clip.mp4"]]

    def test_windows_hands_it_to_the_shell(self, monkeypatch, launched):
        monkeypatch.setattr(desktop, "PLATFORM", "Windows")

        desktop.DesktopPaths().open_file("C:/Users/me/Downloads/clip.mp4")

        assert launched == [("startfile", "C:/Users/me/Downloads/clip.mp4")]


def test_android_does_nothing_rather_than_fail():
    AndroidPaths().open_file("/storage/emulated/0/Download/video-dl/clip.mp4")
    AndroidPaths().reveal_file("/storage/emulated/0/Download/video-dl/clip.mp4")
