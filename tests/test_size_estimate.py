"""The preview's size estimate goes through yt-dlp's own format selection, offline."""

from core.size_estimate import SizeEstimate, estimate_size, format_size
from core.ydl_opts import build_av_opts, build_original_opts

MB = 1_000_000


def _video(format_id, height, vcodec, size=None, approx=None, fps=30):
    return {
        "format_id": format_id,
        "ext": "mp4" if vcodec.startswith("avc1") else "webm",
        "height": height,
        "width": height * 16 // 9,
        "fps": fps,
        "vcodec": vcodec,
        "acodec": "none",
        "protocol": "https",
        "url": f"https://example.com/{format_id}",
        "filesize": size,
        "filesize_approx": approx,
    }


def _audio(format_id, acodec, abr, size=None, approx=None):
    return {
        "format_id": format_id,
        "ext": "m4a" if acodec.startswith("mp4a") else "webm",
        "vcodec": "none",
        "acodec": acodec,
        "abr": abr,
        "protocol": "https",
        "url": f"https://example.com/{format_id}",
        "filesize": size,
        "filesize_approx": approx,
    }


INFO: dict = {
    "duration": 100,
    "formats": [
        _audio("140", "mp4a.40.2", 128, size=2 * MB),
        _audio("251", "opus", 160, approx=3 * MB),
        _video("136", 720, "avc1.4d401f", size=20 * MB),
        _video("247", 720, "vp9", size=15 * MB),
        _video("137", 1080, "avc1.640028", size=50 * MB),
        _video("248", 1080, "vp9", size=40 * MB),
    ],
}


def _av(quality="1080p", audio_only=False):
    return build_av_opts(audio_only=audio_only, acodec="Auto", quality=quality, framerate="60")


class TestTheSelectedFormatsAreWhatIsCounted:
    def test_nle_friendly_1080p_with_aac(self):
        assert estimate_size(INFO, _av("1080p")) == SizeEstimate(52 * MB, approximate=False)

    def test_a_lower_quality_is_smaller(self):
        assert estimate_size(INFO, _av("720p")) == SizeEstimate(22 * MB, approximate=False)

    def test_audio_only_takes_the_best_audio_and_says_it_is_approximate(self):
        assert estimate_size(INFO, _av(audio_only=True)) == SizeEstimate(3 * MB, approximate=True)

    def test_original_counts_the_streams_picked_by_hand(self):
        opts = build_original_opts(video_id="248", audio_id="140", audio_only=False)

        assert estimate_size(INFO, opts) == SizeEstimate(42 * MB, approximate=False)


class TestWhenItCannotTell:
    def test_a_part_without_any_size_hides_it(self):
        info = {"formats": [_video("137", 1080, "avc1.640028"), _audio("140", "mp4a.40.2", 128, size=2 * MB)]}

        assert estimate_size(info, _av()) is None

    def test_no_formats(self):
        assert estimate_size({"title": "x"}, _av()) is None

    def test_a_format_that_does_not_exist(self):
        assert estimate_size(INFO, build_original_opts(video_id="999", audio_id=None, audio_only=False)) is None


class TestScaling:
    def test_a_cut_range_keeps_its_share_and_becomes_approximate(self):
        assert estimate_size(INFO, _av("720p"), fraction=0.5) == SizeEstimate(11 * MB, approximate=True)

    def test_a_file_that_gets_re_encoded_is_approximate(self):
        assert estimate_size(INFO, _av("720p"), converted=True) == SizeEstimate(22 * MB, approximate=True)

    def test_the_preview_keeps_its_formats_untouched(self):
        before = [dict(f) for f in INFO["formats"]]
        estimate_size(INFO, _av())

        assert INFO["formats"] == before


class TestFormatSize:
    def test_units(self):
        assert format_size(SizeEstimate(850_000, False)) == "850 KB"
        assert format_size(SizeEstimate(5_400_000, False)) == "5.4 MB"
        assert format_size(SizeEstimate(52_000_000, True)) == "~52 MB"
        assert format_size(SizeEstimate(1_400_000_000, False)) == "1.4 GB"
