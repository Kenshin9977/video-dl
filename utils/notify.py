"""A system notification when a download ends while the window is in the background.

Flet 1.1.4 has no notification service, so each desktop platform gets the tool it
already ships: a WinRT toast through Windows PowerShell, `osascript` on macOS,
`notify-send` on Linux when it is installed. Android gets none: showing one takes a
notification channel and a runtime permission, which Flet does not expose.

Fire and forget. A notification that cannot be shown is logged, never raised: it
must not turn a finished download into an error.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape

logger = logging.getLogger("videodl")

APP_NAME = "video-dl"
# The identity Windows shows the toast under. Registered under HKCU (below), which
# is all an unpackaged app needs since Windows 10: no Start Menu shortcut required.
WINDOWS_APP_ID = "Kenshin9977.video-dl"
# Fallback when the registration fails: Windows PowerShell's own identity, which
# every Windows has. The toast then says "Windows PowerShell" above our text.
_POWERSHELL_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def _register_windows_app_id() -> str:
    """Give toasts our name and icon. Returns the app id to show them under."""
    try:
        import winreg

        with winreg.CreateKey(  # type: ignore[attr-defined]
            winreg.HKEY_CURRENT_USER,  # type: ignore[attr-defined]
            rf"Software\Classes\AppUserModelId\{WINDOWS_APP_ID}",
        ) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)  # type: ignore[attr-defined]
            icon = _icon_path()
            if icon:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)  # type: ignore[attr-defined]
        return WINDOWS_APP_ID
    except OSError as e:
        logger.info("Could not register the notification identity: %s", e)
        return _POWERSHELL_APP_ID


def _icon_path() -> str | None:
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (getattr(sys, "_MEIPASS", ""), os.path.join(here, "..")):
        for name in ("icon.png", "icon.ico"):
            candidate = os.path.normpath(os.path.join(base, name))
            if base and os.path.isfile(candidate):
                return candidate
    return None


def _powershell_literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _applescript_literal(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def windows_toast_script(title: str, body: str, app_id: str) -> str:
    toast = (
        '<toast><visual><binding template="ToastGeneric">'
        f"<text>{escape(title)}</text><text>{escape(body)}</text>"
        "</binding></visual></toast>"
    )
    return "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
            " ContentType = WindowsRuntime] | Out-Null",
            "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null",
            "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument",
            f"$xml.LoadXml({_powershell_literal(toast)})",
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)",
            f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier({_powershell_literal(app_id)})"
            ".Show($toast)",
        ]
    )


def notification_command(platform: str, title: str, body: str) -> list[str] | None:
    """The command that shows the notification on `platform`, or None if there is none."""
    if platform == "Windows":
        script = windows_toast_script(title, body, _register_windows_app_id())
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        # Windows PowerShell 5.1, not pwsh: only it loads WinRT types this way, and
        # it is on every Windows 10 and 11.
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
    if platform == "Darwin":
        script = f"display notification {_applescript_literal(body)} with title {_applescript_literal(title)}"
        return ["osascript", "-e", script]
    if platform == "Linux" and shutil.which("notify-send"):
        return ["notify-send", f"--app-name={APP_NAME}", title, body]
    return None


def notify(platform: str, title: str, body: str) -> bool:
    """Show a notification without waiting for it. False when the platform has no way to."""
    try:
        command = notification_command(platform, title, body)
        if command is None:
            return False
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return True
    except Exception as e:
        logger.info("Could not show a notification: %s", e)
        return False
