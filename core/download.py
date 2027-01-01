from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable

from yt_dlp import YoutubeDL
from yt_dlp.downloader.external import FFmpegFD
from yt_dlp.postprocessor import FFmpegPostProcessor
from yt_dlp.utils import DownloadCancelled as YtdlpDownloadCancelled

import runtime
from core import aria2c_progress, ffmpegfd_progress, vk_extractor, ytdlp_patch
from core.callbacks import CancelToken, ProgressCallback, StatusCallback, attempt_abort, attempt_aborted
from core.config_types import DownloadConfig, DownloadedFile
from core.encode import post_process_dl
from core.error_report import is_bot_check
from core.exceptions import DownloadCancelled, DownloadTimeout, PlaylistNotFound
from i18n.lang import GuiField as GF
from i18n.lang import get_text as gt

logger = logging.getLogger("videodl")


STALL_TIMEOUT = 120  # seconds without any progress before considered hung
# How long a stopped attempt gets to end before the download is given up on. Every
# downloader checks the stop signal within a second; this only runs out on a thread
# stuck where nothing checks it, and then retrying would only start a second one.
ABORT_GRACE = 60
WATCH_POLL: float = 5  # seconds between two looks at a running attempt
CANCEL_JOIN: float = 10  # seconds a cancelled attempt gets to end before DownloadCancelled is raised
MAX_RETRIES = 3
BASE_BACKOFF: float = 5  # seconds, doubles each retry

_STATUS_PATTERNS = [
    (re.compile(r"Extracting cookies from", re.IGNORECASE), GF.extracting_cookies),
    (re.compile(r"Solving JS challenge|\[jsc", re.IGNORECASE), GF.solving_js),
    (re.compile(r"Extracting URL|Downloading webpage|Downloading player", re.IGNORECASE), GF.fetching_info),
]


# The yt-dlp lines that explain a slow or failed download: which YouTube client it
# asked, which format it picked, which downloader fetched it. Logged at INFO, so
# they reach the log even when debug logging is off (it is, on Android).
_TRACE = re.compile(r"player API JSON|Downloading \d+ format\(s\)|Invoking \w+ downloader|JS runtimes")
_URL = re.compile(r"https?://\S+")
# Seconds between two "how fast is it going" lines while a download runs.
SPEED_REPORT_EVERY = 5


class _YdlUiLogger:
    """Bridges yt-dlp log messages to a StatusCallback."""

    def __init__(self, status_cb: StatusCallback):
        self._status_cb = status_cb
        # Called on every debug line: the running download's watchdog, set by download().
        self.on_activity: Callable[[], None] | None = None

    def _update_status(self, msg):
        for pattern, gui_field in _STATUS_PATTERNS:
            if pattern.search(msg):
                self._status_cb.on_status(gt(gui_field))
                return

    def debug(self, msg):
        if self.on_activity:
            self.on_activity()
        if _TRACE.search(msg):
            logger.info("yt-dlp: %s", _URL.sub("<url>", msg)[:200])
        logger.debug(msg)
        self._update_status(msg)

    def info(self, msg):
        logger.info(msg)
        self._update_status(msg)

    def warning(self, msg):
        logger.warning(msg)
        self._update_status(msg)

    def error(self, msg):
        logger.error(msg)


def create_ydl(
    ydl_opts: dict,
    status_cb: StatusCallback,
    ff_path: dict[str, str],
) -> YoutubeDL:
    """Create a reusable YoutubeDL instance (cookies extracted once)."""
    logger.debug("ydl options %s", ydl_opts)
    ytdlp_patch.install()
    ffmpegfd_progress.install()
    aria2c_progress.install()
    ydl_opts["logger"] = _YdlUiLogger(status_cb)
    ffmpeg_path = ff_path.get("ffmpeg", "ffmpeg")
    if ffmpeg_path != "ffmpeg":
        FFmpegPostProcessor._ffmpeg_location.set(ffmpeg_path)  # ty: ignore[invalid-argument-type]
        # Patch FFmpegFD.available so it finds our custom ffmpeg binary
        FFmpegFD.available = classmethod(lambda cls, path=None: True)  # ty: ignore[invalid-assignment]
    else:
        FFmpegPostProcessor._ffmpeg_location.set(None)
    if runtime.is_android() and ffmpeg_path != "ffmpeg":
        qjs_path = os.path.join(os.path.dirname(ffmpeg_path), "libqjs.so")
        if os.path.isfile(qjs_path):
            ydl_opts["js_runtimes"] = {"quickjs": {"path": qjs_path}}

    ydl = YoutubeDL(ydl_opts)
    vk_extractor.register(ydl)
    # Native downloads and post-processing stop at their next hook once their attempt
    # is told to, even one abandoned by a cancel after the GUI has moved on.
    ydl.add_progress_hook(_stop_if_attempt_aborted)
    ydl.add_postprocessor_hook(_stop_if_attempt_aborted)
    return ydl


def _stop_if_attempt_aborted(_status) -> None:
    if attempt_aborted():
        raise YtdlpDownloadCancelled


def _get_child_pids() -> set[int]:
    """Return PIDs of direct child processes (works on macOS/Linux)."""
    pid = os.getpid()
    try:
        out = subprocess.check_output(["pgrep", "-P", str(pid)], text=True, timeout=5)
        return {int(p) for p in out.split() if p.strip()}
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return set()


def _kill_new_children(before: set[int]) -> None:
    """Kill child processes that were spawned after *before* snapshot."""
    after = _get_child_pids()
    new = after - before
    for pid in new:
        try:
            logger.debug("Killing stuck child process %d", pid)
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


class _StallDetector:
    """Tracks whether yt-dlp is making progress via its progress hooks."""

    def __init__(self, stall_timeout: int = STALL_TIMEOUT):
        self._stall_timeout = stall_timeout
        self._last_activity = time.monotonic()
        self._lock = threading.Lock()

    def tick(self):
        """Called by yt-dlp progress/log hooks to signal activity."""
        with self._lock:
            self._last_activity = time.monotonic()

    def is_stalled(self) -> bool:
        with self._lock:
            return (time.monotonic() - self._last_activity) > self._stall_timeout


def download(
    ydl: YoutubeDL,
    config: DownloadConfig,
    cancel: CancelToken,
    progress_cb: ProgressCallback,
) -> list[DownloadedFile]:
    """Download config.url and post-process it. Returns the files it left on disk."""
    stall = _StallDetector()

    # yt-dlp registers progress_hooks once, when YoutubeDL is built. This used to put
    # its hook into ydl.params afterwards, where nothing ever called it: the watchdog
    # only saw progress through yt-dlp's verbose log lines, and would have killed a
    # healthy download the day those went quiet. add_progress_hook is the way in.
    last_report = [0.0]

    def tick_on_progress(status):
        stall.tick()
        # A download that crawls at 100 kB/s looks the same as a fast one in the
        # log unless the speed is written down. Every few seconds, it is.
        now = time.monotonic()
        if status.get("status") == "downloading" and now - last_report[0] >= SPEED_REPORT_EVERY:
            last_report[0] = now
            logger.info(
                "download: %.1f MB at %.2f MB/s, format %s",
                (status.get("downloaded_bytes") or 0) / 1e6,
                (status.get("speed") or 0) / 1e6,
                (status.get("info_dict") or {}).get("format_id"),
            )

    ydl.add_progress_hook(tick_on_progress)
    # Log lines count as activity too: they are all there is while extracting.
    ydl_logger = ydl.params.get("logger")
    if isinstance(ydl_logger, _YdlUiLogger):
        ydl_logger.on_activity = stall.tick
    try:
        infos_ydl = _extract_with_retries(ydl, config, cancel, stall)
    finally:
        # A batch reuses the ydl; do not leave one dead watchdog per URL behind.
        # yt-dlp has no public way to remove a hook.
        with contextlib.suppress(AttributeError, ValueError):
            ydl._progress_hooks.remove(tick_on_progress)

    if cancel.is_cancelled():
        raise DownloadCancelled
    return _finish_download(ydl, infos_ydl, config, cancel, progress_cb)


def force_ipv4(ydl: YoutubeDL) -> None:
    """Send this ydl's requests from IPv4 from now on.

    YouTube judges IPv6 more harshly (a whole /64 is scored as one client), and a
    home connection with IPv6 draws "Sign in to confirm you're not a bot" where the
    same line over IPv4 often does not; forcing IPv4 is the usual advice. yt-dlp
    builds its network layer once and reads source_address then, so setting the
    param alone would change nothing: drop the built one, as YoutubeDL.close() does,
    and the next request builds another with the new address.
    """
    ydl.params["source_address"] = "0.0.0.0"
    if "_request_director" in ydl.__dict__:
        ydl._request_director.close()
        del ydl._request_director


def _wait_for_attempt_to_end(t: threading.Thread, cancel: CancelToken, url: str) -> None:
    """Wait for a stopped attempt's thread to end, so the next one never overlaps it."""
    deadline = time.monotonic() + ABORT_GRACE
    while t.is_alive():
        if cancel.is_cancelled():
            t.join(timeout=CANCEL_JOIN)
            raise DownloadCancelled
        if time.monotonic() > deadline:
            logger.warning(
                "Attempt on %s did not stop within %ds; giving up rather than overlapping it", url, ABORT_GRACE
            )
            raise DownloadTimeout(url)
        t.join(timeout=min(1, WATCH_POLL))


def _extract_with_retries(ydl: YoutubeDL, config: DownloadConfig, cancel: CancelToken, stall: _StallDetector):
    """Run the extraction and download in a thread, retrying when the watchdog fires."""

    last_exc: BaseException | None = None
    retried_over_ipv4 = False
    for attempt in range(MAX_RETRIES):
        if cancel.is_cancelled():
            raise DownloadCancelled
        stall.tick()  # reset before each attempt
        children_before = _get_child_pids()

        result: list = []
        error: list = []

        def target():
            try:
                result.append(ydl.extract_info(config.url))  # noqa: B023
            except BaseException as e:
                error.append(e)  # noqa: B023

        # This attempt's own stop signal, set in its thread's context: the aria2c wait
        # loops and _stop_if_attempt_aborted read it there. Killing child processes
        # needs pgrep, which Windows does not have; this works everywhere and stops
        # only this attempt's own downloader.
        abort = threading.Event()
        ctx = contextvars.copy_context()
        ctx.run(attempt_abort.set, abort)
        t = threading.Thread(target=ctx.run, args=(target,), daemon=True)
        t.start()

        # Poll until thread finishes or stall detected
        watchdog_fired = False
        while t.is_alive():
            t.join(timeout=WATCH_POLL)
            if not t.is_alive():
                break
            if cancel.is_cancelled():
                abort.set()
                _kill_new_children(children_before)
                t.join(timeout=CANCEL_JOIN)
                raise DownloadCancelled
            if stall.is_stalled():
                logger.warning("No progress for %ds on %s - stopping this attempt", STALL_TIMEOUT, config.url)
                watchdog_fired = True
                abort.set()
                _kill_new_children(children_before)
                _wait_for_attempt_to_end(t, cancel, config.url)
                break

        # Never retry while this attempt is still running: both would download the
        # same file through the same YoutubeDL. _wait_for_attempt_to_end only returns
        # once the thread is gone. The verdict is the watchdog firing, not
        # stall.is_stalled() read again: a hook firing while the attempt winds down
        # resets that, and the stopped attempt then reads as a cancel by the user.
        if (watchdog_fired and (error or not result)) or (error and stall.is_stalled()):
            # Stall timeout - retry
            last_exc = error[0] if error else TimeoutError(f"stalled for {STALL_TIMEOUT}s on {config.url}")
            backoff = BASE_BACKOFF * (2**attempt)
            logger.warning(
                "Attempt %d/%d stalled for %s, retrying in %ds", attempt + 1, MAX_RETRIES, config.url, backoff
            )
            time.sleep(backoff)
            continue

        if error:
            exc = error[0]
            if isinstance(exc, YtdlpDownloadCancelled):
                raise DownloadCancelled from None
            if is_bot_check(exc) and not retried_over_ipv4 and not ydl.params.get("source_address"):
                retried_over_ipv4 = True
                logger.info("YouTube asked to confirm we are not a bot; trying once more over IPv4")
                force_ipv4(ydl)
                continue
            raise exc

        return result[0] if result else None
    raise DownloadTimeout(config.url) from last_exc


def _finish_download(
    ydl: YoutubeDL,
    infos_ydl: dict | None,
    config: DownloadConfig,
    cancel: CancelToken,
    progress_cb: ProgressCallback,
) -> list[DownloadedFile]:
    if infos_ydl is None:
        raise PlaylistNotFound
    is_playlist = infos_ydl.get("_type") == "playlist"
    if config.audio_only:
        # yt-dlp's own audio extraction is the last step: its path is the final one.
        entries = (infos_ydl.get("entries") or []) if is_playlist else [infos_ydl]
        return [_downloaded_file(entry, _ytdlp_final_path(entry), config) for entry in entries if entry]
    progress_cb.on_download_progress({"status": "finished", "progress_float": 1.0})
    files = []
    if is_playlist:
        for infos_ydl_entry in infos_ydl["entries"]:
            if cancel.is_cancelled():
                raise DownloadCancelled
            path = post_download(
                config.target_vcodec,
                ydl,
                infos_ydl_entry,
                cancel,
                progress_cb,
                config.ff_path,
            )
            files.append(_downloaded_file(infos_ydl_entry, path, config))
    else:
        path = post_download(config.target_vcodec, ydl, infos_ydl, cancel, progress_cb, config.ff_path)
        files.append(_downloaded_file(infos_ydl, path, config))
    if cancel.is_cancelled():
        raise DownloadCancelled
    return [f for f in files if f.path]


def _ytdlp_final_path(infos_ydl: dict) -> str:
    """Where yt-dlp left the file, after its own post-processors moved or converted it."""
    for requested in reversed(infos_ydl.get("requested_downloads") or []):
        if requested.get("filepath"):
            return requested["filepath"]
    return infos_ydl.get("filepath") or ""


def _downloaded_file(infos_ydl: dict, path: str, config: DownloadConfig) -> DownloadedFile:
    return DownloadedFile(
        path=path,
        title=infos_ydl.get("title") or "",
        url=infos_ydl.get("webpage_url") or config.url,
    )


def post_download(
    target_vcodec: str,
    ydl: YoutubeDL,
    infos_ydl: dict,
    cancel: CancelToken,
    progress_cb: ProgressCallback,
    ff_path: dict[str, str] | None = None,
) -> str:
    """
    Execute all needed processes after a youtube video download.

    Args:
        target_vcodec: Video codec target ("Best", "NLE", "x264", etc.)
        ydl: YoutubeDL instance
        infos_ydl: Video's infos fetched by yt-dlp
        cancel: Cancellation token
        progress_cb: Progress callback
        ff_path: FFmpeg/FFprobe paths

    Returns:
        The path of the finished file
    """
    ext = infos_ydl["ext"]
    media_filename_formated = ydl.prepare_filename(infos_ydl)
    full_path = f"{os.path.splitext(media_filename_formated)[0]}.{ext}"
    return post_process_dl(full_path, target_vcodec, cancel, progress_cb, ff_path)
