"""The end of download notification: one command per desktop platform, none on Android."""

import base64
import subprocess

import pytest

import utils.notify as notify_module
from utils.notify import notification_command, notify


@pytest.fixture(autouse=True)
def _no_registry_writes(monkeypatch):
    monkeypatch.setattr(notify_module, "_register_windows_app_id", lambda: notify_module.WINDOWS_APP_ID)


def _decoded_script(command: list[str] | None) -> str:
    assert command is not None
    return base64.b64decode(command[-1]).decode("utf-16-le")


class TestWindows:
    def test_a_toast_through_windows_powershell(self):
        command = notification_command("Windows", "Download finished", "A video")

        assert command is not None
        assert command[0] == "powershell.exe"
        assert "-EncodedCommand" in command
        script = _decoded_script(command)
        assert "<text>Download finished</text><text>A video</text>" in script
        assert f"CreateToastNotifier('{notify_module.WINDOWS_APP_ID}')" in script

    def test_titles_cannot_break_out_of_the_xml_or_the_script(self):
        script = _decoded_script(notification_command("Windows", "Rock & <Roll>", "It's done"))

        assert "<text>Rock &amp; &lt;Roll&gt;</text>" in script
        assert "<text>It''s done</text>" in script


class TestMacOS:
    def test_osascript_with_quotes_escaped(self):
        backslash = chr(92)
        command = notification_command("Darwin", "Download finished", f'The "best" {backslash} clip')

        escaped = f'The {backslash}"best{backslash}" {backslash * 2} clip'
        assert command == ["osascript", "-e", f'display notification "{escaped}" with title "Download finished"']


class TestLinux:
    def test_notify_send_when_installed(self, monkeypatch):
        monkeypatch.setattr(notify_module.shutil, "which", lambda name: "/usr/bin/notify-send")

        assert notification_command("Linux", "Done", "A video") == [
            "notify-send",
            "--app-name=video-dl",
            "Done",
            "A video",
        ]

    def test_nothing_without_it(self, monkeypatch):
        monkeypatch.setattr(notify_module.shutil, "which", lambda name: None)

        assert notification_command("Linux", "Done", "A video") is None
        assert notify("Linux", "Done", "A video") is False


def test_android_and_anything_else_get_none():
    assert notification_command("Android", "Done", "A video") is None


class TestNotify:
    def test_it_does_not_wait_for_the_notification(self, monkeypatch):
        started = []
        monkeypatch.setattr(subprocess, "Popen", lambda command, **kwargs: started.append(command))

        assert notify("Darwin", "Done", "A video") is True
        assert started[0][0] == "osascript"

    def test_a_failure_never_reaches_the_download(self, monkeypatch):
        def broken(*args, **kwargs):
            raise OSError("no osascript")

        monkeypatch.setattr(subprocess, "Popen", broken)

        assert notify("Darwin", "Done", "A video") is False
