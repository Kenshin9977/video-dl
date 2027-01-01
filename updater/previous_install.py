"""Windows: remove the copy of video-dl that the installer before Velopack put down.

Up to 2.5.0 the app was installed by Inno Setup, in a folder of its own. Velopack's
installer knows nothing about it and would leave the user with two video-dl, the old
one never updating. Its own uninstaller removes it. Settings, history, ffmpeg and
cookies are kept elsewhere and are not touched.
"""

import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from updater.client import FROZEN, installed_by_velopack, is_store_edition

logger = logging.getLogger("videodl")

_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3A2C41-8B7D-4E29-9C15-video-dl-0001}_is1"
_SHELL_FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
# All the installer and the updater of that time ever put in the folder. STORE_EDITION
# is missing on purpose: that copy belongs to the Microsoft Store.
_OUR_FILES = {"video-dl.exe", "video-dl-windows.exe", "root.json", "unins000.exe", "unins000.dat", "unins000.msg"}


def _read_registry(key: str, name: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return os.path.expandvars(winreg.QueryValueEx(opened, name)[0])
    except OSError:
        return None


def holds_only_our_files(folder: Path) -> bool:
    """The old uninstaller deletes its whole folder, whatever else the user keeps there."""
    return all(entry.is_file() and entry.name.lower() in _OUR_FILES for entry in folder.iterdir())


def is_running(exe: Path) -> bool:
    """Windows refuses to open a running program for writing."""
    try:
        with exe.open("r+b"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _shortcuts() -> dict[Path, bytes]:
    """The app's shortcuts. Both installers give them the same name and place."""
    found = {}
    for name in ("Desktop", "Programs"):
        folder = _read_registry(_SHELL_FOLDERS, name)
        link = Path(folder) / "video-dl.lnk" if folder else None
        if link and link.is_file():
            found[link] = link.read_bytes()
    return found


def points_to(shortcut: bytes, folder: Path) -> bool:
    """A .lnk holds its target as text, in one encoding or the other."""
    name = folder.name
    return name.encode("ascii", "replace") in shortcut or name.encode("utf-16-le") in shortcut


def remove(wait: int = 60) -> bool:
    """Uninstall the old copy. Returns whether it is gone; if not, the next launch tries again."""
    location = _read_registry(_KEY, "InstallLocation")
    if not location:
        return False
    folder = Path(location)
    uninstaller = folder / "unins000.exe"
    if not uninstaller.is_file():
        return False
    if not holds_only_our_files(folder):
        logger.info(f"Previous install left alone, there is something else in {folder}")
        return False
    if is_running(folder / "video-dl.exe"):
        logger.info("Previous install is running, it will be removed another time")
        return False

    # <install folder>/current/video-dl.exe
    here = Path(sys.executable).parent.parent
    ours = {link: content for link, content in _shortcuts().items() if points_to(content, here)}
    try:
        subprocess.run([uninstaller, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=wait, check=False)
        # It finishes from a copy of itself, which may outlive the process started here.
        deadline = time.monotonic() + wait
        while _read_registry(_KEY, "InstallLocation") and time.monotonic() < deadline:
            time.sleep(0.5)
    finally:
        # It deletes the shortcuts by name, so it took the new ones along.
        for link, content in ours.items():
            if not link.exists():
                link.write_bytes(content)
    gone = _read_registry(_KEY, "InstallLocation") is None
    logger.info(f"Previous install removed: {gone}")
    return gone


def remove_previous_install() -> None:
    """Never raises: two copies are a nuisance, not a reason to fail."""
    if sys.platform != "win32" or not FROZEN or is_store_edition():
        return
    try:
        # A portable copy replaces nothing: whoever runs it may want both.
        if installed_by_velopack():
            remove()
    except Exception as e:
        logger.info(f"Previous install not removed (non-fatal): {e}")
