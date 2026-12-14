"""Which preset a set of options amounts to."""

import sys

import pytest

# Other test modules swap gui.config for a MagicMock; the keys must be the real ones.
for _name in ("gui.config", "gui.presets"):
    sys.modules.pop(_name, None)

from gui.config import (  # noqa: E402
    CK_ACODEC,
    CK_AUDIO_ONLY,
    CK_FRAMERATE,
    CK_NLE_READY,
    CK_ORIGINAL,
    CK_SONG_ONLY,
    CK_VCODEC,
    CK_VQUALITY,
)
from gui.presets import PRESET_LABELS, PRESETS, matching_preset  # noqa: E402

DEFAULTS = {
    CK_AUDIO_ONLY: False,
    CK_SONG_ONLY: False,
    CK_NLE_READY: True,
    CK_VQUALITY: "1080p",
    CK_FRAMERATE: "60",
    CK_VCODEC: "Auto",
    CK_ACODEC: "Auto",
    CK_ORIGINAL: False,
}


def test_a_fresh_install_is_set_for_editing():
    assert matching_preset(DEFAULTS) == "editing"


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_applying_a_preset_gives_that_preset(name):
    assert matching_preset({**DEFAULTS, **PRESETS[name]}) == name


def test_one_option_changed_by_hand_is_custom():
    assert matching_preset({**DEFAULTS, CK_VQUALITY: "720p"}) == "custom"
    assert matching_preset({**DEFAULTS, CK_VCODEC: "x265"}) == "custom"


def test_music_ignores_the_video_options_and_song_only():
    music = {**DEFAULTS, **PRESETS["music"]}

    assert matching_preset({**music, CK_VQUALITY: "480p", CK_NLE_READY: False}) == "music"
    assert matching_preset({**music, CK_SONG_ONLY: True}) == "music"
    assert matching_preset({**music, CK_ACODEC: "MP3"}) == "custom"


def test_best_quality_leaves_the_file_as_downloaded():
    assert PRESETS["best"][CK_NLE_READY] is False
    assert PRESETS["best"][CK_VQUALITY] == "4320p"


def test_every_preset_and_custom_has_a_label():
    assert set(PRESET_LABELS) == {*PRESETS, "custom"}
