"""The download history file: newest first, bounded, private, and robust."""

import json
from datetime import datetime

from core.config_types import DownloadedFile
from gui.history import DownloadHistory, without_credentials

OPTIONS = {"Video quality": "1080p", "Audio only": False}


def _file(n, url="https://example.com/v"):
    return DownloadedFile(f"/dl/{n}.mp4", f"Video {n}", url)


class TestRecording:
    def test_newest_first_with_date_options_and_link(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"))

        history.add([_file(1)], OPTIONS, when=datetime(2026, 1, 2, 3, 4, 5))
        history.add([_file(2)], OPTIONS)

        assert [e.title for e in history.entries] == ["Video 2", "Video 1"]
        first = history.entries[1]
        assert (first.date, first.path, first.url, first.options) == (
            "2026-01-02T03:04:05",
            "/dl/1.mp4",
            "https://example.com/v",
            OPTIONS,
        )

    def test_it_survives_a_restart(self, tmp_path):
        path = str(tmp_path / "history.json")
        DownloadHistory(path).add([_file(1)], OPTIONS)

        assert [e.title for e in DownloadHistory(path).entries] == ["Video 1"]

    def test_bounded_the_oldest_go_first(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"), limit=3)

        for n in range(5):
            history.add([_file(n)], OPTIONS)

        assert [e.title for e in history.entries] == ["Video 4", "Video 3", "Video 2"]

    def test_the_same_file_again_moves_up_instead_of_showing_twice(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"))
        history.add([_file(1)], OPTIONS)
        history.add([_file(2)], OPTIONS)

        history.add([_file(1)], OPTIONS)

        assert [e.title for e in history.entries] == ["Video 1", "Video 2"]

    def test_a_playlist_keeps_its_order(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"))

        history.add([_file(1), _file(2), _file(3)], OPTIONS)

        assert [e.title for e in history.entries] == ["Video 3", "Video 2", "Video 1"]

    def test_no_title_falls_back_to_the_file_name(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"))

        history.add([DownloadedFile("/dl/clip.mp4")], OPTIONS)

        assert history.entries[0].title == "clip.mp4"

    def test_clear(self, tmp_path):
        path = str(tmp_path / "history.json")
        history = DownloadHistory(path)
        history.add([_file(1)], OPTIONS)

        history.clear()

        assert DownloadHistory(path).entries == []


class TestPrivacy:
    def test_credentials_in_a_link_are_not_kept(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "history.json"))

        history.add([_file(1, "https://me:secret@example.com/v?x=1")], OPTIONS)

        assert history.entries[0].url == "https://example.com/v?x=1"
        assert "secret" not in (tmp_path / "history.json").read_text(encoding="utf-8")

    def test_a_plain_link_is_untouched(self):
        assert without_credentials("https://www.youtube.com/watch?v=a@b") == "https://www.youtube.com/watch?v=a@b"


class TestRobustness:
    def test_a_damaged_file_starts_a_new_history(self, tmp_path):
        path = tmp_path / "history.json"
        path.write_text("{not json", encoding="utf-8")

        history = DownloadHistory(str(path))
        history.add([_file(1)], OPTIONS)

        assert [e["title"] for e in json.loads(path.read_text(encoding="utf-8"))] == ["Video 1"]

    def test_odd_entries_are_skipped(self, tmp_path):
        path = tmp_path / "history.json"
        path.write_text(json.dumps(["junk", {"title": "Kept", "path": "/dl/k.mp4"}]), encoding="utf-8")

        assert [e.title for e in DownloadHistory(str(path)).entries] == ["Kept"]

    def test_an_unwritable_place_does_not_raise(self, tmp_path):
        history = DownloadHistory(str(tmp_path / "missing" / "history.json"))

        history.add([_file(1)], OPTIONS)

        assert len(history.entries) == 1
