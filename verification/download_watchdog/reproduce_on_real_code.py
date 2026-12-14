"""Run the four interleavings the model found on the real code, with real processes.

    .venv/Scripts/python verification/download_watchdog/reproduce_on_real_code.py   (Windows)
    .venv/bin/python verification/download_watchdog/reproduce_on_real_code.py       (macOS, Linux)

A fake extract_info hands a real child process to the real
core.aria2c_progress._download_with_progress with no RPC server, which is the
path all four findings went through: the child stands in for aria2c, writing a
file while "healthy" and writing nothing while "wedged". The watching loop is the
real core.download._extract_with_retries, sped up. Takes about 15 seconds.
Every line should end in "ok"; before the fix, the first three did not.
"""

import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import contextlib

from yt_dlp.utils import traverse_obj  # noqa: E402

import core.download as d  # noqa: E402
from core.aria2c_progress import _download_with_progress  # noqa: E402
from core.config_types import DownloadConfig  # noqa: E402
from core.exceptions import DownloadCancelled, DownloadTimeout  # noqa: E402

d.WATCH_POLL = 0.2
d.CANCEL_JOIN = 5
d.BASE_BACKOFF = 0

HEALTHY = "import sys, time\nfor _ in range(15):\n    open(sys.argv[1], 'ab').write(b'x' * 1000)\n    time.sleep(0.3)\n"
WEDGED = "import time\ntime.sleep(60)\n"


class Fake:
    """A YoutubeDL whose extract_info runs one stand-in aria2c through the real wait loop."""

    def __init__(self, script, workdir, stall, on_start=None):
        self.params = {}
        self.script, self.workdir, self.stall, self.on_start = script, workdir, stall, on_start
        self.children = []
        self.running = 0
        self.peak = 0
        self.lock = threading.Lock()

    def extract_info(self, url):
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            part = Path(self.workdir) / f"video{len(self.children)}.part"
            downloader = SimpleNamespace(
                _hook_progress=lambda status, info: self.stall.tick(),  # what download() registers
                to_screen=lambda *a: None,
                write_debug=lambda *a: None,
            )

            def popen(cmd, **kw):
                p = subprocess.Popen([sys.executable, "-c", self.script, str(part)], **kw)
                self.children.append(p)
                if self.on_start:
                    self.on_start()
                return p

            info = {"_filename": "video.mp4", "__videodl_tmpfilename": str(part)}
            _, _, code = _download_with_progress(downloader, ["aria2c"], info, popen, traverse_obj)
            if code:
                raise RuntimeError(f"aria2c exited {code}")
            return {"ok": True}
        finally:
            with self.lock:
                self.running -= 1

    def alive(self):
        return sum(p.poll() is None for p in self.children)


class Token:
    def __init__(self):
        self.flag = False

    def is_cancelled(self):
        return self.flag


def settle(fake):
    deadline = time.monotonic() + 3
    while fake.alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    return fake.alive()


cfg = DownloadConfig(url="https://example.invalid/file.mp4", audio_only=False, target_vcodec="Best")
print("pgrep finds children:", bool(d._get_child_pids()) or "no (set(), as on Windows)")

with tempfile.TemporaryDirectory() as tmp:
    # 1. A wedged aria2c: the watchdog stops it and never overlaps the next attempt.
    stall = d._StallDetector(stall_timeout=1)
    fake = Fake(WEDGED, tmp, stall)
    with contextlib.suppress(DownloadTimeout):
        d._extract_with_retries(cast(Any, fake), cfg, Token(), stall)
    left = settle(fake)
    print(
        f"1. wedged, stalled: attempts {len(fake.children)}, at once {fake.peak}, still running {left}",
        "ok" if fake.peak == 1 and left == 0 else "BUG",
    )

    # 2 and 3. A cancel stops the download itself, not only the wait.
    tok = Token()
    stall = d._StallDetector(stall_timeout=600)
    fake = Fake(HEALTHY, tmp, stall, on_start=lambda: threading.Timer(0.5, lambda: setattr(tok, "flag", True)).start())
    with contextlib.suppress(DownloadCancelled):
        d._extract_with_retries(cast(Any, fake), cfg, tok, stall)
    left = settle(fake)
    print(f"2. cancelled mid-download: still running {left}", "ok" if left == 0 else "BUG")

    # 4. A healthy download writing its file is never taken for a hung one.
    stall = d._StallDetector(stall_timeout=1)
    fake = Fake(HEALTHY, tmp, stall)
    try:
        d._extract_with_retries(cast(Any, fake), cfg, Token(), stall)
        verdict = "finished"
    except DownloadTimeout:
        verdict = "killed as hung"
    print(
        f"4. healthy, 4.5 s with a 1 s stall timeout: {verdict}, attempts {len(fake.children)}",
        "ok" if verdict == "finished" and len(fake.children) == 1 else "BUG",
    )
