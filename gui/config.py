from __future__ import annotations

import os
from os.path import isdir, isfile
from typing import Any

import tomlkit
from tomlkit.exceptions import ParseError

import runtime
from gui.options import ACODECS, BROWSERS, FRAMERATE, QUALITY, VCODECS
from i18n.lang import GuiField as GF
from i18n.lang import get_available_languages_name, get_current_language_name, set_current_language
from i18n.lang import get_text as gt
from utils.sys_utils import get_default_browser, get_default_download_path

_config_filename: str | None = None
USER_OPTIONS = "User options"


def _get_config_filename() -> str:
    global _config_filename
    if _config_filename is None:
        _paths = runtime.get_paths()
        _config_filename = os.path.join(_paths.get_config_dir(), "videodl-config.toml")
    return _config_filename


# Config key constants - used by config.py and app.py
CK_LANGUAGE = "Language"
CK_THEME = "Theme"
CK_DEST_FOLDER = "Destination folder"
CK_PLAYLIST = "Playlist"
CK_INDICES = "Indices"
CK_NLE_READY = "NLE Ready"
CK_ORIGINAL = "Original"
CK_VCODEC = "Video codec"
CK_VQUALITY = "Video quality"
CK_FRAMERATE = "Framerate"
CK_ACODEC = "Audio codec"
CK_AUDIO_ONLY = "Audio only"
CK_SONG_ONLY = "Song only"
CK_SUBTITLES = "Subtitles"
CK_COOKIES = "Cookies"
CK_COOKIES_FILE = "Cookies file"
CK_PROXY = "Proxy"
CK_CHECK_UPDATES = "Check for updates"
CK_SKIPPED_VERSION = "Skipped version"
CK_PRESET = "Preset"
CK_CLIPBOARD_LINK = "Link from clipboard"
CK_LAST_OFFERED_LINK = "Last offered link"


class VideodlConfig:
    def __init__(self, default_dark: bool = True):
        # Only used to seed the theme when no config exists yet; the user's choice
        # is persisted from then on. Stored so _load()'s repair path can reach it too.
        self._default_dark = default_dark
        if isfile(_get_config_filename()):
            self.config = self._load()
        else:
            self.config = self._create_default()

    def update(self, key, value):
        self.config[USER_OPTIONS][key] = value
        self._save()

    def update_many(self, values: dict[str, Any]):
        """Several options, one write."""
        self.config[USER_OPTIONS].update(values)
        self._save()

    def _create_default(self) -> dict[str, Any]:
        detected_browser = get_default_browser()
        config = {
            USER_OPTIONS: {
                CK_LANGUAGE: get_current_language_name(),
                CK_THEME: self._default_dark,
                CK_DEST_FOLDER: get_default_download_path(),
                CK_PLAYLIST: False,
                CK_INDICES: False,
                CK_NLE_READY: True,
                CK_ORIGINAL: False,
                CK_VCODEC: "Auto",
                CK_VQUALITY: "1080p",
                CK_FRAMERATE: "60",
                CK_ACODEC: "Auto",
                CK_AUDIO_ONLY: False,
                CK_SONG_ONLY: False,
                CK_SUBTITLES: False,
                CK_COOKIES: detected_browser or gt(GF.login_from_none),
                CK_COOKIES_FILE: "",
                CK_PROXY: "",
                CK_CHECK_UPDATES: True,
                CK_SKIPPED_VERSION: "",
                CK_PRESET: "editing",
                CK_CLIPBOARD_LINK: True,
                CK_LAST_OFFERED_LINK: "",
            }
        }
        self._save(config)
        return config

    def _save(self, config: dict[str, Any] | None = None):
        # Write aside, then swap in. Opening the real file for writing empties it
        # first, so a dump that failed half way used to leave the user with no
        # settings at all.
        config = config or self.config
        path = _get_config_filename()
        with open(f"{path}.tmp", mode="w", encoding="utf-8") as fp:
            tomlkit.dump(config, fp)
        os.replace(f"{path}.tmp", path)

    def _load(self) -> dict[str, Any]:
        config: dict[str, Any] | None = None
        try:
            with open(_get_config_filename(), encoding="utf-8") as fp:
                config = tomlkit.load(fp)
            if not self._config_is_valid(config):
                config = None
        except ParseError:
            pass
        if not config:
            config = self._create_default()
        return config

    def _config_is_valid(self, config: dict[str, Any]) -> bool:
        try:
            opts = config[USER_OPTIONS]
            if opts[CK_LANGUAGE] not in get_available_languages_name():
                return False
            set_current_language(opts[CK_LANGUAGE])
            browsers = list(BROWSERS)
            browsers[0] = gt(GF.login_from_none)
            self._migrate_original(opts)
            return (
                opts[CK_LANGUAGE] in get_available_languages_name()
                and isinstance(opts[CK_THEME], bool)
                and isdir(opts[CK_DEST_FOLDER])
                and isinstance(opts[CK_PLAYLIST], bool)
                and isinstance(opts[CK_INDICES], bool)
                and isinstance(opts[CK_NLE_READY], bool)
                and isinstance(opts.get(CK_ORIGINAL, False), bool)
                and opts[CK_VCODEC] in VCODECS
                and opts[CK_VQUALITY] in QUALITY
                and opts[CK_FRAMERATE] in FRAMERATE
                and opts[CK_ACODEC] in ACODECS
                and isinstance(opts[CK_AUDIO_ONLY], bool)
                and isinstance(opts[CK_SONG_ONLY], bool)
                and isinstance(opts[CK_SUBTITLES], bool)
                and opts[CK_COOKIES] in browsers
                and isinstance(opts.get(CK_COOKIES_FILE, ""), str)
                and isinstance(opts.get(CK_PROXY, ""), str)
                and isinstance(opts.get(CK_CHECK_UPDATES, True), bool)
                and isinstance(opts.get(CK_SKIPPED_VERSION, ""), str)
                and isinstance(opts.get(CK_PRESET, ""), str)
                and isinstance(opts.get(CK_CLIPBOARD_LINK, True), bool)
                and isinstance(opts.get(CK_LAST_OFFERED_LINK, ""), str)
                and VideodlConfig._logic_is_respected(opts)
            )
        except KeyError:
            return False

    @staticmethod
    def _migrate_original(opts: dict):
        """Migrate old config where 'Original' was a codec dropdown value."""
        if opts.get(CK_VCODEC) == "Original":
            opts[CK_VCODEC] = "Auto"
            opts[CK_ORIGINAL] = True
        if opts.get(CK_ACODEC) == "Original":
            opts[CK_ACODEC] = "Auto"
            opts[CK_ORIGINAL] = True
        if CK_ORIGINAL not in opts:
            opts[CK_ORIGINAL] = False
        # Safari is macOS-only; reset to None on other platforms
        import sys as _sys

        if opts.get(CK_COOKIES) == "Safari" and _sys.platform != "darwin":
            opts[CK_COOKIES] = gt(GF.login_from_none)

    @staticmethod
    def _logic_is_respected(opts: dict):
        if opts[CK_INDICES] and not opts[CK_PLAYLIST]:
            return False
        return not (opts[CK_SONG_ONLY] and not opts[CK_AUDIO_ONLY])
