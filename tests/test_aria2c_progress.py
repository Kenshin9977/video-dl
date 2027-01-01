import inspect
import os
import shutil
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

# tests/test_download.py leaves MagicMocks in place of the yt_dlp package tree.
# This module has to see the real thing: it exists to check our assumptions
# against the yt-dlp that is actually installed.
for _name in [
    name for name, mod in list(sys.modules.items()) if name.startswith("yt_dlp") and isinstance(mod, MagicMock)
]:
    del sys.modules[_name]

from yt_dlp.downloader.external import Aria2cFD, ExternalFD  # noqa: E402

from core import aria2c_progress  # noqa: E402
from core.aria2c_progress import _download_with_progress  # noqa: E402


def _fake_process(poll_sequence, returncode=0):
    """A Popen whose poll() follows a script, then keeps repeating its last answer.

    A process that has exited stays exited, one that is still running stays
    running. Handing poll() a fixed list instead makes the test encode exactly how
    many times the downloader happens to call it, and it breaks the day it calls
    it once more.
    """
    answers = iter(poll_sequence)
    last = None

    def poll():
        nonlocal last
        last = next(answers, last)
        return last

    process = MagicMock()
    process.__enter__ = MagicMock(return_value=process)
    process.__exit__ = MagicMock(return_value=False)
    process.poll = MagicMock(side_effect=poll)
    process.returncode = returncode
    process.wait = MagicMock(return_value=returncode)
    process.communicate = MagicMock(return_value=("", ""))
    return process


def _popen_returning(process):
    return MagicMock(return_value=process)


def _downloader():
    downloader = MagicMock()
    downloader.params = {}
    return downloader


def _active(completed, total, speed=50_000):
    return [{"completedLength": str(completed), "totalLength": str(total), "downloadSpeed": str(speed)}]


def _done(total):
    return [{"totalLength": str(total), "completedLength": str(total)}]


class TestSeams:
    """Guard the yt-dlp internals core/aria2c_progress.py reaches into."""

    def test_aria2c_still_exposes_the_methods_we_wrap(self):
        for seam in ("_call_downloader", "_call_process", "_make_cmd", "_hook_progress"):
            assert hasattr(Aria2cFD, seam), f"Aria2cFD.{seam} is gone"

    def test_call_process_still_has_the_signature_we_replace(self):
        params = inspect.signature(ExternalFD._call_process).parameters
        assert list(params) == ["self", "cmd", "info_dict"]

    def test_the_utils_we_borrow_are_still_there(self):
        from yt_dlp.networking import Request  # noqa: F401
        from yt_dlp.utils import Popen, find_available_port, traverse_obj  # noqa: F401


class TestInstall:
    def test_is_idempotent(self):
        assert aria2c_progress.install()
        patched = Aria2cFD._call_process
        assert aria2c_progress.install()
        assert Aria2cFD._call_process is patched

    def test_allocates_an_rpc_endpoint_and_passes_it_to_aria2c(self):
        from yt_dlp.utils import find_available_port

        downloader = _downloader()
        info_dict = {"url": "https://example.com/video.mp4"}

        rpc = aria2c_progress.allocate_rpc(downloader, info_dict, find_available_port)

        assert rpc and rpc["port"] and rpc["secret"]
        assert info_dict["__rpc"] is rpc

        flags = aria2c_progress.rpc_flags(info_dict)
        assert flags == ["--enable-rpc", f"--rpc-listen-port={rpc['port']}", f"--rpc-secret={rpc['secret']}"]

    def test_respects_the_compat_opt_that_turns_progress_off(self):
        from yt_dlp.utils import find_available_port

        downloader = _downloader()
        downloader.params = {"compat_opts": {"no-external-downloader-progress"}}
        info_dict = {"url": "https://example.com/video.mp4"}

        assert aria2c_progress.allocate_rpc(downloader, info_dict, find_available_port) is None
        assert "__rpc" not in info_dict
        assert aria2c_progress.rpc_flags(info_dict) == []

    def test_no_free_port_costs_the_bar_not_the_download(self):
        downloader = _downloader()
        info_dict = {"url": "https://example.com/video.mp4"}

        assert aria2c_progress.allocate_rpc(downloader, info_dict, lambda: None) is None
        assert "__rpc" not in info_dict


class TestProgressReporting:
    def setup_method(self):
        from yt_dlp.utils import traverse_obj

        self.traverse_obj = traverse_obj
        self.info_dict = {"_filename": "video.mp4", "__rpc": {"port": 6800, "secret": "s3cret"}}

    def _run(self, downloader, process, rpc):
        with patch.object(aria2c_progress, "rpc_call", side_effect=rpc):
            return _download_with_progress(
                downloader, ["aria2c"], self.info_dict, _popen_returning(process), self.traverse_obj
            )

    def test_reports_progress_while_aria2c_downloads(self):
        downloader = _downloader()
        reports = []
        downloader._hook_progress.side_effect = lambda status, info: reports.append(dict(status))

        answers = [
            None,  # getVersion, the readiness check
            _active(100_000, 1_000_000),
            [],
            _active(500_000, 1_000_000),
            [],
            [],  # nothing active,
            _done(1_000_000),  # and one finished: the download is over
            None,  # shutdown
        ]
        _, _, returncode = self._run(downloader, _fake_process([None, None, None]), answers)

        assert returncode == 0
        progressed = [r for r in reports if r["downloaded_bytes"] > 0]
        assert [r["downloaded_bytes"] for r in progressed] == [100_000, 500_000, 1_000_000]
        assert progressed[0]["total_bytes"] == 1_000_000
        assert progressed[0]["speed"] == 50_000
        assert progressed[0]["eta"] == pytest.approx((1_000_000 - 100_000) / 50_000)
        assert progressed[0]["status"] == "downloading"

    def test_downloads_anyway_when_the_rpc_server_never_answers(self):
        downloader = _downloader()
        rpc = [ConnectionError("refused")] * aria2c_progress._RPC_STARTUP_ATTEMPTS

        # Running through every readiness check, then exiting.
        process = _fake_process([None] * aria2c_progress._RPC_STARTUP_ATTEMPTS + [0])
        with patch("time.sleep"):
            _, _, returncode = self._run(downloader, process, rpc)

        assert returncode == 0
        downloader._hook_progress.assert_not_called()
        assert any("without progress" in str(c) for c in downloader.to_screen.call_args_list)

    def test_surfaces_an_aria2c_that_dies_on_startup(self):
        downloader = _downloader()
        _, _, returncode = self._run(downloader, _fake_process([1], returncode=1), [ConnectionError("refused")])

        assert returncode == 1
        downloader._hook_progress.assert_not_called()

    def test_lets_the_download_finish_when_the_rpc_dies_mid_way(self):
        downloader = _downloader()
        reports = []
        downloader._hook_progress.side_effect = lambda status, info: reports.append(dict(status))

        answers = [None, ConnectionError("gone")]
        with patch("time.sleep"):
            _, _, returncode = self._run(downloader, _fake_process([None, None, None, 0]), answers)

        assert returncode == 0
        assert len(reports) == 1, "only the initial report: no file to watch here, and no crash"
        assert any("connection lost" in str(c) for c in downloader.to_screen.call_args_list)

    def test_gives_no_eta_when_the_size_is_unknown(self):
        downloader = _downloader()
        reports = []
        downloader._hook_progress.side_effect = lambda status, info: reports.append(dict(status))

        answers = [
            None,
            [{"completedLength": "100", "totalLength": "0", "downloadSpeed": "0"}],
            [],
            [],
            _done(100),
            None,
        ]
        self._run(downloader, _fake_process([None, None]), answers)

        assert reports[1]["eta"] is None
        assert reports[1]["total_bytes"] is None
        assert reports[1]["speed"] is None

    def test_shuts_down_an_aria2c_that_reports_nothing_at_all(self):
        """Without this the download hangs until the user kills the app."""
        downloader = _downloader()
        clock = iter([0, 0, 1, _IDLE := aria2c_progress._IDLE_TIMEOUT + 2])

        answers = [None, [], [], [], [], [], [], None]
        process = _fake_process([None, None, None])

        with patch("time.sleep"), patch("time.time", side_effect=lambda: next(clock, 100)):
            _, _, returncode = self._run(downloader, process, answers)

        assert returncode == 0
        process.wait.assert_called()
        assert any("no download at all" in str(c) for c in downloader.to_screen.call_args_list)


class TestWithoutRpc:
    """aria2c with no RPC server to ask: watched through its file, and stoppable.

    It used to be waited on blind, with process.communicate(): no hook ran, so a
    cancel never reached it and the stall watchdog took a healthy download for a hung
    one. verification/download_watchdog has the model that found it.
    """

    def setup_method(self):
        from yt_dlp.utils import traverse_obj

        self.traverse_obj = traverse_obj

    def _run(self, downloader, process, info_dict, sleep, abort=None):
        import contextvars

        from core.callbacks import attempt_abort

        ctx = contextvars.copy_context()
        if abort is not None:
            ctx.run(attempt_abort.set, abort)
        with patch("time.sleep", side_effect=sleep):
            return ctx.run(
                _download_with_progress, downloader, ["aria2c"], info_dict, _popen_returning(process), self.traverse_obj
            )

    def test_reports_every_write_and_nothing_once_the_file_stops_changing(self, tmp_path):
        part = tmp_path / "video.mp4.part"
        info_dict = {"_filename": "video.mp4", "__videodl_tmpfilename": str(part)}
        downloader = _downloader()
        reports = []
        downloader._hook_progress.side_effect = lambda status, info: reports.append(status["downloaded_bytes"])

        # aria2c's 16 connections write at spread offsets: the second write lands
        # inside the file, so only the modification time says it moved.
        def write_at_end(n):
            with open(part, "ab") as f:
                f.write(b"x" * n)

        def write_inside():
            with open(part, "r+b") as f:
                f.write(b"y")
            st = os.stat(part)
            os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

        steps = iter([lambda: write_at_end(1000), write_inside, None, None, None])

        def sleep(_):
            step = next(steps, None)
            if step:
                step()

        _, _, returncode = self._run(downloader, _fake_process([None] * 6 + [0]), info_dict, sleep)

        assert returncode == 0
        assert reports == [1000, 1000], "one report per write, none while the file sits still"

    def test_a_stopped_attempt_kills_aria2c(self, tmp_path):
        abort = threading.Event()
        process = _fake_process([None])
        info_dict = {"_filename": "video.mp4", "__videodl_tmpfilename": str(tmp_path / "video.mp4.part")}

        with pytest.raises(aria2c_progress.DownloadCancelled):
            self._run(_downloader(), process, info_dict, sleep=lambda _: abort.set(), abort=abort)

        process.kill.assert_called_once()

    def test_an_attempt_stopped_before_aria2c_starts_never_starts_it(self):
        abort = threading.Event()
        abort.set()
        popen = MagicMock()

        import contextvars

        from core.callbacks import attempt_abort

        ctx = contextvars.copy_context()
        ctx.run(attempt_abort.set, abort)
        with pytest.raises(aria2c_progress.DownloadCancelled):
            ctx.run(_download_with_progress, _downloader(), ["aria2c"], {}, popen, self.traverse_obj)
        popen.assert_not_called()


@pytest.mark.skipif(not shutil.which("aria2c"), reason="aria2c not on PATH")
@pytest.mark.skipif(os.name != "posix", reason="Windows still stops aria2c over RPC, 4 s and all")
class TestAgainstRealAria2c:
    def test_a_finished_download_does_not_wait_4_seconds_for_aria2c(self, tmp_path):
        """Told to stop over RPC, aria2c took a flat 4 s to exit after every file."""
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        from yt_dlp import YoutubeDL

        served = tmp_path / "served"
        served.mkdir()
        payload = os.urandom(4_000_000)
        (served / "clip.mp4").write_bytes(payload)

        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(served)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            aria2c_progress.install()
            # Timed from aria2c's first progress report to the end: before it, yt-dlp
            # is loading its extractors, which on a fresh CI runner takes 8 s.
            reports = []
            opts = {
                "quiet": True,
                "outtmpl": str(tmp_path / "out.%(ext)s"),
                "external_downloader": {"http": shutil.which("aria2c")},
                "progress_hooks": [lambda d: reports.append((time.monotonic(), d["status"]))],
            }
            with YoutubeDL(opts) as ydl:
                assert ydl.download([f"http://127.0.0.1:{httpd.server_address[1]}/clip.mp4"]) == 0
        finally:
            httpd.shutdown()

        assert (tmp_path / "out.mp4").read_bytes() == payload
        took = reports[-1][0] - reports[0][0]
        timeline = [(round(t - reports[0][0], 2), status) for t, status in reports]
        assert reports[-1][1] == "finished"
        assert took < 3, f"aria2c took {took:.1f} s to hand back a 4 MB local file: {timeline}"
