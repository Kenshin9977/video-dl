import argparse
import logging
import os
import platform
import sys
import threading
import warnings

from videodl_logger import videodl_logger

warnings.filterwarnings("ignore", message="urllib3.*doesn't match a supported version")


def _patch_mac_ver() -> None:
    """Give platform.mac_ver() a real version string on macOS.

    Python 3.14's mac_ver() returns '' on macOS 26, and darkdetect (and anything
    else that parses the version) then does int('') and crashes the whole GUI at
    import. sw_vers reports the real version regardless of the interpreter bug, so
    fill the gap from it. A no-op when mac_ver() already works.

    The replacement swallows arguments because the real mac_ver() takes three
    optional ones. Nothing here passes any, but a stdlib signature is not ours to
    narrow, and dropping the *_ makes the type checker right for the wrong reason.
    """
    if sys.platform != "darwin" or platform.mac_ver()[0]:
        return
    import subprocess

    try:
        version = subprocess.run(
            ["sw_vers", "-productVersion"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except Exception:
        return
    if version:
        platform.mac_ver = lambda *_: (version, ("", "", ""), platform.machine())  # ty: ignore[invalid-assignment]


def _silence_windows_loader_dialogs() -> None:
    """Stop Windows from popping a message box when a child process can't load a DLL.

    aria2c, ffmpeg and qjs are launched as subprocesses. When one is missing a DLL,
    the Windows loader shows a "code execution cannot proceed" dialog per missing
    library — the app has no way to catch or dismiss it, and the user just sees a
    stack of errors on startup. This bit a user with a dynamically-linked aria2c
    that shipped without its DLLs: _runs_ok() launching it to check it worked was
    itself what raised the dialogs.

    SetErrorMode with SEM_FAILCRITICALERRORS makes the loader return an error code
    instead. It is process-wide and inherited by every child, including the ones
    yt-dlp spawns, so a broken binary now fails quietly and the app falls back.
    """
    if sys.platform != "win32":
        return
    import ctypes

    SEM_FAILCRITICALERRORS = 0x0001
    SEM_NOGPFAULTERRORBOX = 0x0002
    SEM_NOOPENFILEERRORBOX = 0x8000
    ctypes.windll.kernel32.SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX)


_patch_mac_ver()


def _use_the_bundled_flet_client() -> None:
    """On Linux, make flet pick the client archive the build put in the binary.

    flet names the archive it looks for after the distro it detects at runtime
    (flet-linux-ubuntu24.04-amd64.tar.gz on one machine, debian12 on another), so the
    one bundled at build time only matched machines like the build runner. Anywhere
    else flet downloaded a client instead. There is one bundled archive: use it.
    """
    if sys.platform != "linux" or not getattr(sys, "frozen", False):
        return
    import glob

    import flet_desktop

    bundled = glob.glob(os.path.join(flet_desktop.get_package_bin_dir(), "flet-linux-*.tar.gz"))
    if len(bundled) == 1:
        name = os.path.basename(bundled[0])
        flet_desktop.get_artifact_filename = lambda: name  # ty: ignore[invalid-assignment]


_use_the_bundled_flet_client()
_silence_windows_loader_dialogs()


# yt-dlp imports these lazily, inside try/except ImportError, and degrades
# silently when they are absent: no audio tagging without mutagen, no AES without
# Cryptodome, no websocket transport without websockets. A frozen binary that
# dropped one of them looks perfectly healthy until a user hits the code path.
_REQUIRED_YT_DLP_DEPS = frozenset({"Cryptodome", "brotli", "certifi", "mutagen", "websockets", "yt_dlp_ejs"})


def selftest() -> None:
    """Import every heavy dependency, check yt-dlp is whole, and exit.

    The packaged binary is the only place a missing PyInstaller hiddenimport
    shows up, and it shows up at startup. CI runs this against the frozen
    executable so the failure lands on a pull request instead of in a published
    release. Paths are deliberately not initialized: that would try to download
    ffmpeg on a bare runner.
    """
    # Loads the C extension behind XML/plist parsing. On macOS it links libexpat,
    # which the build repoints at a bundled copy; import it here so a broken repoint
    # fails CI instead of crashing a user the first time the app reads a plist.
    import plistlib  # noqa: F401

    import flet  # noqa: F401
    import velopack  # noqa: F401
    from yt_dlp.dependencies import available_dependencies
    from yt_dlp.version import __version__ as yt_dlp_version

    from core import aria2c_progress, ffmpegfd_progress, ytdlp_patch
    from core.download import download  # noqa: F401
    from gui.app import videodl_gui  # noqa: F401
    from sys_vars import init_paths  # noqa: F401
    from updater.client import start_velopack  # noqa: F401

    missing = _REQUIRED_YT_DLP_DEPS - set(available_dependencies)
    if missing:
        raise SystemExit(f"yt-dlp is missing dependencies: {', '.join(sorted(missing))}")

    # All three reach into yt-dlp's internals to report progress, and all three fail
    # soft at runtime. This is the place that makes a yt-dlp bump that broke one loud.
    if not ytdlp_patch.install():
        raise SystemExit("the ffmpeg progress patch no longer applies to this yt-dlp")
    if not ffmpegfd_progress.install():
        raise SystemExit("the ffmpeg download progress patch no longer applies to this yt-dlp")
    if not aria2c_progress.install():
        raise SystemExit("the aria2c progress patch no longer applies to this yt-dlp")

    # Our VK extractor only reaches VK by taking the built-in one's place, and it can
    # only do that while they share a key. In a frozen binary this also proves
    # yt_dlp.extractor.vk got bundled, which lazy extractor loading makes easy to miss.
    from core.vk_extractor import VKIE

    if VKIE.ie_key() != "VK":
        raise SystemExit("the VK extractor no longer replaces the built-in one")

    # From 0.83 flet no longer ships the desktop runtime inside flet_desktop: on first
    # launch it downloads 95 MB from GitHub, unverified, and runs it, and a machine
    # with no network gets no window at all. v2.3.10 shipped exactly that, 35 MB
    # instead of 73, and CI was green. flet still prefers a runtime placed in
    # flet_desktop/app, so that is what the bundle has to carry.
    # ponytail: "non-empty" only, it does not check the archive matches this platform.
    import flet_desktop

    runtime_dir = os.path.join(os.path.dirname(flet_desktop.__file__), "app")
    if not os.path.isdir(runtime_dir) or not os.listdir(runtime_dir):
        raise SystemExit(f"the Flet desktop runtime is not bundled ({runtime_dir} is empty)")

    print(f"selftest ok (yt-dlp {yt_dlp_version})")


def main():
    # Before argparse: on Windows the installer launches the app with arguments of its own.
    from updater.client import start_velopack

    start_velopack()

    parser = argparse.ArgumentParser(description="video-dl")
    parser.add_argument("--debug", action="store_true", help="Enable debug logs for video-dl only")
    parser.add_argument(
        "--verbose", action="store_true", help="Enable debug logs for all libraries (Flet, urllib3, etc.)"
    )
    parser.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.selftest:
        selftest()
        return

    videodl_logger(debug=args.debug or args.verbose, verbose=args.verbose)
    logger = logging.getLogger("videodl")
    from updater.client import update_in_background

    update_in_background()

    # In the background: the old uninstaller takes a few seconds.
    from updater.previous_install import remove_previous_install

    threading.Thread(target=remove_previous_install, name="previous-install", daemon=True).start()

    # On macOS, point Flet at the icon-patched bundle before the first window
    # opens. init_paths() below can open the aria2 install progress window, and
    # without this it would carry Flet's default icon instead of video-dl's.
    # Idempotent: videodl_gui() calls it again and it returns early.
    if sys.platform == "darwin":
        from gui.app import _patch_flet_macos_bundle

        _patch_flet_macos_bundle()

    logger.debug("Initializing binary paths")
    from sys_vars import init_paths

    init_paths()

    logger.debug("GUI startup")
    from gui.app import videodl_gui

    videodl_gui()


if __name__ == "__main__":
    main()
