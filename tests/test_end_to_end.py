"""A real download, over real HTTP, through the real yt-dlp.

Everything else in this suite mocks the network. This does not, which is the point:
it is what gives an unattended yt-dlp bump the right to merge. It proves the version
Renovate proposes can still fetch a file, still run its ffmpeg postprocessor, and
still drive both progress bars through our two runtime patches.

The file comes from a server on localhost, which makes the clip itself. It used to come
from blender.org, which cost seven weeks of red CI when a file moved, then false "yt-dlp
breaks video-dl" alarms when Cloudflare began answering CI runners with a 403.

Marked `network`, so it is excluded from the default run (see pyproject.toml) and
runs in the `download` CI job and the daily canary.
"""

import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock

import pytest

for _name in [
    name for name, mod in list(sys.modules.items()) if name.startswith("yt_dlp") and isinstance(mod, MagicMock)
]:
    del sys.modules[_name]

from yt_dlp import YoutubeDL  # noqa: E402

from core import aria2c_progress, ytdlp_patch  # noqa: E402

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not on PATH"),
]


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    """The URL of a one-minute clip on localhost. Not YouTube: it blocks datacenter IPs."""
    root = tmp_path_factory.mktemp("media")
    subprocess.run(
        [
            str(shutil.which("ffmpeg")), "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=60:size=320x240:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=60",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(root / "sample.mp4"),
        ],
        check=True,
    )  # fmt: skip
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/sample.mp4"
    server.shutdown()
    server.server_close()


@pytest.fixture
def hooks():
    return {"download": [], "postprocess": []}


@pytest.fixture
def ydl_opts(tmp_path, hooks):
    ytdlp_patch.install()
    aria2c_progress.install()
    return {
        "quiet": True,
        "noprogress": True,
        "outtmpl": str(tmp_path / "%(title).40s.%(ext)s"),
        "progress_hooks": [hooks["download"].append],
        "postprocessor_hooks": [hooks["postprocess"].append],
    }


class TestRealDownload:
    def test_downloads_a_file_and_reports_progress(self, ydl_opts, hooks, tmp_path, sample):
        with YoutubeDL(ydl_opts) as ydl:
            assert ydl.download([sample]) == 0

        assert list(tmp_path.iterdir()), "nothing was downloaded"
        assert any(h["status"] == "finished" for h in hooks["download"])

    def test_the_ffmpeg_postprocessor_reports_progress(self, ydl_opts, hooks, tmp_path, sample):
        """Extracting audio makes yt-dlp run ffmpeg itself, which is what we patch."""
        ydl_opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]

        with YoutubeDL(ydl_opts) as ydl:
            assert ydl.download([sample]) == 0

        assert list(tmp_path.glob("*.mp3")), "ffmpeg did not produce the audio file"

        processing = [h for h in hooks["postprocess"] if h.get("processed_bytes", 0) > 0]
        assert processing, "yt-dlp ran ffmpeg but the progress patch reported nothing"
        assert processing[-1]["total_bytes"] > 0
