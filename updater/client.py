"""Self-update of the desktop app, through Velopack.

Velopack installs the app, and its package holds the whole app folder, so an update
replaces what was installed. The updater before it (tufup) unpacked the new exe under
another name beside the old one and quit, which left 2.4.4 unable to open.

An update never stands between the user and the window: it downloads in the background
while the app runs, and the next launch installs it (start_velopack). If that install
fails, Velopack starts the version that was there and does not try again in that launch.
"""

import hashlib
import logging
import os
import pathlib
import sys
import threading

logger = logging.getLogger("videodl")

RELEASES_URL = "https://github.com/Kenshin9977/video-dl"
# A folder or URL to update from instead, for tools/prove_update.py, or "prerelease" for
# the GitHub pre-releases, which are how to try an update without offering it to anyone.
SOURCE_OVERRIDE = "VIDEO_DL_UPDATE_SOURCE"

FROZEN = getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def is_store_edition() -> bool:
    """Whether this install came from a store that delivers its own updates.

    Marked by a file the store installer lays down beside the executable.
    There is no compile-time constant to use here the way a C# build has one,
    and a marker beside the exe is checked the same way whether the app is
    frozen or run from source.

    A user who creates the file by hand simply turns self-updating off, which
    is a reasonable thing to want and not worth defending against.
    """
    base = pathlib.Path(sys.executable).parent if FROZEN else pathlib.Path(__file__).resolve().parent.parent
    return (base / "STORE_EDITION").exists()


def start_velopack() -> None:
    """Let Velopack do its part of a launch. Has to run before anything else.

    It installs an update downloaded earlier, and on Windows answers the launches its
    installer makes (--veloapp-install and the like), which must exit without a window.
    """
    if not FROZEN or is_store_edition():
        return
    try:
        import velopack

        velopack.App().run()
    except Exception as e:
        logger.warning(f"Velopack did not start (non-fatal): {e}")


def _manager():
    """Raises when the app was not installed by Velopack: nothing to update then."""
    import velopack

    source = os.environ.get(SOURCE_OVERRIDE)
    if source == "prerelease":
        source = velopack.GithubSource(RELEASES_URL, None, True)
    return velopack.UpdateManager(source or velopack.GithubSource(RELEASES_URL))


def installed_by_velopack() -> bool:
    """False for a portable copy too, which Velopack also updates."""
    try:
        return not _manager().get_is_portable()
    except Exception:
        return False


def _drop_damaged_package(app_id: str, release) -> None:
    """On macOS, delete an already downloaded package that is not what was published.

    Velopack reuses a package it finds on disk without checking it again. When one
    fails to install it deletes it, except on macOS (1.2.161), where the app would
    try the same damaged package at every launch and never get the update.
    """
    if sys.platform != "darwin":
        return
    package = pathlib.Path.home() / "Library/Caches/velopack" / app_id / "packages" / release.FileName
    if not package.is_file():
        return
    with package.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if digest.lower() != release.SHA256.lower():
        logger.warning(f"Downloaded update is damaged, fetching it again: {package.name}")
        package.unlink()


def download_update() -> str | None:
    """Download the newest version, if there is one, for the next launch to install.

    Returns its version. Never raises: the app works the same without an update.
    """
    try:
        manager = _manager()
        logger.info(f"Installed version: {manager.get_current_version()}")
        update = manager.check_for_updates()
        if update is None:
            logger.info("No update available")
            return None
        version = update.TargetFullRelease.Version
        logger.info(f"Update available: {version}")
        _drop_damaged_package(manager.get_app_id(), update.TargetFullRelease)
        manager.download_updates(update)
        logger.info(f"Update downloaded: {version}, installed at the next launch")
        return version
    except Exception as e:
        logger.info(f"Update check failed (non-fatal): {e}")
        return None


def update_in_background() -> None:
    # The Store certifies one binary and distributes it. An app that replaces
    # itself afterwards is running code the Store never reviewed, and leaves
    # the listing describing a version nobody has. There, updating is the
    # store's job.
    if is_store_edition():
        logger.info("Store edition: updates come from the store, not from the app.")
        return
    if FROZEN:
        threading.Thread(target=download_update, name="update", daemon=True).start()
