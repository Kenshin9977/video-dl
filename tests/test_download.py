from __future__ import annotations

import logging
import signal
import subprocess
import sys
import time
from unittest.mock import MagicMock, patch

import pytest
from yt_dlp.utils import DownloadCancelled as YtdlpDownloadCancelled

# ---------------------------------------------------------------------------
# Mock the heavy GUI dependencies before importing core.download.
#
# yt_dlp is deliberately NOT mocked. It used to be, and replacing a package tree
# with MagicMocks in sys.modules leaks into every test module collected afterwards:
# whichever one needs the real yt-dlp got a mock instead, and re-importing the real
# one on top left yt-dlp's own provider registry half full of MagicMocks. It is a
# hard dependency of this project, it is installed, and the tests below patch what
# they need by name.
# ---------------------------------------------------------------------------
_mock_lang = MagicMock()
_mock_lang.GuiField = MagicMock()
_mock_lang.get_text = MagicMock(side_effect=lambda field: f"text_{field}")

for _mod in [
    "core.hwaccel",
    "i18n",
    "i18n.lang",
    "sys_vars",
]:
    sys.modules[_mod] = MagicMock()

sys.modules["i18n.lang"] = _mock_lang

# Force reimport so the module picks up our mocks
sys.modules.pop("core.download", None)

import core.download as download_mod  # noqa: E402
from core.config_types import DownloadedFile  # noqa: E402
from core.download import (  # noqa: E402
    _STATUS_PATTERNS,
    MAX_RETRIES,
    STALL_TIMEOUT,
    _finish_download,
    _get_child_pids,
    _kill_new_children,
    _StallDetector,
    _YdlUiLogger,
    download,
    post_download,
)
from core.exceptions import DownloadCancelled, DownloadTimeout, PlaylistNotFound  # noqa: E402

# GF members are MagicMock attributes - build a lookup by identity
_GF = _mock_lang.GuiField
_FIELD_BY_MOCK = {
    _GF.extracting_cookies: "extracting_cookies",
    _GF.solving_js: "solving_js",
    _GF.fetching_info: "fetching_info",
}


def _make_config(audio_only=False, target_vcodec="NLE", ff_path=None):
    """Build a mock DownloadConfig-like object."""
    config = MagicMock()
    config.audio_only = audio_only
    config.target_vcodec = target_vcodec
    config.ff_path = ff_path or {}
    return config


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
class TestStatusPatterns:
    """Validate _STATUS_PATTERNS regex matching."""

    @pytest.mark.parametrize(
        ("log_msg", "expected_name"),
        [
            ("Extracting cookies from Chrome", "extracting_cookies"),
            ("[cookies] Extracting Cookies from firefox", "extracting_cookies"),
            ("Solving JS challenge for player", "solving_js"),
            ("Extracting URL https://example.com", "fetching_info"),
            ("Downloading webpage", "fetching_info"),
            ("Downloading player API JSON", "fetching_info"),
        ],
    )
    def test_pattern_matches_expected_field(self, log_msg, expected_name):
        matched = False
        for pattern, gui_field in _STATUS_PATTERNS:
            if pattern.search(log_msg):
                assert _FIELD_BY_MOCK.get(gui_field) == expected_name
                matched = True
                break
        assert matched, f"No pattern matched: {log_msg!r}"

    @pytest.mark.parametrize(
        "log_msg",
        [
            "Starting download of video",
            "Merging formats into mkv",
            "[download] 50.0% of 100MiB",
            "Writing video metadata",
        ],
    )
    def test_no_false_positives(self, log_msg):
        for pattern, _ in _STATUS_PATTERNS:
            assert not pattern.search(log_msg), f"Unexpected match for: {log_msg!r}"

    def test_all_patterns_are_case_insensitive(self):
        import re

        for pattern, _ in _STATUS_PATTERNS:
            assert pattern.flags & re.IGNORECASE


class TestYdlUiLogger:
    """Test _YdlUiLogger bridges log messages to StatusCallback correctly."""

    def _make_logger(self):
        status_cb = MagicMock()
        return _YdlUiLogger(status_cb), status_cb

    def test_debug_matching_updates_status(self):
        logger, status_cb = self._make_logger()
        logger.debug("Extracting cookies from Chrome")
        status_cb.on_status.assert_called_once()

    def test_info_matching_updates_status(self):
        logger, status_cb = self._make_logger()
        logger.info("Downloading webpage")
        status_cb.on_status.assert_called_once()

    def test_debug_non_matching_no_update(self):
        logger, status_cb = self._make_logger()
        logger.debug("Some random debug message")
        status_cb.on_status.assert_not_called()

    def test_warning_does_not_update_status(self):
        logger, status_cb = self._make_logger()
        logger.warning("Some random warning message")
        status_cb.on_status.assert_not_called()

    def test_error_does_not_update_status(self):
        logger, status_cb = self._make_logger()
        logger.error("Extracting cookies from Chrome")
        status_cb.on_status.assert_not_called()


class TestFinishDownload:
    """Test _finish_download branching logic."""

    def test_none_raises_playlist_not_found(self):
        cancel = MagicMock()
        progress_cb = MagicMock()
        config = _make_config()
        with pytest.raises(PlaylistNotFound):
            _finish_download(MagicMock(), None, config, cancel, progress_cb)

    def test_audio_only_returns_early(self):
        cancel = MagicMock()
        progress_cb = MagicMock()
        config = _make_config(audio_only=True)
        _finish_download(MagicMock(), {"_type": "video"}, config, cancel, progress_cb)
        progress_cb.on_download_progress.assert_not_called()

    @patch("core.download.post_download")
    def test_single_video_updates_progress(self, mock_pd):
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        progress_cb = MagicMock()
        config = _make_config()
        _finish_download(MagicMock(), {"_type": "video", "ext": "mp4"}, config, cancel, progress_cb)
        progress_cb.on_download_progress.assert_called()

    @patch("core.download.post_download")
    def test_playlist_iterates_entries(self, mock_pd):
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        progress_cb = MagicMock()
        config = _make_config()
        entries = [{"ext": "mp4"}, {"ext": "webm"}]
        _finish_download(MagicMock(), {"_type": "playlist", "entries": entries}, config, cancel, progress_cb)
        progress_cb.on_download_progress.assert_called()

    @patch("core.download.post_download")
    def test_cancel_during_playlist_raises(self, mock_pd):
        cancel = MagicMock()
        cancel.is_cancelled.side_effect = [False, True]
        progress_cb = MagicMock()
        config = _make_config()
        entries = [{"ext": "mp4"}, {"ext": "webm"}]
        with pytest.raises(DownloadCancelled):
            _finish_download(MagicMock(), {"_type": "playlist", "entries": entries}, config, cancel, progress_cb)


# ---------------------------------------------------------------------------
# Phase 1 - _StallDetector
# ---------------------------------------------------------------------------
class TestStallDetector:
    def test_not_stalled_just_after_creation(self):
        sd = _StallDetector(stall_timeout=10)
        assert sd.is_stalled() is False

    @patch("core.download.time")
    def test_stalled_after_timeout(self, mock_time):
        mock_time.monotonic.return_value = 0.0
        sd = _StallDetector(stall_timeout=10)
        mock_time.monotonic.return_value = 11.0
        assert sd.is_stalled() is True

    @patch("core.download.time")
    def test_not_stalled_at_exact_boundary(self, mock_time):
        mock_time.monotonic.return_value = 0.0
        sd = _StallDetector(stall_timeout=10)
        mock_time.monotonic.return_value = 10.0
        assert sd.is_stalled() is False

    @patch("core.download.time")
    def test_tick_resets_timer(self, mock_time):
        mock_time.monotonic.return_value = 0.0
        sd = _StallDetector(stall_timeout=10)
        mock_time.monotonic.return_value = 9.0
        sd.tick()  # reset at t=9
        mock_time.monotonic.return_value = 18.0
        assert sd.is_stalled() is False  # only 9s since tick
        mock_time.monotonic.return_value = 20.0
        assert sd.is_stalled() is True  # 11s since tick

    @patch("core.download.time")
    def test_custom_timeout(self, mock_time):
        mock_time.monotonic.return_value = 0.0
        sd = _StallDetector(stall_timeout=5)
        mock_time.monotonic.return_value = 6.0
        assert sd.is_stalled() is True

    @patch("core.download.time")
    def test_tick_then_stall(self, mock_time):
        mock_time.monotonic.return_value = 0.0
        sd = _StallDetector(stall_timeout=10)
        mock_time.monotonic.return_value = 5.0
        sd.tick()
        mock_time.monotonic.return_value = 5.0
        assert sd.is_stalled() is False


# ---------------------------------------------------------------------------
# Phase 2 - _get_child_pids
# ---------------------------------------------------------------------------
class TestGetChildPids:
    @patch("core.download.subprocess.check_output", return_value="1234\n5678\n")
    def test_parses_normal_output(self, mock_check):
        result = _get_child_pids()
        assert result == {1234, 5678}

    @patch("core.download.subprocess.check_output", return_value="\n")
    def test_empty_output(self, mock_check):
        assert _get_child_pids() == set()

    @patch("core.download.subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "pgrep"))
    def test_called_process_error(self, mock_check):
        assert _get_child_pids() == set()

    @patch("core.download.subprocess.check_output", side_effect=FileNotFoundError)
    def test_file_not_found(self, mock_check):
        assert _get_child_pids() == set()

    @patch("core.download.subprocess.check_output", side_effect=subprocess.TimeoutExpired("pgrep", 5))
    def test_timeout_expired(self, mock_check):
        assert _get_child_pids() == set()


# ---------------------------------------------------------------------------
# Phase 2 - _kill_new_children
# ---------------------------------------------------------------------------
class TestKillNewChildren:
    @patch("core.download.os.kill")
    @patch("core.download._get_child_pids", return_value={100, 200, 300})
    def test_kills_only_new_pids(self, mock_get, mock_kill):
        _kill_new_children({100})
        killed_pids = {call[0][0] for call in mock_kill.call_args_list}
        assert killed_pids == {200, 300}
        for call in mock_kill.call_args_list:
            assert call[0][1] == signal.SIGTERM

    @patch("core.download.os.kill")
    @patch("core.download._get_child_pids", return_value={100})
    def test_no_new_pids_no_kill(self, mock_get, mock_kill):
        _kill_new_children({100})
        mock_kill.assert_not_called()

    @patch("core.download.os.kill", side_effect=OSError("No such process"))
    @patch("core.download._get_child_pids", return_value={200})
    def test_oserror_silently_ignored(self, mock_get, mock_kill):
        _kill_new_children(set())  # should not raise


# ---------------------------------------------------------------------------
# Phase 4 - post_download
# ---------------------------------------------------------------------------
class TestPostDownload:
    @patch("core.download.post_process_dl")
    def test_constructs_correct_path(self, mock_ppdl):
        ydl = MagicMock()
        ydl.prepare_filename.return_value = "/tmp/My Video.webm"
        infos = {"ext": "mp4"}
        cancel = MagicMock()
        progress_cb = MagicMock()
        post_download("x264", ydl, infos, cancel, progress_cb, {"ffmpeg": "ffmpeg"})
        expected_path = "/tmp/My Video.mp4"
        mock_ppdl.assert_called_once_with(expected_path, "x264", cancel, progress_cb, {"ffmpeg": "ffmpeg"})

    @patch("core.download.post_process_dl")
    def test_ext_from_infos_dict(self, mock_ppdl):
        ydl = MagicMock()
        ydl.prepare_filename.return_value = "/tmp/vid.mkv"
        infos = {"ext": "webm"}
        cancel = MagicMock()
        post_download("NLE", ydl, infos, cancel, MagicMock())
        called_path = mock_ppdl.call_args[0][0]
        assert called_path == "/tmp/vid.webm"


# ---------------------------------------------------------------------------
# Phase 5 - download() with threading and retry
# ---------------------------------------------------------------------------
def _make_ydl(extract_result=None, extract_error=None):
    ydl = MagicMock()
    ydl.params = {"progress_hooks": [], "logger": MagicMock()}
    if extract_error:
        ydl.extract_info.side_effect = extract_error
    else:
        ydl.extract_info.return_value = extract_result
    return ydl


class TestDownload:
    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_success(self, mock_pids, mock_finish):
        ydl = _make_ydl(extract_result={"_type": "video", "ext": "mp4"})
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"
        download(ydl, config, cancel, MagicMock())
        mock_finish.assert_called_once()

    @patch("core.download._get_child_pids", return_value=set())
    def test_cancel_before_start(self, mock_pids):
        ydl = _make_ydl(extract_result={})
        cancel = MagicMock()
        cancel.is_cancelled.return_value = True
        config = _make_config()
        config.url = "https://example.com/video"
        with pytest.raises(DownloadCancelled):
            download(ydl, config, cancel, MagicMock())

    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_ytdlp_cancelled_converted(self, mock_pids, mock_finish):
        ydl = _make_ydl(extract_error=YtdlpDownloadCancelled("cancelled"))
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"
        with pytest.raises(DownloadCancelled):
            download(ydl, config, cancel, MagicMock())

    @patch("core.download._get_child_pids", return_value=set())
    def test_extract_error_propagated(self, mock_pids):
        ydl = _make_ydl(extract_error=RuntimeError("network error"))
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"
        with pytest.raises(RuntimeError, match="network error"):
            download(ydl, config, cancel, MagicMock())

    @patch("core.download.time.sleep")
    @patch("core.download._kill_new_children")
    @patch("core.download._get_child_pids", return_value=set())
    def test_stall_retry_then_timeout(self, mock_pids, mock_kill, mock_sleep):
        ydl = MagicMock()
        ydl.params = {"progress_hooks": [], "logger": MagicMock()}

        call_count = [0]
        stall_detector_ref = [None]

        original_init = _StallDetector.__init__

        def patched_init(self_sd, *args, **kwargs):
            original_init(self_sd, *args, **kwargs)
            stall_detector_ref[0] = self_sd

        def fake_extract(url):
            call_count[0] += 1
            # Force the stall detector to report stalled
            if stall_detector_ref[0]:
                stall_detector_ref[0]._last_activity = time.monotonic() - STALL_TIMEOUT - 1
            raise TimeoutError("connection timed out")

        ydl.extract_info.side_effect = fake_extract

        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"

        with patch.object(_StallDetector, "__init__", patched_init), pytest.raises(DownloadTimeout):
            download(ydl, config, cancel, MagicMock())

        assert call_count[0] == MAX_RETRIES

    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_hooks_restored_after_success(self, mock_pids, mock_finish):
        original_hook = MagicMock()
        ydl = _make_ydl(extract_result={"_type": "video"})
        ydl.params["progress_hooks"] = [original_hook]
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"
        download(ydl, config, cancel, MagicMock())
        assert ydl.params["progress_hooks"] == [original_hook]


class TestTheWatchdogSeesProgress:
    """download() used to put its hook into ydl.params after YoutubeDL was built, and
    yt-dlp only reads progress_hooks when it is built: the watchdog never saw progress."""

    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_progress_from_a_real_youtubedl_ticks_the_watchdog(self, mock_pids, mock_finish, monkeypatch):
        from yt_dlp import YoutubeDL

        import core.download as download_module

        ticks = []
        monkeypatch.setattr(download_module._StallDetector, "tick", lambda self: ticks.append(1))
        ydl = YoutubeDL({"quiet": True})
        seen_by_progress = []

        def extract_info(url):
            # What YoutubeDL.dl() does: hand its registered hooks to the downloader,
            # which calls them as bytes come in.
            before = len(ticks)
            for hook in ydl._progress_hooks:
                hook({"status": "downloading", "downloaded_bytes": 1})
            seen_by_progress.append(len(ticks) - before)
            return {"_type": "video", "ext": "mp4"}

        monkeypatch.setattr(ydl, "extract_info", extract_info)
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"

        download(ydl, config, cancel, MagicMock())

        assert seen_by_progress == [1]
        assert ydl._progress_hooks == [], "the hook outlived its download"


class TestDownloadTrace:
    """What a slow or failed download leaves in the log: client, format, downloader, speed."""

    def test_the_lines_that_explain_a_download_reach_info_with_urls_masked(self, caplog):
        caplog.set_level(logging.INFO, logger="videodl")
        ui_logger = _YdlUiLogger(MagicMock())

        ui_logger.debug('[debug] Invoking http downloader on "https://rr5.googlevideo.com/videoplayback?ip=1.2.3.4"')
        ui_logger.debug("[download] 12.3% of 474.83MiB")

        assert [r.getMessage() for r in caplog.records if r.levelno == logging.INFO] == [
            'yt-dlp: [debug] Invoking http downloader on "<url>'
        ]

    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_the_speed_is_logged_while_it_downloads(self, mock_pids, mock_finish, caplog):
        from yt_dlp import YoutubeDL

        caplog.set_level(logging.INFO, logger="videodl")
        ydl = YoutubeDL({"quiet": True})

        def extract_info(url):
            for hook in ydl._progress_hooks:
                hook(
                    {
                        "status": "downloading",
                        "downloaded_bytes": 8_400_000,
                        "speed": 100_000,
                        "info_dict": {"format_id": "299"},
                    }
                )
            return {"_type": "video", "ext": "mp4"}

        ydl.extract_info = extract_info  # ty: ignore[invalid-assignment]
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://example.com/video"

        download(ydl, config, cancel, MagicMock())

        assert "download: 8.4 MB at 0.10 MB/s, format 299" in caplog.text


class TestIpv4RetryOnBotCheck:
    BOT = "ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies-from-browser or --cookies"

    def test_force_ipv4_rebuilds_the_network_layer_of_a_real_youtubedl(self):
        """Setting the param alone does nothing: yt-dlp has already built its handlers."""
        from yt_dlp import YoutubeDL

        from core.download import force_ipv4

        ydl = YoutubeDL({"quiet": True})
        assert {h.source_address for h in ydl._request_director.handlers.values()} == {None}

        force_ipv4(ydl)

        assert {h.source_address for h in ydl._request_director.handlers.values()} == {"0.0.0.0"}

    @patch("core.download._finish_download")
    @patch("core.download._get_child_pids", return_value=set())
    def test_a_bot_check_is_retried_once_over_ipv4(self, mock_pids, mock_finish):
        ydl = _make_ydl()
        ydl.params["source_address"] = None
        ydl.extract_info.side_effect = [Exception(self.BOT), {"_type": "video", "ext": "mp4"}]
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://www.youtube.com/watch?v=x"

        download(ydl, config, cancel, MagicMock())

        assert ydl.extract_info.call_count == 2
        assert ydl.params["source_address"] == "0.0.0.0"

    @patch("core.download._get_child_pids", return_value=set())
    def test_only_once_then_the_error_reaches_the_user(self, mock_pids):
        ydl = _make_ydl(extract_error=Exception(self.BOT))
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()
        config.url = "https://www.youtube.com/watch?v=x"

        with pytest.raises(Exception, match="not a bot"):
            download(ydl, config, cancel, MagicMock())
        assert ydl.extract_info.call_count == 2


class TestTheDownloadedFilesAreReported:
    """download() says which files it left, after every post-processing step."""

    def test_audio_only_reports_where_yt_dlp_put_the_extracted_audio(self):
        info = {
            "title": "A song",
            "webpage_url": "https://example.com/watch?v=1",
            "requested_downloads": [{"filepath": "/dl/A song.opus"}],
        }
        files = _finish_download(MagicMock(), info, _make_config(audio_only=True), MagicMock(), MagicMock())

        assert files == [DownloadedFile("/dl/A song.opus", "A song", "https://example.com/watch?v=1")]

    @patch("core.download.post_download", return_value="/dl/clip.mp4")
    def test_a_video_reports_the_path_after_the_remux(self, mock_pd):
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        config = _make_config()

        files = _finish_download(MagicMock(), {"title": "clip", "ext": "webm"}, config, cancel, MagicMock())

        assert files == [DownloadedFile("/dl/clip.mp4", "clip", config.url)]

    @patch("core.download.post_download", side_effect=["/dl/1.mp4", "/dl/2.mp4"])
    def test_a_playlist_reports_each_entry_with_its_own_link(self, mock_pd):
        cancel = MagicMock()
        cancel.is_cancelled.return_value = False
        entries = [
            {"title": "one", "ext": "mp4", "webpage_url": "https://example.com/1"},
            {"title": "two", "ext": "mp4", "webpage_url": "https://example.com/2"},
        ]

        files = _finish_download(
            MagicMock(), {"_type": "playlist", "entries": entries}, _make_config(), cancel, MagicMock()
        )

        assert [(f.path, f.url) for f in files] == [
            ("/dl/1.mp4", "https://example.com/1"),
            ("/dl/2.mp4", "https://example.com/2"),
        ]


# The interleavings the model in verification/download_watchdog found broken, run on
# the real watching loop. The worker here behaves like aria2c without an RPC server:
# silent (nothing ticks the watchdog), deaf to kills on Windows, and stopping only
# when its own attempt's signal is set.
class TestStoppingAnAttempt:
    def _silent_worker(self, stats, on_start=None):
        import threading as _threading

        from core.callbacks import attempt_aborted

        lock = _threading.Lock()

        class Ydl:
            params: dict = {}

            def extract_info(self, url):
                with lock:
                    stats["running"] += 1
                    stats["peak"] = max(stats["peak"], stats["running"])
                    stats["started"] += 1
                try:
                    if on_start:
                        on_start()
                    while not attempt_aborted():
                        time.sleep(0.01)
                    stats["stopped"] += 1
                    time.sleep(0.05)  # winding down takes a moment
                    raise RuntimeError("aria2c killed")
                finally:
                    with lock:
                        stats["running"] -= 1

        return Ydl()

    @pytest.fixture(autouse=True)
    def _fast_watchdog(self, monkeypatch):
        monkeypatch.setattr(download_mod, "WATCH_POLL", 0.01)
        monkeypatch.setattr(download_mod, "CANCEL_JOIN", 1)
        monkeypatch.setattr(download_mod, "BASE_BACKOFF", 0)

    def test_a_stalled_attempt_ends_before_the_next_one_starts(self):
        stats = {"running": 0, "peak": 0, "started": 0, "stopped": 0}
        config = MagicMock(url="https://example.com/f.mp4")
        cancel = MagicMock(is_cancelled=MagicMock(return_value=False))

        with pytest.raises(DownloadTimeout):
            download_mod._extract_with_retries(
                self._silent_worker(stats), config, cancel, _StallDetector(stall_timeout=0)
            )

        assert stats["started"] == download_mod.MAX_RETRIES
        assert stats["stopped"] == download_mod.MAX_RETRIES, "each stalled attempt was told to stop"
        assert stats["peak"] == 1, "two attempts downloaded the same file at once"

    def test_a_cancel_stops_the_running_attempt_not_just_the_wait(self):
        stats = {"running": 0, "peak": 0, "started": 0, "stopped": 0}
        config = MagicMock(url="https://example.com/f.mp4")
        cancelled = {"flag": False}
        cancel = MagicMock(is_cancelled=lambda: cancelled["flag"])

        def user_presses_cancel():
            cancelled["flag"] = True

        with pytest.raises(DownloadCancelled):
            download_mod._extract_with_retries(
                self._silent_worker(stats, on_start=user_presses_cancel),
                config,
                cancel,
                _StallDetector(stall_timeout=600),
            )

        deadline = time.monotonic() + 2
        while stats["running"] and time.monotonic() < deadline:
            time.sleep(0.01)
        assert stats["stopped"] == 1
        assert stats["running"] == 0, "the download kept running after DownloadCancelled"
