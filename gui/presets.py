"""Presets: the format options most downloads want, set in one go.

A preset is only a set of option values. Which one shows is worked out from the
options themselves, so it can never disagree with them: touch one by hand and the
preset becomes "Custom"; set them back and it is the preset again.
"""

from __future__ import annotations

from typing import Any

from gui.config import (
    CK_ACODEC,
    CK_AUDIO_ONLY,
    CK_FRAMERATE,
    CK_NLE_READY,
    CK_ORIGINAL,
    CK_VCODEC,
    CK_VQUALITY,
)
from i18n.lang import GuiField as GF

PRESET_EDITING = "editing"
PRESET_MUSIC = "music"
PRESET_BEST = "best"
PRESET_CUSTOM = "custom"

# Only the options a preset cares about: Music leaves the video options alone,
# since audio only ignores them. Every key must be one VideodlApp._preset_controls
# maps to a control.
PRESETS: dict[str, dict[str, Any]] = {
    # A file any editor opens: NLE Ready remuxes, or re-encodes only when needed,
    # at a resolution editing machines handle well.
    PRESET_EDITING: {
        CK_AUDIO_ONLY: False,
        CK_NLE_READY: True,
        CK_VQUALITY: "1080p",
        CK_FRAMERATE: "60",
        CK_VCODEC: "Auto",
        CK_ACODEC: "Auto",
        CK_ORIGINAL: False,
    },
    # The best audio track as the site serves it: no conversion, no quality loss.
    # Song only is left as it is: cutting the talk out is still music.
    PRESET_MUSIC: {
        CK_AUDIO_ONLY: True,
        CK_ACODEC: "Auto",
        CK_ORIGINAL: False,
    },
    # The highest resolution and frame rate there is, left exactly as downloaded.
    PRESET_BEST: {
        CK_AUDIO_ONLY: False,
        CK_NLE_READY: False,
        CK_VQUALITY: "4320p",
        CK_FRAMERATE: "60",
        CK_VCODEC: "Auto",
        CK_ACODEC: "Auto",
        CK_ORIGINAL: False,
    },
}

PRESET_LABELS = {
    PRESET_EDITING: GF.preset_editing,
    PRESET_MUSIC: GF.preset_music,
    PRESET_BEST: GF.preset_best,
    PRESET_CUSTOM: GF.preset_custom,
}


def matching_preset(options: dict[str, Any]) -> str:
    """The preset these option values amount to, or "custom"."""
    for name, values in PRESETS.items():
        if all(options.get(key) == value for key, value in values.items()):
            return name
    return PRESET_CUSTOM
