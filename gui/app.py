from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import flet as ft
from flet import (
    Button,
    Checkbox,
    Clipboard,
    Colors,
    Column,
    Dropdown,
    ExpansionTile,
    FilePicker,
    FontWeight,
    Icon,
    Icons,
    MainAxisAlignment,
    PopupMenuButton,
    PopupMenuItem,
    ProgressBar,
    Row,
    Switch,
    Text,
    TextAlign,
    TextField,
    TextStyle,
    ThemeMode,
    dropdown,
)
from yt_dlp.utils import DownloadCancelled as YtdlpDownloadCancelled

import runtime

# Imported as a module, not `from sys_vars import FF_PATH, ...`: init_paths()
# reassigns these globals at startup, and a bare import would freeze the empty
# pre-init values into this module if gui.app is ever imported before init_paths
# runs (the macOS bundle patch does exactly that).
import sys_vars
from core.config_types import DownloadedFile
from core.download import create_ydl, download
from core.error_report import ErrorReport, build_error_report
from core.progress import compute_progress, parse_quantity, parse_speed, timecodes_are_valid
from core.size_estimate import estimate_size, format_size
from core.update_check import LATEST_APK_URL, newer_release
from core.ydl_opts import (
    build_av_opts,
    build_browser_opts,
    build_ffmpeg_opts,
    build_file_opts,
    build_original_opts,
    build_sponsor_block_opts,
    build_subtitles_opts,
    determine_encode_state,
    filter_formats,
    get_effective_vcodec,
)
from gui.config import (
    CK_ACODEC,
    CK_AUDIO_ONLY,
    CK_CHECK_UPDATES,
    CK_CLIPBOARD_LINK,
    CK_COOKIES,
    CK_COOKIES_FILE,
    CK_DEST_FOLDER,
    CK_FRAMERATE,
    CK_INDICES,
    CK_LANGUAGE,
    CK_LAST_OFFERED_LINK,
    CK_NLE_READY,
    CK_ORIGINAL,
    CK_PLAYLIST,
    CK_PRESET,
    CK_PROXY,
    CK_SKIPPED_VERSION,
    CK_SONG_ONLY,
    CK_SUBTITLES,
    CK_THEME,
    CK_VCODEC,
    CK_VQUALITY,
    USER_OPTIONS,
    VideodlConfig,
)
from gui.download_queue import DONE, DOWNLOADING, ERROR, WAITING, DownloadQueue, QueueItem
from gui.history import DownloadHistory, HistoryEntry, history_file
from gui.options import ACODECS, BROWSERS, FRAMERATE, QUALITY, VCODECS
from gui.presets import PRESET_CUSTOM, PRESET_LABELS, PRESETS, matching_preset
from i18n.lang import GuiField as GF
from i18n.lang import (
    get_available_languages_name,
    get_current_language_name,
    set_current_language,
)
from i18n.lang import get_text as gt
from utils.notify import notify
from utils.parse_util import link_from_clipboard, simple_traverse, validate_url
from utils.sponsor_block_dict import CATEGORIES
from utils.sys_utils import APP_VERSION, PLATFORM, get_default_download_path
from videodl_logger import get_log_dir

if TYPE_CHECKING:
    from flet import Page
    from yt_dlp import YoutubeDL


logger = logging.getLogger("videodl")

# Seconds the link has to stay unchanged before its preview is fetched.
PREVIEW_DELAY = 0.6


def _aria2c_would_be_throttled(url: str | None) -> bool:
    """True for hosts that throttle aria2c's connections far below the native
    downloader. Measured on a YouTube short: ~100 KB/s via aria2c vs ~27 MB/s
    native, because Google throttles aria2c's request pattern. yt-dlp's own
    downloader handles these; aria2c only wins on plain direct HTTP. Extend the
    tuple as other sites turn up.
    """
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host.endswith(("youtube.com", "youtu.be", "googlevideo.com"))


def _format_duration(duration) -> str:
    minutes, seconds = divmod(int(duration), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def _system_is_dark(page: ft.Page) -> bool:
    """OS dark mode via Flet's own brightness.

    Replaces the unmaintained darkdetect, which parsed platform.mac_ver() at import
    and crashed on the empty string Python 3.14 hands it on macOS 26. Flet already
    knows the OS brightness, so ask it instead of shipping a dependency for it.
    """
    return page.platform_brightness == ft.Brightness.DARK


DISABLED_COLOR = Colors.ON_INVERSE_SURFACE


# ---------------------------------------------------------------------------
# Protocol adapters - bridge gui widgets to core/ callback protocols
# ---------------------------------------------------------------------------
class _AppCancelToken:
    """Wraps a threading.Event as a CancelToken for core/ functions."""

    def __init__(self, event: threading.Event):
        self._event = event

    def is_cancelled(self) -> bool:
        return self._event.is_set()


class _AppProgressCallback:
    """Routes progress updates from core/ to the GUI progress bars."""

    def __init__(self, app):
        self._app = app

    def on_download_progress(self, status: dict) -> None:
        self._app._update_download_bar(status)

    def on_process_progress(self, status: dict) -> None:
        self._app._update_process_bar(status)


class _AppStatusCallback:
    """Routes status messages from core/ to the GUI status text."""

    def __init__(self, app):
        self._app = app

    def on_status(self, message: str) -> None:
        self._app.download_status_text.value = message
        self._app.download_status_text.visible = True
        self._app._mark_ui_dirty()


# Plain "yellow" cannot be read on a white window, nor "red" comfortably on a black one.
_STATUS_COLORS_LIGHT = {"yellow": "#7A4B00", "red": "#B3261E", "green": "#1B6E20"}
_STATUS_COLORS_DARK = {"yellow": "#FFD54F", "red": "#FF8A80", "green": "#81C784"}


def _open_ydl(ydl_opts: dict, status_cb) -> tuple[YoutubeDL, Exception | None]:
    """Build the YoutubeDL, without cookies when they cannot be read.

    The default browser is picked for the user on first start, and on Windows most
    lock or encrypt their cookies: public videos must not fail over a login they do
    not need. The error comes back too, for the videos that do.
    """
    try:
        ydl = create_ydl(ydl_opts, status_cb, sys_vars.FF_PATH)
        _ = ydl.cookiejar  # read on first use, which would otherwise be mid-download
        return ydl, None
    except Exception as e:
        public_opts = {k: v for k, v in ydl_opts.items() if k not in ("cookiesfrombrowser", "cookiefile")}
        if len(public_opts) == len(ydl_opts):
            raise
        logger.warning("Cookies could not be read, going on without them: %s", e)
        return create_ydl(public_opts, status_cb, sys_vars.FF_PATH), e


class VideodlApp:
    def __init__(self, page: Page, *, mobile: bool = False):
        is_dark = _system_is_dark(page)
        self.page = page
        self._mobile = mobile
        self.page.title = "Video-dl"
        _violet = "#7C3AED"
        self.page.theme = ft.Theme(
            color_scheme_seed=_violet,
            color_scheme=ft.ColorScheme(primary=_violet),
        )
        self.page.dark_theme = ft.Theme(
            color_scheme_seed=_violet,
            color_scheme=ft.ColorScheme(
                primary="#A78BFA",
                on_primary="#1A0536",
                primary_container="#3B1A6E",
                surface="#0C0C0C",
                surface_dim="#080808",
                surface_bright="#181818",
                surface_container="#111111",
                surface_container_low="#0E0E0E",
                surface_container_lowest="#060606",
                surface_container_high="#1A1A1A",
                surface_container_highest="#222222",
            ),
        )
        self.page.theme_mode = ThemeMode.DARK if is_dark else ThemeMode.LIGHT
        self._height_collapsed = 518
        self._height_advanced = 470
        self._height_download = 120
        self._height_preview = 78
        self._height_error = 110
        if not self._mobile:
            self.page.window.height = self._height_collapsed
            self.page.window.min_height = self._height_collapsed
            window_width = int(gt(GF.width))  # gt returns int for GF.width
            self.page.window.width = window_width
            self.page.window.min_width = window_width
        self.download_disabled_reason = None
        self.default_indices_value = "1,2,4-10,12"
        self.file_picker = FilePicker()
        self.page.services.append(self.file_picker)
        self.media_link = TextField(
            key="media_link",
            label=gt(GF.link),
            expand=True,
            autofocus=not mobile,
            dense=True,
            keyboard_type=ft.KeyboardType.NONE if mobile else ft.KeyboardType.TEXT,
            on_change=self._url_change,
            on_submit=self._url_submit,
            on_blur=self._url_submit if not mobile else None,
            suffix=Row(
                controls=[
                    ft.IconButton(
                        icon=Icons.CONTENT_PASTE,
                        on_click=self._paste_url,
                        icon_size=20,
                        style=ft.ButtonStyle(padding=0),
                    ),
                    ft.IconButton(
                        icon=Icons.CLEAR, on_click=self._clear_url, icon_size=20, style=ft.ButtonStyle(padding=0)
                    ),
                ],
                spacing=0,
                tight=True,
            )
            if mobile
            else None,
        )
        # The preview card: thumbnail, title, then duration and the estimated size for
        # the options picked now. The size is recomputed from the formats already
        # fetched whenever an option changes, without asking the site again.
        self._preview_spinner = ft.ProgressRing(width=12, height=12, stroke_width=2, visible=False)
        self._preview_text = Text(size=13, weight=FontWeight.W_500, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        self._preview_meta = Text(size=12, color=Colors.ON_SURFACE_VARIANT, visible=False)
        self._preview_thumb = ft.Container(
            width=96,
            height=54,
            border_radius=6,
            bgcolor=Colors.SURFACE_CONTAINER_HIGHEST,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            visible=False,
        )
        self._preview_url: str | None = None
        self._preview_timer: threading.Timer | None = None
        # The single video yt-dlp described for the preview, formats included.
        self._preview_info: dict | None = None
        self.video_preview = ft.Container(
            content=Row(
                controls=[
                    self._preview_thumb,
                    Column(
                        controls=[
                            Row(controls=[self._preview_spinner, self._preview_text], spacing=6),
                            self._preview_meta,
                        ],
                        spacing=2,
                        tight=True,
                        expand=True,
                    ),
                ],
                spacing=10,
            ),
            padding=ft.Padding.all(6),
            border_radius=10,
            bgcolor=Colors.SURFACE_CONTAINER_LOW,
            visible=False,
        )
        self.download_path_text = Text(
            get_default_download_path(),
            data=CK_DEST_FOLDER,
            expand=True,
            no_wrap=True,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        self.download_path = Button(
            content=Icon(Icons.FOLDER_OPEN),
            tooltip=gt(GF.destination_folder),
            on_click=self._pick_directory,
            visible=not mobile,  # Disabled on Android (Scoped Storage restrictions)
        )
        self._current_language_name = get_current_language_name()
        self.language_button = PopupMenuButton(
            content=self._language_label(self._current_language_name),
            items=self._build_language_items(),
        )
        self._is_dark = is_dark
        self._theme_switch = Switch(
            value=is_dark,
            data=CK_THEME,
            on_change=self._change_theme,
        )
        self.theme = Row(
            controls=[
                Icon(Icons.LIGHT_MODE, size=18),
                self._theme_switch,
                Icon(Icons.DARK_MODE, size=18),
            ],
            spacing=0,
        )

        self.version_number = Text(value=f"v{APP_VERSION}", text_align=TextAlign.RIGHT)
        self.playlist = Checkbox(
            label=gt(GF.is_playlist),
            data=CK_PLAYLIST,
            on_change=self._playlist_checkbox_change,
        )
        self.indices = Checkbox(
            label=gt(GF.playlist_items),
            data=CK_INDICES,
            disabled=True,
            on_change=self._index_checkbox_change,
        )
        self.indices_selected = TextField(
            label=gt(GF.indices_selected),
            value=self.default_indices_value,
            width=None if self._mobile else 200,
            expand=self._mobile,
            disabled=True,
            text_style=TextStyle(color=DISABLED_COLOR),
        )
        self.quality = Dropdown(
            label=gt(GF.quality),
            data=CK_VQUALITY,
            value="1080p",
            width=None if self._mobile else 120,
            expand=self._mobile,
            dense=True,
            tooltip=gt(GF.quality_tooltip),
            on_select=self._option_change,
            options=[dropdown.Option(quality) for quality in QUALITY],
        )
        self.framerate = Dropdown(
            label=gt(GF.framerate),
            data=CK_FRAMERATE,
            value="60",
            width=None if self._mobile else 120,
            expand=self._mobile,
            dense=True,
            tooltip=gt(GF.framerate_tooltip),
            on_select=self._option_change,
            options=[dropdown.Option(framerate) for framerate in FRAMERATE],
        )
        self.preset = Dropdown(
            label=gt(GF.preset),
            data=CK_PRESET,
            width=None if self._mobile else 200,
            expand=self._mobile,
            dense=True,
            tooltip=gt(GF.preset_tooltip),
            on_select=self._preset_change,
            options=[dropdown.Option(key=name, text=gt(label)) for name, label in PRESET_LABELS.items()],
        )
        self.nle_ready = Switch(
            label=gt(GF.nle_ready),
            data=CK_NLE_READY,
            value=True,
            tooltip=gt(GF.nle_ready_tooltip),
            on_change=self._nle_ready_change,
        )
        self.audio_only = Checkbox(
            label=gt(GF.audio_only),
            data=CK_AUDIO_ONLY,
            on_change=self._audio_only_checkbox_change,
        )
        self.song_only = Checkbox(
            label=gt(GF.song_only),
            data=CK_SONG_ONLY,
            disabled=True,
            tooltip=gt(GF.song_only_tooltip),
            on_change=self._option_change,
        )
        # Android only: the desktop app updates itself (tufup).
        self.check_updates = Checkbox(
            label=gt(GF.check_updates),
            data=CK_CHECK_UPDATES,
            value=True,
            on_change=self._option_change,
        )
        # Fill the empty link field with a link just copied, when the window comes back
        # to the front or the app starts.
        self.clipboard_link = Checkbox(
            label=gt(GF.clipboard_link),
            data=CK_CLIPBOARD_LINK,
            value=True,
            tooltip=gt(GF.clipboard_link_tooltip),
            on_change=self._option_change,
        )
        self.subtitles = Checkbox(
            label=gt(GF.subtitles),
            data=CK_SUBTITLES,
            on_change=self._option_change,
        )
        self.cookies = Dropdown(
            label=gt(GF.login_from),
            data=CK_COOKIES,
            value=gt(GF.login_from_none),
            width=None if self._mobile else 150,
            expand=self._mobile,
            dense=True,
            tooltip=gt(GF.login_from_tooltip),
            on_select=self._option_change,
            options=[dropdown.Option(browser) for browser in BROWSERS if browser != "Safari" or PLATFORM == "Darwin"],
            visible=not self._mobile,
        )
        # The login help: why a video can need a login, and on Windows how to hand
        # Chrome's cookies over as a cookies.txt. It used to sit on the main screen
        # whenever Chrome was picked, 160 pixels of instructions most downloads never
        # need. Now it opens from a discreet button next to «Login from», and next to
        # any error a login would fix.
        self._cookies_file_picker = FilePicker()
        self._cookies_file_picker.on_result = self._on_cookies_file_picked
        self.page.services.append(self._cookies_file_picker)
        self._login_help_intro = Text(gt(GF.login_help_intro), size=14)
        self._chrome_cookies_info = Text(
            gt(GF.chrome_cookies_dialog_body),
            size=14,
        )
        self._chrome_cookies_store_link = ft.TextButton(
            gt(GF.chrome_cookies_store_link),
            icon=Icons.OPEN_IN_NEW,
            url="https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc",
        )
        self._chrome_cookies_pick_btn = ft.TextButton(
            gt(GF.chrome_cookies_extract_button),
            icon=Icons.COOKIE,
            on_click=self._pick_cookies_file,
        )
        self._chrome_cookies_status = Text(gt(GF.chrome_cookies_extracting), size=11, italic=True)
        # Chrome 127+ encrypts its cookies only on Windows; elsewhere yt-dlp reads them.
        self._chrome_cookies_section = Column(
            controls=[
                ft.Divider(height=12),
                self._chrome_cookies_info,
                self._chrome_cookies_store_link,
                Row(
                    controls=[
                        self._chrome_cookies_pick_btn,
                        self._chrome_cookies_status,
                    ],
                    spacing=4,
                    wrap=True,
                ),
            ],
            spacing=4,
            tight=True,
            visible=PLATFORM == "Windows",
        )
        self._login_help_title = Text(gt(GF.login_help_title), size=20)
        self._login_help_close = ft.TextButton(gt(GF.error_close), on_click=lambda _e: self.page.pop_dialog())
        self._login_help_dialog = ft.AlertDialog(
            title=self._login_help_title,
            content=ft.Container(
                content=Column(
                    controls=[
                        ft.Container(
                            content=Column(
                                controls=[self._login_help_intro, self._chrome_cookies_section],
                                spacing=6,
                                tight=True,
                            ),
                            padding=ft.Padding.only(right=16),  # room for the scrollbar
                        )
                    ],
                    spacing=6,
                    tight=True,
                    # Always: the file button sits below the fold in the small window.
                    scroll=ft.ScrollMode.ALWAYS,
                ),
                width=460,
            ),
            actions=[self._login_help_close],
        )
        # The discreet entry, in Advanced next to «Login from». It turns orange when
        # Chrome is picked on Windows with no usable cookies.txt, the one setup that
        # is known to fail before it is tried.
        self._login_help_icon = ft.IconButton(
            icon=Icons.HELP_OUTLINE,
            icon_size=18,
            tooltip=gt(GF.login_help),
            on_click=self._open_login_help,
            visible=not self._mobile,
        )
        self._proxy_field = TextField(
            label=gt(GF.proxy),
            hint_text=gt(GF.proxy_placeholder),
            data=CK_PROXY,
            value="",
            dense=True,
            expand=True,
            on_blur=self._option_change,
            on_submit=self._option_change,
        )
        self.video_codec = Dropdown(
            label=gt(GF.vcodec),
            data=CK_VCODEC,
            value="Auto",
            width=None if self._mobile else 150,
            expand=self._mobile,
            tooltip=gt(GF.vcodec_auto_tooltip),
            on_select=self._codec_change,
            options=[dropdown.Option(vcodec) for vcodec in VCODECS],
        )
        self.audio_codec = Dropdown(
            label=gt(GF.acodec),
            data=CK_ACODEC,
            value="Auto",
            width=None if self._mobile else 150,
            expand=self._mobile,
            tooltip=gt(GF.acodec_auto_tooltip),
            on_select=self._codec_change,
            options=[dropdown.Option(acodec) for acodec in ACODECS],
        )
        self.encode_indicator = Icon(
            Icons.CHECK_CIRCLE,
            color="green",
            size=20,
            tooltip="",
            visible=False,
        )
        self._encode_label: Text | None = Text("", size=12, visible=False) if mobile else None
        self._encode_row: ft.Container | None = None
        self.original_checkbox = Checkbox(
            label=gt(GF.original),
            tooltip=gt(GF.original_tooltip),
            data=CK_ORIGINAL,
            on_change=self._original_change,
        )
        self._original_spinner = ft.ProgressRing(width=12, height=12, stroke_width=2, visible=False)
        self.original_video_dropdown = Dropdown(
            label=gt(GF.original_video_placeholder),
            width=None if self._mobile else 180,
            expand=self._mobile,
            dense=True,
            disabled=True,
            options=[],
            on_select=self._original_stream_change,
        )
        self.original_audio_dropdown = Dropdown(
            label=gt(GF.original_audio_placeholder),
            width=None if self._mobile else 180,
            expand=self._mobile,
            dense=True,
            disabled=True,
            options=[],
            on_select=self._original_stream_change,
        )
        self._video_formats = []
        self._audio_formats = []
        border_color = None  # Material 3 theme handles border colors

        def _timecode_field() -> TextField:
            return TextField(
                value="00",
                max_length=2,
                dense=True,
                width=60,
                disabled=True,
                keyboard_type=ft.KeyboardType.NUMBER,
                input_filter=ft.InputFilter(regex_string=r"[0-9]", allow=True),
                on_change=self._timecode_change,
                border_color=border_color,
                counter_style=TextStyle(size=0, color=DISABLED_COLOR),
            )

        self.start_checkbox = Checkbox(
            label=gt(GF.start),
            on_change=self._start_checkbox_change,
        )
        self.start_h = _timecode_field()
        self.start_m = _timecode_field()
        self.start_s = _timecode_field()
        self.start_controls = [self.start_h, self.start_m, self.start_s]
        self.end_checkbox = Checkbox(
            label=gt(GF.end),
            on_change=self._end_checkbox_change,
        )
        self.end_h = _timecode_field()
        self.end_m = _timecode_field()
        self.end_s = _timecode_field()
        self.end_controls = [self.end_h, self.end_m, self.end_s]

        if mobile:
            # Mobile: tap to open a timer wheel picker (CupertinoTimerPicker)
            self._start_time_display = ft.OutlinedButton(
                "00:00:00",
                icon=Icons.ACCESS_TIME,
                disabled=True,
                on_click=self._open_start_timer_picker,
            )
            self._end_time_display = ft.OutlinedButton(
                "00:00:00",
                icon=Icons.ACCESS_TIME,
                disabled=True,
                on_click=self._open_end_timer_picker,
            )
            timecode_rows = [
                Row(controls=[self.start_checkbox, self._start_time_display]),
                Row(controls=[self.end_checkbox, self._end_time_display]),
            ]
        else:
            timecode_rows = [
                Row(
                    controls=[
                        self.start_checkbox,
                        self.start_h,
                        Text(":"),
                        self.start_m,
                        Text(":"),
                        self.start_s,
                    ],
                    height=42,
                ),
                Row(
                    controls=[
                        self.end_checkbox,
                        self.end_h,
                        Text(":"),
                        self.end_m,
                        Text(":"),
                        self.end_s,
                    ],
                    height=42,
                ),
            ]

        self.advanced_section = ExpansionTile(
            title=gt(GF.advanced),
            expanded=False,
            maintain_state=True,
            on_change=self._advanced_toggle,
            controls_padding=ft.Padding.only(top=10, left=10, right=10),
            controls=self._build_advanced_controls(timecode_rows),
        )
        logger.debug(
            "init: _encode_row=%s _encode_label=%s mobile=%s",
            self._encode_row is not None,
            self._encode_label is not None,
            self._mobile,
        )
        self.download_button = ft.FilledButton(
            key="download_button",
            content=gt(GF.download_action),
            on_click=self._download_clicked,
            disabled=True,
            tooltip=gt(GF.invalid_url),
        )
        self.cancel_button = Button(
            content=gt(GF.cancel_button),
            on_click=self._cancel_clicked,
            disabled=True,
            visible=False,
        )
        # After a download: open what it made, or show it in its folder. Desktop only,
        # Android has no way to hand a file to another app from Flet.
        self.open_file_button = Button(
            content=Icon(Icons.PLAY_CIRCLE_OUTLINE),
            tooltip=gt(GF.open_file),
            on_click=self._open_file_clicked,
            visible=False,
        )
        self.open_folder_button = Button(
            content=Icon(Icons.FOLDER_OPEN),
            tooltip=gt(GF.open_folder),
            on_click=self._open_folder_clicked,
            visible=False,
        )
        # The files the last download left, where they ended up after post-processing.
        self._last_files: list[DownloadedFile] = []
        # Tracked from the window's focus events: a download that ends while the user
        # is elsewhere says so with a system notification.
        self._window_focused = True
        self._error_report: ErrorReport | None = None
        # Errors can run long ("[generic] ...: Unable to download webpage: HTTP Error
        # 404 ..."). On one unbroken line they overflowed the button row by hundreds
        # of pixels, cut off at the window edge and pushing the clickable banner out
        # of reach. Take the room that is left and ellipsize; the details dialog has
        # the full text.
        self.download_status_text = Text(visible=False, expand=True, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        # Its own Text, not download_status_text: a control has one parent, and the
        # shared one ended up rendered inside this banner, hidden whenever the banner
        # is. Every plain status ("Download finished.", "Download cancelled.") went
        # to the screen that way and never showed.
        self._download_error_text = Text(expand=True, max_lines=4, overflow=ft.TextOverflow.ELLIPSIS)
        self._download_error_icon = Icon(Icons.ERROR_OUTLINE, size=18)
        self._status_color_name: str | None = None
        # Next to an error a login would fix: opens the login help.
        self.login_help_button = ft.TextButton(
            gt(GF.login_help),
            icon=Icons.HELP_OUTLINE,
            on_click=self._open_login_help,
            visible=False,
        )
        # On its own line under the buttons, across the window: squeezed beside them,
        # a message was cut after a few words unless the window was widened by hand.
        self.download_status_banner = ft.Container(
            content=Row(
                [
                    self._download_error_icon,
                    self._download_error_text,
                    Icon(Icons.OPEN_IN_FULL, size=16, color=Colors.ON_SURFACE_VARIANT),
                ],
                spacing=10,
            ),
            on_click=self._show_error_dialog,
            padding=10,
            border_radius=8,
            visible=False,
            tooltip=gt(GF.error_click_for_details),
        )
        self.download_progress_text = Text(gt(GF.download))
        self.process_progress_text = Text(gt(GF.process))
        self.download_progress_bar = ProgressBar(width=None if self._mobile else 350, expand=self._mobile)
        self.process_progress_bar = ProgressBar(width=None if self._mobile else 350, expand=self._mobile, color="red")
        self.download_progress = Column(
            [self.download_progress_text, self.download_progress_bar],
            visible=False,
        )
        self.process_progress = Column(
            [self.process_progress_text, self.process_progress_bar],
            visible=False,
        )
        self.ydl_opts: dict = {}
        self.download_last_update: datetime = datetime.now()
        self.download_last_speed: str = ""
        self.process_last_update: datetime = datetime.now()
        self.process_last_speed: str = ""
        self.download_progress_percent: float = 0
        self.process_progress_percent: float = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ui_dirty = asyncio.Event()
        self._download_done = asyncio.Event()
        self._cancel_requested = threading.Event()
        self._preparing = False
        self._download_counter = ""
        # The queue: links waiting their turn, each with its status, progress, and a
        # remove or retry button. The "+" button opens it; it stays usable while a
        # batch runs, to watch it or add to it.
        self._queue = DownloadQueue()
        # The item downloading now, and its progress bar in the queue list.
        self._current_item: QueueItem | None = None
        self._include_main = True
        self._current_item_bar: ProgressBar | None = None
        self.queue_button = Button(
            content=Icon(Icons.ADD),
            tooltip=gt(GF.queue_button_tooltip),
            on_click=self._open_queue_dialog,
        )
        self._queue_textfield = TextField(
            key="queue_urls",
            multiline=True,
            min_lines=1,
            max_lines=4,
            dense=True,
            hint_text=gt(GF.queue_dialog_hint),
            expand=True,
        )
        self._queue_add_button = ft.IconButton(
            icon=Icons.ADD_CIRCLE_OUTLINE,
            tooltip=gt(GF.queue_add),
            on_click=self._add_to_queue_clicked,
        )
        self._queue_skipped_text = Text(gt(GF.queue_invalid_urls), size=12, color=Colors.ORANGE, visible=False)
        self._queue_empty_text = Text(gt(GF.queue_empty), size=12, color=Colors.ON_SURFACE_VARIANT)
        self._queue_list = Column(spacing=2, scroll=ft.ScrollMode.AUTO, expand=True)
        self._queue_title = Text(gt(GF.queue_dialog_title))
        self._queue_clear_finished_button = ft.TextButton(
            gt(GF.queue_clear_finished), on_click=self._clear_finished_clicked
        )
        self._queue_clear_button = ft.TextButton(gt(GF.queue_dialog_clear), on_click=self._clear_queue_clicked)
        self._queue_close_button = ft.TextButton(gt(GF.error_close), on_click=self._close_queue_dialog)
        self._queue_dialog = ft.AlertDialog(
            title=self._queue_title,
            content=ft.Container(
                content=Column(
                    controls=[
                        Row(
                            controls=[self._queue_textfield, self._queue_add_button],
                            vertical_alignment=ft.CrossAxisAlignment.START,
                        ),
                        self._queue_skipped_text,
                        self._queue_empty_text,
                        self._queue_list,
                    ],
                    spacing=6,
                ),
                width=480,
                height=340,
            ),
            actions=[self._queue_clear_finished_button, self._queue_clear_button, self._queue_close_button],
        )
        # The last downloads, kept next to the config: open them, show them, or
        # download them again with the options they were made with.
        self._history = DownloadHistory(history_file())
        self.history_button = ft.IconButton(
            icon=Icons.HISTORY,
            tooltip=gt(GF.history),
            on_click=self._open_history_dialog,
        )
        self._history_title = Text(gt(GF.history))
        self._history_empty_text = Text(gt(GF.history_empty), size=12, color=Colors.ON_SURFACE_VARIANT)
        self._history_list = Column(spacing=4, scroll=ft.ScrollMode.AUTO, expand=True)
        self._history_clear_button = ft.TextButton(gt(GF.history_clear), on_click=self._clear_history_clicked)
        self._history_close_button = ft.TextButton(gt(GF.error_close), on_click=lambda _e: self.page.pop_dialog())
        self._history_dialog = ft.AlertDialog(
            title=self._history_title,
            content=ft.Container(
                content=Column(controls=[self._history_empty_text, self._history_list], spacing=6),
                width=480,
                height=360,
            ),
            actions=[self._history_clear_button, self._history_close_button],
        )
        self.tomlconfig = VideodlConfig(default_dark=_system_is_dark(self.page))
        self.preset.value = self._current_preset()

    async def _pick_directory(self, e):
        result = await self.file_picker.get_directory_path()
        if result:
            self.download_path_text.value = result
            self.tomlconfig.update(CK_DEST_FOLDER, result)
            self.page.update()

    def _advanced_heading(self, field: GF) -> Text:
        heading = Text(gt(field), size=12, weight=FontWeight.W_600, color=Colors.PRIMARY)
        self._advanced_headings.append((heading, field))
        return heading

    def _build_advanced_controls(self, timecode_rows) -> list[ft.Control]:
        """The options by theme: format, login and network, links, then excerpt."""
        self._advanced_headings: list[tuple[Text, GF]] = []
        original_row = Row(
            controls=[
                self.original_checkbox,
                self._original_spinner,
                self.original_video_dropdown,
                self.original_audio_dropdown,
            ]
        )
        login_controls: list[ft.Control] = [self.cookies, self._login_help_icon]
        if self._mobile and self._encode_label:
            self._encode_row = ft.Container(
                content=Row(controls=[self.encode_indicator, self._encode_label]),
                visible=False,
            )
            format_rows: list[ft.Control] = [
                self._encode_row,
                Row(controls=[self.video_codec, self.audio_codec]),
                original_row,
                Row(controls=[self.subtitles]),
            ]
            network_rows: list[ft.Control] = [
                Row(controls=login_controls, visible=False),
                Row(controls=[self._proxy_field]),
                Row(controls=[self.check_updates]),
            ]
        else:
            format_rows = [
                Row(controls=[self.video_codec, self.audio_codec, self.encode_indicator, self.subtitles]),
                original_row,
            ]
            network_rows = [Row(controls=[*login_controls, self._proxy_field])]
        groups: list[tuple[GF, list[ft.Control]]] = [
            (GF.advanced_format, format_rows),
            # High up: the errors send people here, and a small window cuts the bottom off.
            (GF.advanced_network, network_rows),
            (
                GF.advanced_links,
                [
                    Row(controls=[self.playlist, self.indices, self.indices_selected]),
                    Row(controls=[self.clipboard_link]),
                ],
            ),
            (GF.advanced_excerpt, list(timecode_rows)),
        ]
        return [
            Column(
                controls=[
                    Column(controls=[self._advanced_heading(field), *rows], spacing=8, tight=True)
                    for field, rows in groups
                ],
                spacing=12,
                tight=True,
            )
        ]

    def _gen_ydl_opts(self) -> dict:
        """
        Generate yt-dlp options' dictionnary.

        Args:
            opts (dict): Options selected in the GUI

        Returns:
            dict: yt-dlp options
        """
        # Download HLS/DASH fragments in parallel — the biggest speed lever across
        # every site, since most HD formats are segmented and yt-dlp fetches one
        # fragment at a time by default. 4 is the safe sweet spot: a real speedup
        # without the 429/403 rate-limiting that a single IP draws at 16+, and
        # yt-dlp retries any fragment that does get throttled (fragment_retries=10).
        self.ydl_opts = {"verbose": True, "concurrent_fragment_downloads": 4}
        if sys_vars.QJS_PATH:
            self.ydl_opts["js_runtimes"] = {"quickjs": {"path": sys_vars.QJS_PATH}}
        self._gen_file_opts()
        self._gen_av_opts()
        self._gen_ffmpeg_opts()
        self._gen_subtitles_opts()
        self._gen_browser_opts()
        self._gen_proxy_opts()
        self._gen_sponsor_block_opts()
        # aria2c only wins on plain direct HTTP where its many connections help. On
        # sites that throttle it (YouTube) or need cookies, the native downloader is
        # faster, so leave those to yt-dlp. The opts are shared across the whole batch,
        # so one throttled URL opts the batch out.
        has_cookies = "cookiesfrombrowser" in self.ydl_opts or "cookiefile" in self.ydl_opts
        urls = [self.media_link.value, *self._queue.waiting_urls()]
        if (
            sys_vars.ARIA2C_PATH
            and not has_cookies
            and not any(_aria2c_would_be_throttled(u) for u in urls)
            and "external_downloader" not in self.ydl_opts
            and "download_ranges" not in self.ydl_opts
        ):
            self.ydl_opts["external_downloader"] = {"http": sys_vars.ARIA2C_PATH}
            # 16 connections with a 1M split is aria2's standard multi-connection
            # setup, and the whole reason to use it here: on the permissive direct-HTTP
            # servers this path is reserved for, it multiplies throughput.
            self.ydl_opts["external_downloader_args"] = {"aria2c": ["-x", "16", "-s", "16", "-k", "1M"]}
        return self.ydl_opts

    def _gen_file_opts(self):
        self.ydl_opts.update(
            build_file_opts(
                playlist=bool(self.playlist.value),
                dest_folder=str(self.download_path_text.value),
                indices_enabled=bool(self.indices.value),
                indices_value=self.indices_selected.value,
                ff_path=sys_vars.FF_PATH,
                progress_hook=self._update_download_bar,
                postprocessor_hook=self._update_process_bar,
            )
        )

    def _gen_av_opts(self):
        if self.original_checkbox.value:
            self._gen_original_opts()
            return
        self.ydl_opts.update(
            build_av_opts(
                audio_only=bool(self.audio_only.value),
                acodec=self.audio_codec.value or "Auto",
                quality=self.quality.value or "1080p",
                framerate=self.framerate.value or "60",
            )
        )

    def _gen_original_opts(self):
        self.ydl_opts.update(
            build_original_opts(
                video_id=self.original_video_dropdown.value,
                audio_id=self.original_audio_dropdown.value,
                audio_only=bool(self.audio_only.value),
            )
        )

    def _gen_ffmpeg_opts(self):
        start_timecode = ":".join(ctrl.value for ctrl in self.start_controls)
        end_timecode = ":".join(ctrl.value for ctrl in self.end_controls)
        logger.info(
            f"[timecode] start_cb={self.start_checkbox.value} start={start_timecode} "
            f"end_cb={self.end_checkbox.value} end={end_timecode} "
            f"ctrl_vals=[{[c.value for c in self.start_controls]}] [{[c.value for c in self.end_controls]}]"
        )
        ffmpeg_opts = build_ffmpeg_opts(
            start_enabled=bool(self.start_checkbox.value),
            start_timecode=start_timecode,
            end_enabled=bool(self.end_checkbox.value),
            end_timecode=end_timecode,
        )
        logger.info(f"[timecode] ffmpeg_opts={ffmpeg_opts}")
        self.ydl_opts.update(ffmpeg_opts)
        logger.info(f"Options passed to yt-dlp are the following:\n{self.ydl_opts}")

    def _gen_subtitles_opts(self):
        self.ydl_opts.update(build_subtitles_opts(bool(self.subtitles.value)))

    def _gen_browser_opts(self):
        cookies_file = self.tomlconfig.config[USER_OPTIONS].get(CK_COOKIES_FILE, "") or None
        self.ydl_opts.update(build_browser_opts(self.cookies.value, gt(GF.login_from_none), cookies_file))

    def _gen_proxy_opts(self):
        proxy = self.tomlconfig.config[USER_OPTIONS].get(CK_PROXY, "") or ""
        if proxy.strip():
            self.ydl_opts["proxy"] = proxy.strip()

    def _gen_sponsor_block_opts(self):
        sb_opts = build_sponsor_block_opts(bool(self.song_only.value), CATEGORIES.keys())
        if "postprocessors" in sb_opts:
            self.ydl_opts.setdefault("postprocessors", []).extend(sb_opts["postprocessors"])

    def _update_download_bar(self, d: dict):
        # Handle "finished" signal from core/_finish_download
        if d.get("status") == "finished" and "downloaded_bytes" not in d:
            self.download_progress_text.value = f"{gt(GF.download)} 100%"
            self._mark_ui_dirty()
            return
        if self._cancel_requested.is_set():
            raise YtdlpDownloadCancelled
        # Hide preparation status once actual download starts
        force = False
        if self._preparing:
            self._preparing = False
            self.download_status_text.visible = False
            self.download_status_banner.visible = False
            force = True
        (
            self.download_last_update,
            self.download_last_speed,
            self.download_progress_percent,
        ) = self._update_bar(
            d,
            "downloaded_bytes",
            self.download_last_update,
            self.download_last_speed,
            self.download_progress_bar,
            self.download_progress_text,
            self.download_progress_percent,
            force_update=force,
        )
        # The same progress on the item's row in the queue list.
        item, bar = self._current_item, self._current_item_bar
        if item is not None and bar is not None:
            item.progress = self.download_progress_bar.value or 0.0
            bar.value = item.progress

    def _update_process_bar(self, d: dict):
        (
            self.process_last_update,
            self.process_last_speed,
            self.process_progress_percent,
        ) = self._update_bar(
            d,
            "processed_bytes",
            self.process_last_update,
            self.process_last_speed,
            self.process_progress_bar,
            self.process_progress_text,
            self.process_progress_percent,
        )

    def _update_bar(
        self,
        d: dict,
        bytes_fieldname: str,
        time_last_update: datetime,
        last_speed: str,
        progress_bar: ProgressBar,
        progress_text: Text,
        last_progress_percent: float,
        force_update: bool = False,
    ):
        if self._cancel_requested.is_set():
            return time_last_update, last_speed, last_progress_percent

        speed = parse_speed(d, bytes_fieldname)
        downloaded = parse_quantity(d.get(bytes_fieldname))
        total = parse_quantity(d.get("total_bytes")) or parse_quantity(d.get("total_bytes_estimate"))
        progress_float, last_progress_percent = compute_progress(
            d.get("progress_float"), downloaded, total, last_progress_percent
        )

        progress_bar.value = progress_float
        status = d.get("status")
        if status == "finished":
            force_update = True
        time_elapsed = datetime.now() - time_last_update
        delta_ms = time_elapsed.seconds * 1_000 + time_elapsed.microseconds // 1_000
        if force_update or delta_ms >= 250:
            last_speed = speed
            time_last_update = datetime.now()
            action = d.get("action") or (gt(GF.download) if bytes_fieldname == "downloaded_bytes" else gt(GF.process))
            n_current = simple_traverse(d, ("info_dict", "playlist_autonumber"))
            n_entries = simple_traverse(d, ("info_dict", "n_entries"))
            progress_str = f"{action} {int(progress_float * 100)}% {speed}"
            if self._download_counter and bytes_fieldname == "downloaded_bytes":
                progress_str += f" {self._download_counter}"
            elif n_current and n_entries > 1:
                progress_str += f"({n_current}/{n_entries})"
            progress_text.value = progress_str
            self._mark_ui_dirty()
        return time_last_update, last_speed, last_progress_percent

    def _timecodes_are_valid(self) -> bool:
        sc = self.start_controls
        ec = self.end_controls
        return timecodes_are_valid(
            bool(self.start_checkbox.value),
            (sc[0].value, sc[1].value, sc[2].value),
            bool(self.end_checkbox.value),
            (ec[0].value, ec[1].value, ec[2].value),
        )

    @staticmethod
    def _language_label(name: str) -> Row:
        """A globe and an arrow: Windows draws the flag as two bare letters, which do not look clickable."""
        return Row(
            controls=[Icon(Icons.LANGUAGE, size=18), Text(name, size=18), Icon(Icons.ARROW_DROP_DOWN, size=18)],
            spacing=4,
            tight=True,
        )

    def _build_language_items(self):
        return [
            PopupMenuItem(Text(name, size=20), on_click=self._on_language_click)
            for name in get_available_languages_name()
        ]

    def _on_language_click(self, e):
        lang_name = e.control.content.value
        self._current_language_name = lang_name
        self.language_button.content = self._language_label(lang_name)
        self.language_button.items = self._build_language_items()
        self.tomlconfig.update(CK_LANGUAGE, lang_name)
        self._refresh_labels()
        self.page.update()

    def _refresh_labels(self):
        set_current_language(self._current_language_name)
        self._theme_switch.tooltip = gt(GF.theme)
        self.media_link.label = gt(GF.link)
        self.download_path.tooltip = gt(GF.destination_folder)
        self.playlist.label = gt(GF.is_playlist)
        self.indices.label = gt(GF.playlist_items)
        self.indices_selected.label = gt(GF.indices_selected)
        self.video_codec.label = gt(GF.vcodec)
        self.quality.label = gt(GF.quality)
        self.quality.tooltip = gt(GF.quality_tooltip)
        self.framerate.label = gt(GF.framerate)
        self.framerate.tooltip = gt(GF.framerate_tooltip)
        self.audio_codec.label = gt(GF.acodec)
        self._update_codec_tooltips()
        self.original_checkbox.label = gt(GF.original)
        self.original_checkbox.tooltip = gt(GF.original_tooltip)
        self.original_video_dropdown.label = gt(GF.original_video_placeholder)
        self.original_audio_dropdown.label = gt(GF.original_audio_placeholder)
        self.preset.label = gt(GF.preset)
        self.preset.tooltip = gt(GF.preset_tooltip)
        for option, label in zip(self.preset.options, PRESET_LABELS.values(), strict=True):
            option.text = gt(label)
        self.nle_ready.label = gt(GF.nle_ready)
        self.nle_ready.tooltip = gt(GF.nle_ready_tooltip)
        self.audio_only.label = gt(GF.audio_only)
        self.song_only.label = gt(GF.song_only)
        self.song_only.tooltip = gt(GF.song_only_tooltip)
        self.start_checkbox.label = gt(GF.start)
        self.end_checkbox.label = gt(GF.end)
        self.subtitles.label = gt(GF.subtitles)
        self.cookies.label = gt(GF.login_from)
        self.cookies.options[0].text = gt(GF.login_from_none)
        self.cookies.tooltip = gt(GF.login_from_tooltip)
        self._proxy_field.label = gt(GF.proxy)
        self.check_updates.label = gt(GF.check_updates)
        self.clipboard_link.label = gt(GF.clipboard_link)
        self.clipboard_link.tooltip = gt(GF.clipboard_link_tooltip)
        self._proxy_field.hint_text = gt(GF.proxy_placeholder)
        # These four were left out, so the whole Chrome cookies help stayed in the
        # system language: it never followed the language the user picked, nor the one
        # restored from the config at startup.
        self._chrome_cookies_info.value = gt(GF.chrome_cookies_dialog_body)
        # `.content`, not `.text`: a TextButton has no `text`, and assigning one just
        # creates an attribute nobody reads, which looks exactly like a working fix.
        self._chrome_cookies_store_link.content = gt(GF.chrome_cookies_store_link)
        self._chrome_cookies_pick_btn.content = gt(GF.chrome_cookies_extract_button)
        self._refresh_chrome_cookies_status()
        self._login_help_intro.value = gt(GF.login_help_intro)
        self._login_help_title.value = gt(GF.login_help_title)
        self._login_help_close.content = gt(GF.error_close)
        self._login_help_icon.tooltip = gt(GF.login_help)
        self.login_help_button.content = gt(GF.login_help)
        self.download_status_banner.tooltip = gt(GF.error_click_for_details)
        self.open_folder_button.tooltip = gt(GF.open_folder)
        self.open_file_button.tooltip = gt(GF.open_file)
        self.queue_button.tooltip = gt(GF.queue_button_tooltip)
        self._queue_textfield.hint_text = gt(GF.queue_dialog_hint)
        self._queue_add_button.tooltip = gt(GF.queue_add)
        self._queue_skipped_text.value = gt(GF.queue_invalid_urls)
        self._queue_empty_text.value = gt(GF.queue_empty)
        self._queue_title.value = gt(GF.queue_dialog_title)
        self._queue_clear_finished_button.content = gt(GF.queue_clear_finished)
        self._queue_clear_button.content = gt(GF.queue_dialog_clear)
        self._queue_close_button.content = gt(GF.error_close)
        self.history_button.tooltip = gt(GF.history)
        self._history_title.value = gt(GF.history)
        self._history_empty_text.value = gt(GF.history_empty)
        self._history_clear_button.content = gt(GF.history_clear)
        self._history_close_button.content = gt(GF.error_close)
        self._render_queue()
        self.advanced_section.title = gt(GF.advanced)
        for heading, field in self._advanced_headings:
            heading.value = gt(field)
        self.download_button.content = gt(GF.download_action)
        self.cancel_button.content = gt(GF.cancel_button)
        self.download_progress_text.value = gt(GF.download)
        self.process_progress_text.value = gt(GF.process)
        if not self._mobile:
            new_width = int(gt(GF.width))
            self.page.window.width = new_width
            self.page.window.min_width = new_width
        if self.download_disabled_reason is not None:
            self.download_button.tooltip = gt(self.download_disabled_reason)

    def _change_theme(self, e):
        self._is_dark = e.control.value
        self._change_attribute_based_on_theme(self._is_dark)
        self.tomlconfig.update(e.control.data, self._is_dark)
        self.page.update()

    def _change_attribute_based_on_theme(self, dark: bool):
        self.page.theme_mode = ThemeMode.DARK if dark else ThemeMode.LIGHT
        for control in self.start_controls + self.end_controls:
            control.border_color = None
        self._apply_status_color()

    def _playlist_checkbox_change(self, e):
        playlist: bool = e.control.value
        self.indices.disabled = not playlist
        if not playlist:
            self.indices.value = False
            self.indices_selected.disabled = not playlist
            self.tomlconfig.update(CK_INDICES, False)
        # Original not available for playlists
        if playlist:
            self.original_checkbox.value = False
            self._apply_original_state(False)
            self.tomlconfig.update(CK_ORIGINAL, False)
        self.original_checkbox.disabled = playlist
        self._update_encode_indicator()
        self.tomlconfig.update(e.control.data, e.control.value)
        # Re-fetch preview with updated noplaylist setting
        url = self.media_link.value
        if url and validate_url(url):
            self._clear_original_dropdowns()
            self._fetch_video_preview(url)
        self.page.update()

    def _index_checkbox_change(self, e):
        self._index_change()
        self.tomlconfig.update(e.control.data, e.control.value)
        self.page.update()

    def _index_change(self):
        self.indices_selected.disabled = not self.indices.value
        if self.indices.value:
            self.indices_selected.text_style = TextStyle(weight=FontWeight.BOLD, color=Colors.INVERSE_SURFACE)
            if self.indices_selected.value == self.default_indices_value:
                self.indices_selected.value = ""
        else:
            self.indices_selected.text_style = TextStyle(color=DISABLED_COLOR)

    async def _paste_url(self, e):
        url = await Clipboard().get()
        if url:
            self.media_link.value = url.strip()
            self._url_validate(self.media_link.value)
            self.page.update()

    def offer_clipboard_link(self):
        """Look at the clipboard soon, from any thread or event handler."""
        self.page.run_task(self._offer_clipboard_link)

    async def _offer_clipboard_link(self):
        """Fill the empty link field with a link the user just copied.

        Filled rather than suggested: the field is empty, so nothing is lost, and the
        clear button undoes it. Never over something typed, never while a download
        runs (the field is disabled then), and never the same link twice: the last
        one offered or downloaded is remembered, so clearing the field sticks.
        """
        options = self.tomlconfig.config[USER_OPTIONS]
        if not self.clipboard_link.value or self.media_link.value or self.media_link.disabled:
            return
        try:
            text = await Clipboard().get()
        except Exception as e:
            logger.debug("Clipboard unreadable: %s", e)
            return
        link = link_from_clipboard(text, options.get(CK_LAST_OFFERED_LINK, ""))
        # Typed into while the clipboard was being read: theirs wins.
        if not link or self.media_link.value or self.media_link.disabled:
            return
        self.tomlconfig.update(CK_LAST_OFFERED_LINK, link)
        self.media_link.value = link
        self._url_validate(link)

    def _on_lifecycle_change(self, e):
        # Android has no window focus: coming back to the front is the moment.
        if e.state == ft.AppLifecycleState.RESUME:
            self.offer_clipboard_link()

    def _clear_url(self, e):
        self.media_link.value = ""
        self._url_validate("")
        self.page.update()

    def _url_change(self, e):
        self._url_validate(self.media_link.value)

    def _url_submit(self, e):
        self._url_validate(self.media_link.value)

    def _url_validate(self, url):
        self._clear_original_dropdowns()
        # Every keystroke that forms a valid URL starts a preview, and they finish in
        # any order. Only the preview for what is in the field now may touch the UI.
        self._preview_url = url
        self._preview_info = None
        if not url:
            self.media_link.border_color = None
            self.video_preview.visible = False
            if self._queue.waiting_urls():
                self._enable_download_button()
            else:
                self._disable_download_button(GF.invalid_url)
        elif validate_url(url):
            self.media_link.border_color = "green"
            if self._timecodes_are_valid():
                self._enable_download_button()
            else:
                self._disable_download_button(GF.incorrect_timestamp)
            self._schedule_preview(url)
        else:
            self.media_link.border_color = "red"
            self.video_preview.visible = False
            self._disable_download_button(GF.invalid_url)
        self.page.update()

    def _schedule_preview(self, url):
        """Fetch the preview once the link stops changing, not on every keystroke.

        Each keystroke that forms a valid URL used to start a full yt-dlp extraction.
        Typing or editing a link ran dozens at once, and on a phone they starved the
        UI thread for the GIL: "Fetching video info..." sat there for many seconds
        while the one preview that mattered took two.
        """
        if self._preview_timer:
            self._preview_timer.cancel()
        self._preview_timer = threading.Timer(PREVIEW_DELAY, self._fetch_video_preview, args=(url,))
        self._preview_timer.daemon = True
        self._preview_timer.start()

    def _clear_original_dropdowns(self):
        self._video_formats = []
        self._audio_formats = []
        self.original_video_dropdown.options = []
        self.original_audio_dropdown.options = []
        self.original_video_dropdown.value = None
        self.original_audio_dropdown.value = None
        self.original_checkbox.value = False
        self.original_checkbox.disabled = True
        self._original_spinner.visible = False
        self._apply_original_state(False)
        self._update_encode_indicator()

    def _fetch_video_preview(self, url):
        from yt_dlp import YoutubeDL

        want_playlist = self.playlist.value
        opts: dict[str, Any]
        try:
            if want_playlist:
                # Playlist: use extract_flat to get title/duration without resolving every video
                opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "extract_flat": "in_playlist",
                    "playlist_items": "1",
                }
            else:
                # Single video: full extract gets title + duration + formats in one pass
                self._preview_text.value = gt(GF.fetching_info)
                self._preview_spinner.visible = True
                self._preview_meta.visible = False
                self._preview_thumb.visible = False
                self._original_spinner.visible = True
                self.video_preview.visible = True
                self._safe_update()
                opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
            if sys_vars.QJS_PATH:
                opts["js_runtimes"] = {"quickjs": {"path": sys_vars.QJS_PATH}}
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if url != self._preview_url:
                return
            if info is None:
                self._hide_preview()
                return
            self._preview_text.value = info.get("title", "")
            thumbnail = info.get("thumbnail")
            self._preview_thumb.content = (
                ft.Image(src=thumbnail, width=96, height=54, fit=ft.BoxFit.COVER, error_content=Icon(Icons.MOVIE))
                if thumbnail
                else Icon(Icons.MOVIE, color=Colors.ON_SURFACE_VARIANT)
            )
            self._preview_thumb.visible = True
            self._preview_spinner.visible = False
            self._original_spinner.visible = False
            self.video_preview.visible = True
            self._preview_info = None if want_playlist else info
            formats = info.get("formats")
            if formats and not want_playlist:
                self._populate_original_dropdowns(formats)
                self._update_encode_indicator()
            self._refresh_preview_meta()
        except Exception as e:
            # A link yt-dlp cannot read. Say nothing rather than leave "Fetching video
            # info..." spinning forever: the download reports the real error.
            logger.info("Preview failed for %s: %s", url, e)
            if url == self._preview_url:
                self._hide_preview()
                return
        self._safe_update()

    def _refresh_preview_meta(self):
        """Duration, and the size the options picked now would download."""
        info = self._preview_info
        parts = []
        if info and info.get("duration"):
            parts.append(_format_duration(info["duration"]))
        size = self._estimated_size_text()
        if size:
            parts.append(size)
        self._preview_meta.value = "  ·  ".join(parts)
        self._preview_meta.visible = bool(parts)

    def _estimated_size_text(self) -> str | None:
        info = self._preview_info
        if not info:
            return None
        audio_only = bool(self.audio_only.value)
        acodec = self.audio_codec.value or "Auto"
        # A lossy track turned into WAV, FLAC or ALAC grows by a factor nobody can
        # tell in advance: better no number than a wrong one.
        if audio_only and acodec in ("WAV", "FLAC", "ALAC"):
            return None
        if self.original_checkbox.value:
            opts = build_original_opts(
                video_id=self.original_video_dropdown.value,
                audio_id=self.original_audio_dropdown.value,
                audio_only=audio_only,
            )
            converted = False
        else:
            opts = build_av_opts(
                audio_only=audio_only,
                acodec=acodec,
                quality=self.quality.value or "1080p",
                framerate=self.framerate.value or "60",
            )
            available = {v["codec"].split(".")[0] for v in self._video_formats if v.get("codec")} or None
            state = determine_encode_state(False, self.video_codec.value, bool(self.nle_ready.value), available)[2]
            converted = acodec != "Auto" if audio_only else state == "reencode"
        estimate = estimate_size(info, opts, fraction=self._cut_fraction(info.get("duration")), converted=converted)
        return format_size(estimate) if estimate else None

    def _cut_fraction(self, duration) -> float:
        """The share of the video a start or end timecode keeps."""
        if not duration or not self._timecodes_are_valid():
            return 1.0

        def seconds(controls) -> int:
            h, m, sec = (int(c.value or 0) for c in controls)
            return h * 3600 + m * 60 + sec

        start = seconds(self.start_controls) if self.start_checkbox.value else 0
        end = seconds(self.end_controls) if self.end_checkbox.value else duration
        kept = min(end, duration) - min(start, duration)
        return max(0.0, kept / duration) if kept > 0 else 1.0

    def _preview_options_changed(self):
        """An option that changes what gets downloaded: new size, same formats."""
        if self._preview_info is not None:
            self._refresh_preview_meta()

    def _original_stream_change(self, e):
        self._preview_options_changed()
        self.page.update()

    def _hide_preview(self):
        self._preview_spinner.visible = False
        self._original_spinner.visible = False
        self.video_preview.visible = False
        self._safe_update()

    def _populate_original_dropdowns(self, formats):
        self._video_formats, self._audio_formats = filter_formats(formats)
        video_options = [dropdown.Option(key=v["format_id"], text=v["label"]) for v in self._video_formats]
        audio_options = [dropdown.Option(key=a["format_id"], text=a["label"]) for a in self._audio_formats]
        self.original_video_dropdown.options = video_options
        self.original_audio_dropdown.options = audio_options
        if video_options:
            self.original_video_dropdown.value = video_options[0].key
        if audio_options:
            self.original_audio_dropdown.value = audio_options[0].key
        if not self.playlist.value:
            self.original_checkbox.disabled = False

    def _compute_window_height(self):
        h = self._height_collapsed
        if self.video_preview.visible:
            h += self._height_preview
        if self.advanced_section.expanded:
            h += self._height_advanced
        if self.download_progress.visible:
            h += self._height_download
        if self.download_status_banner.visible:
            h += self._height_error
        return h

    def _resize_window(self):
        if self._mobile:
            return
        h = self._compute_window_height()
        self.page.window.height = h
        # Not the minimum: with Advanced open it is taller than a small screen, and the
        # page scrolls.

    def _advanced_toggle(self, e):
        self._resize_window()
        self.page.update()

    def _option_change(self, e):
        self.tomlconfig.update(e.control.data, e.control.value)
        if e.control.data in (CK_VQUALITY, CK_FRAMERATE, CK_SONG_ONLY):
            self._sync_preset()
            self._preview_options_changed()
            self.page.update()
        if e.control.data == CK_COOKIES:
            self._update_login_help_hint()
            self.page.update()

    def _preset_controls(self) -> dict:
        """The control behind each option a preset sets."""
        return {
            CK_AUDIO_ONLY: self.audio_only,
            CK_SONG_ONLY: self.song_only,
            CK_NLE_READY: self.nle_ready,
            CK_VQUALITY: self.quality,
            CK_FRAMERATE: self.framerate,
            CK_VCODEC: self.video_codec,
            CK_ACODEC: self.audio_codec,
            CK_ORIGINAL: self.original_checkbox,
        }

    def _current_preset(self) -> str:
        return matching_preset({key: control.value for key, control in self._preset_controls().items()})

    def _sync_preset(self):
        """Show the preset the options amount to: "Custom" once one is changed by hand."""
        preset = self._current_preset()
        if preset != self.preset.value:
            self.preset.value = preset
            self.tomlconfig.update(CK_PRESET, preset)

    def _preset_change(self, e):
        preset = e.control.value
        values = PRESETS.get(preset)
        if values is None:
            # "Custom" sets nothing: it is whatever the options are now.
            self.tomlconfig.update(CK_PRESET, PRESET_CUSTOM)
            return
        self._apply_options(values)
        self.page.update()

    def _apply_options(self, values: dict):
        """Set format options at once (a preset, a download from the history), and save them."""
        controls = self._preset_controls()
        for key, value in values.items():
            controls[key].value = value
        audio_only = bool(self.audio_only.value)
        if not audio_only:
            self.song_only.value = False
        self._apply_audio_only_state(audio_only)
        self._apply_original_state(bool(self.original_checkbox.value))
        self._update_codec_tooltips()
        self._update_encode_indicator()
        self.preset.value = self._current_preset()
        self.tomlconfig.update_many({**values, CK_SONG_ONLY: bool(self.song_only.value), CK_PRESET: self.preset.value})
        self._preview_options_changed()

    def _chrome_needs_cookies_file(self) -> bool:
        """Chrome picked on Windows, where only a cookies.txt gets its login through."""
        return PLATFORM == "Windows" and self.cookies.value == "Chrome" and not self._mobile

    def _update_login_help_hint(self):
        """Find a cookies.txt for Chrome if none is set, and flag the help when one is missing."""
        if self._chrome_needs_cookies_file():
            current = self.tomlconfig.config[USER_OPTIONS].get(CK_COOKIES_FILE, "")
            if not current or not os.path.isfile(current):
                detected = self._auto_detect_cookies_file()
                if detected:
                    self.tomlconfig.update(CK_COOKIES_FILE, detected)
        fresh = self._refresh_chrome_cookies_status()
        self._login_help_icon.icon_color = Colors.ORANGE if self._chrome_needs_cookies_file() and not fresh else None

    def _refresh_chrome_cookies_status(self) -> bool:
        """Describe the cookies.txt in the login help. True when there is a recent one."""
        import time as _time

        path = self.tomlconfig.config[USER_OPTIONS].get(CK_COOKIES_FILE, "")
        if not path or not os.path.isfile(path):
            self._chrome_cookies_status.value = gt(GF.chrome_cookies_extracting)
            self._chrome_cookies_status.color = None
            return False
        age_days = int((_time.time() - os.path.getmtime(path)) / 86400)
        name = os.path.basename(path)
        if age_days > 7:
            self._chrome_cookies_status.value = gt(GF.chrome_cookies_old_warning).format(days=age_days)
            self._chrome_cookies_status.color = Colors.ORANGE
            return False
        self._chrome_cookies_status.value = f"✓ {name}"
        self._chrome_cookies_status.color = Colors.GREEN
        return True

    def _open_login_help(self, _e):
        self._update_login_help_hint()
        self.page.show_dialog(self._login_help_dialog)

    async def _pick_cookies_file(self, _e):
        result = await self._cookies_file_picker.pick_files(allowed_extensions=["txt"], allow_multiple=False)
        if result:
            path = result[0].path if isinstance(result, list) else result.files[0].path
            if path:
                self._store_cookies_file(path)

    def _on_cookies_file_picked(self, e):
        if e.files:
            self._store_cookies_file(e.files[0].path)

    def _store_cookies_file(self, path: str):
        self.tomlconfig.update(CK_COOKIES_FILE, path)
        # The file is only read with Chrome picked in «Login from» (it stands in for
        # Chrome's own store). Picking one with anything else selected used to do
        # nothing at all, without a word.
        if self.cookies.value != "Chrome":
            self.cookies.value = "Chrome"
            self.tomlconfig.update(CK_COOKIES, "Chrome")
        self._update_login_help_hint()
        self.page.update()

    def _auto_detect_cookies_file(self) -> str | None:
        """Return the most recently modified *cookies*.txt in common download locations."""
        import glob

        search_dirs = [
            get_default_download_path(),
            os.path.join(os.path.expanduser("~"), "Desktop"),
        ]
        candidates = []
        for d in search_dirs:
            if os.path.isdir(d):
                candidates.extend(glob.glob(os.path.join(d, "*cookies*.txt")))
        if not candidates:
            return None
        candidates.sort(key=os.path.getmtime, reverse=True)
        return candidates[0]

    def _nle_ready_change(self, e):
        nle_on = e.control.value
        if nle_on:
            self.video_codec.value = "Auto"
            self.audio_codec.value = "Auto"
            self.original_checkbox.value = False
            self._apply_original_state(False)
            self.tomlconfig.update(CK_ORIGINAL, False)
        self._update_codec_tooltips()
        self._update_encode_indicator()
        self.tomlconfig.update(e.control.data, e.control.value)
        self._sync_preset()
        self._preview_options_changed()
        self.page.update()

    def _codec_change(self, e):
        self.tomlconfig.update(e.control.data, e.control.value)
        self._update_codec_tooltips()
        self._update_encode_indicator()
        self._sync_preset()
        self._preview_options_changed()
        self.page.update()

    def _original_change(self, e):
        original_on = bool(e.control.value)
        logger.debug(
            "original_change: on=%r type=%s audio_only=%s",
            e.control.value,
            type(e.control.value).__name__,
            self.audio_only.value,
        )
        self._apply_original_state(original_on)
        self.tomlconfig.update(e.control.data, e.control.value)
        self._update_encode_indicator()
        self._sync_preset()
        self._preview_options_changed()
        logger.debug(
            "original_change done: video_codec.disabled=%s audio_codec.disabled=%s",
            self.video_codec.disabled,
            self.audio_codec.disabled,
        )
        self.page.update()

    def _apply_original_state(self, original_on: bool):
        color = DISABLED_COLOR if original_on else Colors.INVERSE_SURFACE
        for codec_dd in [self.video_codec, self.audio_codec]:
            codec_dd.disabled = original_on
            codec_dd.text_style = TextStyle(weight=FontWeight.BOLD, color=color)
        self.original_video_dropdown.disabled = not original_on
        self.original_audio_dropdown.disabled = not original_on

    def _update_codec_tooltips(self):
        vcodec_tooltips = {
            "Auto": gt(GF.vcodec_auto_tooltip),
        }
        acodec_tooltips = {
            "Auto": gt(GF.acodec_auto_tooltip),
        }
        self.video_codec.tooltip = vcodec_tooltips.get(self.video_codec.value or "")
        self.audio_codec.tooltip = acodec_tooltips.get(self.audio_codec.value or "")

    def _update_encode_indicator(self):
        available_codecs = None
        if self._video_formats:
            available_codecs = {v["codec"].split(".")[0] for v in self._video_formats if v.get("codec")}
        logger.debug(
            "encode_indicator: vcodec=%s available=%s formats=%d mobile=%s encode_row=%s",
            self.video_codec.value,
            available_codecs,
            len(self._video_formats),
            self._mobile,
            self._encode_row is not None,
        )
        icon, color, state, visible = determine_encode_state(
            bool(self.original_checkbox.value),
            self.video_codec.value,
            bool(self.nle_ready.value),
            available_codecs=available_codecs,
        )
        logger.debug("encode_indicator result: state=%s visible=%s", state, visible)
        if visible:
            icon_map = {"check_circle": Icons.CHECK_CIRCLE, "warning_amber": Icons.WARNING_AMBER}
            tooltip_map = {"remux": gt(GF.will_remux), "reencode": gt(GF.will_reencode)}
            self.encode_indicator.icon = icon_map[icon]
            self.encode_indicator.color = color
            self.encode_indicator.tooltip = tooltip_map[state]
            if self._encode_label:
                self._encode_label.value = tooltip_map[state]
                self._encode_label.color = color
        self.encode_indicator.visible = visible
        if self._encode_label:
            self._encode_label.visible = visible
        if self._encode_row:
            self._encode_row.visible = visible

    def _get_effective_vcodec(self) -> str:
        return get_effective_vcodec(
            bool(self.original_checkbox.value),
            self.video_codec.value,
            bool(self.nle_ready.value),
        )

    def _set_controls_enabled(self, enabled: bool):
        """Enable or disable all user-facing controls during download."""
        disabled = not enabled
        for ctrl in (
            [
                self.media_link,
                self.download_path,
                self.language_button,
                self.theme,
                self.playlist,
                self.indices,
                self.indices_selected,
                self.preset,
                self.quality,
                self.framerate,
                self.nle_ready,
                self.audio_only,
                self.song_only,
                self.subtitles,
                self.cookies,
                self.clipboard_link,
                self.video_codec,
                self.audio_codec,
                self.original_checkbox,
                self.original_video_dropdown,
                self.original_audio_dropdown,
                self.start_checkbox,
                self.end_checkbox,
            ]
            + self.start_controls
            + self.end_controls
        ):
            ctrl.disabled = disabled

    def _apply_audio_only_state(self, audio_only: bool):
        self.song_only.disabled = not audio_only
        self.nle_ready.disabled = audio_only
        color = DISABLED_COLOR if audio_only else Colors.INVERSE_SURFACE
        for video_element in [self.video_codec, self.framerate, self.quality]:
            video_element.text_style = TextStyle(weight=FontWeight.BOLD, color=color)
            video_element.disabled = audio_only
        # In audio-only mode, disable original video stream dropdown
        if audio_only:
            self.original_video_dropdown.disabled = True
        elif self.original_checkbox.value:
            self.original_video_dropdown.disabled = False

    def _audio_only_checkbox_change(self, e):
        audio_only: bool = e.control.value
        self._apply_audio_only_state(audio_only)
        if not audio_only:
            self.song_only.value = False
        self.tomlconfig.update(e.control.data, e.control.value)
        self._sync_preset()
        self._preview_options_changed()
        self.page.update()

    def _start_checkbox_change(self, e):
        start: bool = e.control.value
        for ctrl in self.start_controls:
            ctrl.disabled = not start
        if self._mobile:
            self._start_time_display.disabled = not start
        self._validate_and_update_timecodes()

    def _end_checkbox_change(self, e):
        end: bool = e.control.value
        for ctrl in self.end_controls:
            ctrl.disabled = not end
        if self._mobile:
            self._end_time_display.disabled = not end
        self._validate_and_update_timecodes()

    def _enable_download_button(self):
        self.download_disabled_reason = None
        self.download_button.tooltip = None
        self.download_button.disabled = False

    def _disable_download_button(self, tooltip_message):
        self.download_disabled_reason = tooltip_message
        self.download_button.tooltip = gt(tooltip_message)
        self.download_button.disabled = True

    def _timecode_change(self, e):
        self._validate_and_update_timecodes()

    def _validate_and_update_timecodes(self):
        valid = self._timecodes_are_valid()
        color = None if valid else "red"
        for ctrl in self.start_controls + self.end_controls:
            ctrl.border_color = color
        if not valid:
            self._disable_download_button(GF.incorrect_timestamp)
        elif not validate_url(self.media_link.value or "") and not self._queue.waiting_urls():
            self._disable_download_button(GF.invalid_url)
        else:
            self._enable_download_button()
        self._preview_options_changed()
        self.page.update()

    def _open_start_timer_picker(self, e):
        self._open_timer_picker("start")

    def _open_end_timer_picker(self, e):
        self._open_timer_picker("end")

    def _open_timer_picker(self, which: str):
        """Open a CupertinoTimerPicker in a BottomSheet for start/end timecode."""
        controls = self.start_controls if which == "start" else self.end_controls
        display = self._start_time_display if which == "start" else self._end_time_display
        # Current value in seconds
        h, m, s = (int(c.value or "0") for c in controls)
        initial_seconds = h * 3600 + m * 60 + s
        # Store last picked value so on_dismiss can apply it
        state = {"secs": initial_seconds}

        def on_change(ev):
            with contextlib.suppress(ValueError, TypeError):
                state["secs"] = int(ev.data)

        def on_dismiss(ev):
            secs = state["secs"]
            hh = secs // 3600
            mm = (secs % 3600) // 60
            ss = secs % 60
            controls[0].value = f"{hh:02d}"
            controls[1].value = f"{mm:02d}"
            controls[2].value = f"{ss:02d}"
            display.content = ft.Text(f"{hh:02d}:{mm:02d}:{ss:02d}")
            self._validate_and_update_timecodes()

        picker = ft.CupertinoTimerPicker(
            value=initial_seconds,
            second_interval=1,
            minute_interval=1,
            mode=ft.CupertinoTimerPickerMode.HOUR_MINUTE_SECONDS,
            on_change=on_change,
        )
        sheet = ft.BottomSheet(
            content=ft.Container(content=picker, height=216, padding=ft.Padding.only(top=6)),
            dismissible=True,
            on_dismiss=on_dismiss,
        )
        self.page.show_dialog(sheet)

    def _safe_update(self):
        """Call page.update() on the main thread. Safe from any thread."""
        try:
            asyncio.get_running_loop()
            # Already on the main loop - update directly
            self._resize_window()
            self.page.update()
        except RuntimeError:
            # Called from a background thread - schedule on the Flet event loop
            async def _do_update():
                self._resize_window()
                self.page.update()

            self.page.run_task(_do_update)

    def _mark_ui_dirty(self):
        """Signal the UI refresh loop. Safe to call from any thread."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._ui_dirty.set)

    def _show_status(self, message, color):
        self._error_report = None
        self.login_help_button.visible = False
        self.download_status_banner.visible = False
        self.download_status_text.value = message
        self.download_status_text.visible = True
        self._status_color_name = color
        self._apply_status_color()
        self._resize_window()

    def _apply_status_color(self):
        """Color the status line and the error banner for the current theme."""
        shades = _STATUS_COLORS_LIGHT if self.page.theme_mode == ThemeMode.LIGHT else _STATUS_COLORS_DARK
        color = shades.get(self._status_color_name, self._status_color_name)
        self.download_status_text.color = color
        self._download_error_text.color = color
        self._download_error_icon.color = color
        self.download_status_banner.bgcolor = Colors.with_opacity(0.1, color) if color else None

    def _show_error(self, report: ErrorReport):
        self._error_report = report
        # With detail to show, the clickable banner carries the message; without,
        # the plain status text does. Never both, or it shows twice.
        target = self._download_error_text if report.has_detail else self.download_status_text
        target.value = report.short_message
        self._status_color_name = report.color
        self._apply_status_color()
        self.download_status_banner.visible = report.has_detail
        self.download_status_text.visible = not report.has_detail
        self.login_help_button.visible = report.needs_login and not self._mobile
        self._resize_window()

    def _show_error_dialog(self, e):
        if not self._error_report or not self._error_report.has_detail:
            return
        detail = self._error_report.detail
        # One scroll for the whole dialog: the message to read, then the trace to copy.
        content = Column(
            controls=[
                Text(self._error_report.short_message, selectable=True),
                ft.Container(
                    content=Text(
                        detail,
                        size=12,
                        font_family="Consolas" if PLATFORM == "Windows" else "monospace",
                        selectable=True,
                    ),
                    bgcolor=Colors.SURFACE_CONTAINER_HIGHEST,
                    border_radius=8,
                    padding=10,
                ),
            ],
            spacing=12,
            scroll=ft.ScrollMode.AUTO,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )

        async def copy_to_clipboard(_e):
            await Clipboard().set(detail)

        def open_log_folder(_e):
            runtime.get_paths().open_folder(str(get_log_dir()))

        dialog = ft.AlertDialog(
            title=Text(gt(GF.notify_failed), size=20),
            content=ft.Container(content=content, width=550, height=300),
            actions=[
                ft.TextButton(gt(GF.error_copy), on_click=copy_to_clipboard),
                ft.TextButton(gt(GF.error_open_log), on_click=open_log_folder),
                ft.TextButton(gt(GF.error_close), on_click=lambda _e: self.page.pop_dialog()),
            ],
        )
        self.page.show_dialog(dialog)

    def _update_queue_badge(self):
        count = self._queue.unfinished_count()
        if count > 0:
            self.queue_button.badge = ft.Badge(label=str(count))
        else:
            self.queue_button.badge = None

    def _open_queue_dialog(self, e):
        self._queue_skipped_text.visible = False
        self._render_queue()
        self.page.show_dialog(self._queue_dialog)

    def _render_queue(self):
        """Redraw the queue list. Progress alone does not go through here (see _update_download_bar)."""
        rows: list[ft.Control] = []
        self._current_item_bar = None
        for item in self._queue.items:
            rows.append(self._queue_row(item))
        self._queue_list.controls = rows
        self._queue_empty_text.visible = not rows
        self._queue_clear_finished_button.visible = self._queue.has_finished()
        self._update_queue_badge()

    def _queue_row(self, item: QueueItem) -> ft.Control:
        icons = {
            WAITING: (Icons.SCHEDULE, Colors.ON_SURFACE_VARIANT),
            DOWNLOADING: (Icons.DOWNLOADING, Colors.PRIMARY),
            DONE: (Icons.CHECK_CIRCLE, Colors.GREEN),
            ERROR: (Icons.ERROR_OUTLINE, Colors.RED),
        }
        icon, color = icons[item.status]
        detail: ft.Control
        if item.status == DOWNLOADING:
            detail = ProgressBar(value=item.progress or None, height=4)
            self._current_item_bar = detail
        elif item.status == ERROR:
            detail = Text(
                item.message,
                size=11,
                color=Colors.RED,
                max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
                tooltip=item.message,
            )
        else:
            detail = Text(gt(GF.queue_waiting if item.status == WAITING else GF.queue_done), size=11)
        actions: list[ft.Control] = []
        if item.status == ERROR:
            actions.append(
                ft.IconButton(
                    icon=Icons.REFRESH,
                    icon_size=18,
                    tooltip=gt(GF.queue_retry),
                    on_click=lambda _e, item_id=item.id: self._retry_queue_item(item_id),
                )
            )
        if item.status != DOWNLOADING:
            actions.append(
                ft.IconButton(
                    icon=Icons.CLOSE,
                    icon_size=18,
                    tooltip=gt(GF.queue_remove),
                    on_click=lambda _e, item_id=item.id: self._remove_queue_item(item_id),
                )
            )
        # Once done, the title says more than the link.
        label = item.message if item.status == DONE and item.message else item.url
        return Row(
            controls=[
                Icon(icon, color=color, size=18),
                Column(
                    controls=[
                        Text(label, size=12, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, tooltip=item.url),
                        detail,
                    ],
                    spacing=2,
                    tight=True,
                    expand=True,
                ),
                *actions,
            ],
            spacing=6,
        )

    def _add_to_queue_clicked(self, e):
        self._add_queue_text()
        self.page.update()

    def _add_queue_text(self):
        """Queue the links typed or pasted in the dialog, one per line."""
        added, skipped = self._queue.add_text(self._queue_textfield.value or "")
        self._queue_skipped_text.visible = skipped > 0
        if added or skipped:
            self._queue_textfield.value = ""
        self._render_queue()
        self._url_validate(self.media_link.value)

    def _remove_queue_item(self, item_id: int):
        self._queue.remove(item_id)
        self._render_queue()
        self._url_validate(self.media_link.value)

    def _retry_queue_item(self, item_id: int):
        if not self._queue.retry(item_id):
            return
        self._render_queue()
        # Mid-batch, the running loop takes it. Otherwise retrying is downloading it.
        if self.cancel_button.visible:
            self.page.update()
        else:
            self._start_download(include_main=False)

    def _clear_finished_clicked(self, e):
        self._queue.clear_finished()
        self._render_queue()
        self.page.update()

    def _clear_queue_clicked(self, e):
        self._queue_textfield.value = ""
        self._queue_skipped_text.visible = False
        self._queue.clear()
        self._render_queue()
        self._url_validate(self.media_link.value)

    def _close_queue_dialog(self, e):
        # Links left in the box were meant to be queued, as with the old OK button.
        if (self._queue_textfield.value or "").strip():
            self._add_queue_text()
        self.page.pop_dialog()
        self._url_validate(self.media_link.value)

    def _history_options(self) -> dict:
        """What the history keeps of the options: enough to download again, nothing private."""
        return {
            CK_VQUALITY: self.quality.value,
            CK_FRAMERATE: self.framerate.value,
            CK_NLE_READY: bool(self.nle_ready.value),
            CK_AUDIO_ONLY: bool(self.audio_only.value),
            CK_SONG_ONLY: bool(self.song_only.value),
            CK_VCODEC: self.video_codec.value,
            CK_ACODEC: self.audio_codec.value,
            CK_ORIGINAL: bool(self.original_checkbox.value),
            CK_SUBTITLES: bool(self.subtitles.value),
            CK_PLAYLIST: bool(self.playlist.value),
        }

    def _open_history_dialog(self, e):
        self._render_history()
        self.page.show_dialog(self._history_dialog)

    def _render_history(self):
        entries = self._history.entries
        self._history_list.controls = [self._history_row(entry) for entry in entries]
        self._history_empty_text.visible = not entries
        self._history_clear_button.visible = bool(entries)

    def _history_summary(self, entry: HistoryEntry) -> str:
        options = entry.options
        when = entry.date.replace("T", " ")[:16]
        preset = matching_preset(options)
        if preset != PRESET_CUSTOM:
            what = gt(PRESET_LABELS[preset])
        elif options.get(CK_AUDIO_ONLY):
            what = gt(GF.audio_only)
        else:
            what = str(options.get(CK_VQUALITY) or "")
        return "  ·  ".join(part for part in (when, what) if part)

    def _history_row(self, entry: HistoryEntry) -> ft.Control:
        exists = os.path.isfile(entry.path)
        actions: list[ft.Control] = []
        # Desktop only, like after a download: Android cannot hand a file to another app.
        if not self._mobile:
            actions += [
                ft.IconButton(
                    icon=Icons.PLAY_CIRCLE_OUTLINE,
                    icon_size=18,
                    tooltip=gt(GF.open_file) if exists else gt(GF.history_missing),
                    disabled=not exists,
                    on_click=lambda _e, path=entry.path: runtime.get_paths().open_file(path),
                ),
                ft.IconButton(
                    icon=Icons.FOLDER_OPEN,
                    icon_size=18,
                    tooltip=gt(GF.open_folder),
                    on_click=lambda _e, entry=entry: self._show_history_entry(entry),
                ),
            ]
        actions.append(
            ft.IconButton(
                icon=Icons.REPLAY,
                icon_size=18,
                tooltip=gt(GF.history_again),
                disabled=self.cancel_button.visible,
                on_click=lambda _e, entry=entry: self._download_again(entry),
            )
        )
        return Row(
            controls=[
                Column(
                    controls=[
                        Text(
                            entry.title,
                            size=13,
                            weight=FontWeight.W_500,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            tooltip=entry.url,
                            color=None if exists else Colors.ON_SURFACE_VARIANT,
                        ),
                        Text(self._history_summary(entry), size=11, color=Colors.ON_SURFACE_VARIANT),
                    ],
                    spacing=2,
                    tight=True,
                    expand=True,
                ),
                *actions,
            ],
            spacing=2,
        )

    def _show_history_entry(self, entry: HistoryEntry):
        if os.path.isfile(entry.path):
            runtime.get_paths().reveal_file(entry.path)
        elif os.path.isdir(os.path.dirname(entry.path)):
            runtime.get_paths().open_folder(os.path.dirname(entry.path))

    def _clear_history_clicked(self, e):
        self._history.clear()
        self._render_history()
        self.page.update()

    def _restorable_options(self, options: dict) -> dict:
        """The saved options that still make sense: the file is the user's, keep what is valid."""
        allowed = {CK_VQUALITY: QUALITY, CK_FRAMERATE: FRAMERATE, CK_VCODEC: VCODECS, CK_ACODEC: ACODECS}
        restored = {}
        for key in self._preset_controls():
            if key not in options:
                continue
            value = options[key]
            if key in allowed:
                if value in allowed[key]:
                    restored[key] = value
            elif isinstance(value, bool):
                restored[key] = value
        # The original streams were picked for that one video, from its own list:
        # they cannot be picked again blind. Back to the converted streams.
        if CK_ORIGINAL in restored:
            restored[CK_ORIGINAL] = False
        return restored

    def _download_again(self, entry: HistoryEntry):
        """Put the link back with the options it was downloaded with, and download it."""
        if self.cancel_button.visible:
            return
        self.page.pop_dialog()
        options = entry.options
        self._apply_options(self._restorable_options(options))
        if isinstance(options.get(CK_SUBTITLES), bool):
            self.subtitles.value = options[CK_SUBTITLES]
            self.tomlconfig.update(CK_SUBTITLES, options[CK_SUBTITLES])
        if isinstance(options.get(CK_PLAYLIST), bool) and options[CK_PLAYLIST] != bool(self.playlist.value):
            self.playlist.value = options[CK_PLAYLIST]
            self.tomlconfig.update(CK_PLAYLIST, options[CK_PLAYLIST])
            self.indices.value = False
            self.indices.disabled = not self.playlist.value
            self.tomlconfig.update(CK_INDICES, False)
            self._index_change()
        self.media_link.value = entry.url
        self._url_validate(entry.url)
        if not self.download_button.disabled:
            self._start_download(include_main=True)

    def _download_clicked(self, event):
        self._start_download(include_main=True)

    def _start_download(self, include_main: bool):
        """Download the link in the field (unless include_main is False) and the waiting queue."""
        has_main_url = include_main and validate_url(self.media_link.value or "")
        # A link downloaded is never offered from the clipboard again.
        if has_main_url:
            self.tomlconfig.update(CK_LAST_OFFERED_LINK, self.media_link.value)
        self.open_folder_button.visible = False
        self.open_file_button.visible = False
        self._last_files = []
        if not has_main_url and not self._queue.waiting_urls():
            self._show_status(gt(GF.unsupported_url), "yellow")
            self.page.update()
            return
        self._include_main = has_main_url
        self._set_controls_enabled(False)
        self.download_button.disabled = True
        self.cancel_button.disabled = False
        self.cancel_button.visible = True
        self._preparing = True
        self._show_status(gt(GF.preparing), Colors.ON_SURFACE_VARIANT)
        self.download_progress.visible = True
        self.process_progress.visible = True
        self._resize_window()
        self._ui_dirty.clear()
        self._download_done.clear()
        self._cancel_requested.clear()
        self.page.update()
        self.page.run_task(self._run_download_async)

    def _next_item(self, standalone: QueueItem | None) -> QueueItem | None:
        if standalone is not None and standalone.status == WAITING:
            return standalone
        return self._queue.next_waiting()

    async def _run_download_async(self):
        from core.config_types import DownloadConfig

        self._loop = asyncio.get_running_loop()
        ui_task = asyncio.create_task(self._ui_refresh_loop())
        main_url = self.media_link.value if self._include_main and validate_url(self.media_link.value) else None
        # Finished items of an earlier batch make way for this one. History keeps them.
        self._queue.clear_finished()
        # The link in the field joins the queue, first, when there is a queue to join:
        # it then shows in the list like the rest. Alone, it stays out of the list.
        standalone: QueueItem | None = None
        if main_url and self._queue.waiting_urls():
            if not self._queue.is_pending(main_url):
                self._queue.add(main_url, front=True)
        elif main_url:
            standalone = QueueItem(main_url)
        self._render_queue()
        error_occurred = False
        cancel_token = _AppCancelToken(self._cancel_requested)
        progress_cb = _AppProgressCallback(self)
        status_cb = _AppStatusCallback(self)
        downloaded: list[DownloadedFile] = []
        last_report: ErrorReport | None = None
        ydl_opts = self._gen_ydl_opts()
        browser = ydl_opts.get("cookiesfrombrowser", ["chrome"])[0].capitalize()
        try:
            ydl, cookie_error = await asyncio.to_thread(_open_ydl, ydl_opts, status_cb)
        except Exception as e:
            report = build_error_report(e, browser)
            logger.error(report.short_message)
            self._show_error(report)
            self._notify_end([], report)
            self._download_done.set()
            self._ui_dirty.set()
            await ui_task
            self._reset_after_download()
            return
        target_vcodec = self._get_effective_vcodec()
        history_options = self._history_options()
        done_count = 0
        previous_host = None
        # Items are taken one at a time, not listed up front: links added, removed or
        # retried while the batch runs are taken into account.
        while not cancel_token.is_cancelled():
            item = self._next_item(standalone)
            if item is None:
                break
            host = urlparse(item.url).hostname
            # Back to back requests to one host draw rate limiting: breathe in between.
            if done_count and host == previous_host:
                await asyncio.sleep(2)
                # The queue may have changed meanwhile: take whatever is next now.
                item = self._next_item(standalone)
                if item is None or cancel_token.is_cancelled():
                    break
                host = urlparse(item.url).hostname
            previous_host = host
            total = done_count + 1 + len(self._queue.waiting_urls()) - (item is not standalone)
            self._queue.start(item)
            self._current_item = item
            self._render_queue()
            self.download_progress_bar.value = 0
            self.process_progress_bar.value = 0
            self._download_counter = f"({done_count + 1}/{total})" if total > 1 else ""
            self.download_progress_text.value = gt(GF.download)
            self.process_progress_text.value = gt(GF.process)
            self.download_last_update = datetime.now()
            self.process_last_update = datetime.now()
            self.download_progress_percent = 0
            self.process_progress_percent = 0
            self._preparing = total == 1
            if total > 1:
                self._show_status(f"{done_count + 1}/{total}: {item.url}", Colors.ON_SURFACE_VARIANT)
            self._ui_dirty.set()
            config = DownloadConfig(
                url=item.url,
                audio_only=bool(self.audio_only.value),
                target_vcodec=target_vcodec,
                ff_path=sys_vars.FF_PATH,
                ydl_opts=ydl_opts,
            )
            try:
                files = await asyncio.to_thread(download, ydl, config, cancel_token, progress_cb)
                downloaded += files
                self._history.add(files, history_options)
                self._queue.finish(item, files[0].title if len(files) == 1 else "")
            except Exception as e:
                report = build_error_report(e, browser)
                if cookie_error and report.needs_login:
                    # The login was needed after all: say why it was not there.
                    report = replace(build_error_report(cookie_error, browser), should_break=False, needs_login=True)
                logger.error(report.short_message)
                self._show_error(report)
                last_report = report
                error_occurred = True
                if cancel_token.is_cancelled():
                    self._queue.put_back(item)
                else:
                    self._queue.fail(item, report.short_message)
                if report.should_break:
                    break
            finally:
                self._current_item = None
                done_count += 1
                self._render_queue()
                self._ui_dirty.set()
        if not error_occurred:
            logger.info("All downloads completed")
            self._show_status(gt(GF.dl_finish), "green")
            self._show_file_actions(downloaded)
        self._notify_end(downloaded, last_report)
        self._render_queue()
        ydl.close()
        self._download_done.set()
        self._ui_dirty.set()  # Wake refresh loop for clean exit
        await ui_task
        self._reset_after_download()

    async def _ui_refresh_loop(self):
        """Coalesce dirty signals from the download thread and flush at ~5 Hz."""
        while not self._download_done.is_set():
            await self._ui_dirty.wait()
            self._ui_dirty.clear()
            if self._download_done.is_set():
                break
            self.page.update()
            await asyncio.sleep(0.2)
        # Final flush
        self._ui_dirty.clear()
        self.page.update()

    def _reset_after_download(self):
        self._set_controls_enabled(True)
        self._apply_audio_only_state(bool(self.audio_only.value))
        self._apply_original_state(bool(self.original_checkbox.value))
        self.original_checkbox.disabled = bool(self.playlist.value)
        self.indices.disabled = not self.playlist.value
        self.indices_selected.disabled = not self.indices.value
        for ctrl in self.start_controls:
            ctrl.disabled = not self.start_checkbox.value
        for ctrl in self.end_controls:
            ctrl.disabled = not self.end_checkbox.value
        if self._mobile:
            self._start_time_display.disabled = not self.start_checkbox.value
            self._end_time_display.disabled = not self.end_checkbox.value
        self.cancel_button.disabled = True
        self.cancel_button.visible = False
        self.download_button.disabled = False
        self.download_progress_bar.value = 0
        self.process_progress_bar.value = 0
        self.download_progress.visible = False
        self.process_progress.visible = False
        self.download_progress_text.value = gt(GF.download)
        self.process_progress_text.value = gt(GF.process)
        self._download_counter = ""
        self._resize_window()
        self.page.update()

    def _show_file_actions(self, files: list[DownloadedFile]):
        """Offer to open what a download made. One file opens; several are shown in their folder."""
        self._last_files = files
        self.open_folder_button.visible = True
        self.open_file_button.visible = len(files) == 1

    def _open_file_clicked(self, e):
        if self._last_files and os.path.isfile(self._last_files[-1].path):
            runtime.get_paths().open_file(self._last_files[-1].path)

    def _open_folder_clicked(self, e):
        if self._last_files and os.path.isfile(self._last_files[-1].path):
            runtime.get_paths().reveal_file(self._last_files[-1].path)
        else:
            runtime.get_paths().open_folder(self.download_path_text.value)

    def _on_window_event(self, e):
        if e.type == ft.WindowEventType.FOCUS:
            self._window_focused = True
            self.offer_clipboard_link()
        elif e.type == ft.WindowEventType.BLUR:
            self._window_focused = False

    def _notify_end(self, files: list[DownloadedFile], report: ErrorReport | None):
        """A system notification for a download that ended while the user was elsewhere.

        Desktop only (see utils/notify.py), and never for a cancel: the user was here.
        """
        if self._mobile or self._window_focused or self._cancel_requested.is_set():
            return
        if report is not None:
            title, body = gt(GF.notify_failed), report.short_message
        elif len(files) == 1:
            title, body = gt(GF.notify_done), files[0].title or os.path.basename(files[0].path)
        elif files:
            title, body = gt(GF.notify_done), gt(GF.notify_done_many).format(count=len(files))
        else:
            title, body = gt(GF.notify_done), gt(GF.dl_finish)
        notify(PLATFORM, title, body)

    def _cancel_clicked(self, e):
        self._cancel_requested.set()
        self.cancel_button.disabled = True
        self.page.update()

    def build_gui(self):
        if self._mobile:
            options_rows = [
                Row(controls=[self.preset]),
                Row(controls=[self.nle_ready]),
                Row(controls=[self.quality, self.framerate]),
                Row(controls=[self.audio_only, self.song_only]),
            ]
        else:
            options_rows = [
                Row(controls=[self.preset]),
                Row(controls=[self.nle_ready, self.quality, self.framerate]),
                Row(controls=[self.audio_only, self.song_only]),
            ]
        controls: list[ft.Control] = [
            Row(
                controls=[
                    self.language_button,
                    self.theme,
                    Row(controls=[self.history_button, self.version_number], spacing=4, tight=True),
                ],
                alignment=MainAxisAlignment.SPACE_BETWEEN,
            ),
            Row(controls=[self.media_link, self.queue_button]),
            self.video_preview,
            Row(controls=[self.download_path_text, self.download_path]),
            *options_rows,
            self.advanced_section,
            Row(
                controls=[
                    self.download_button,
                    self.cancel_button,
                    self.download_status_text,
                    self.login_help_button,
                    *([] if self._mobile else [self.open_file_button, self.open_folder_button]),
                ]
            ),
            self.download_status_banner,
            self.download_progress,
            self.process_progress,
        ]
        if self._mobile:
            self.page.on_app_lifecycle_state_change = self._on_lifecycle_change
            self.page.padding = 0
            self.page.add(
                ft.SafeArea(
                    content=Column(controls=controls, scroll=ft.ScrollMode.AUTO, expand=True),
                    minimum_padding=12,
                    expand=True,
                )
            )
        else:
            self.page.window.on_event = self._on_window_event
            # The window grows to fit what it shows, but never past the screen: on a
            # short screen (or the UI tests' fixed 700 px), Advanced open overflowed
            # the page. Scroll instead; nothing to scroll when it all fits.
            self.page.scroll = ft.ScrollMode.AUTO
            self.page.add(*controls)

    def check_for_update(self):
        """On Android, say so when a newer release is out. See core/update_check.py.

        In the background, so a slow or absent network never delays the window, and
        at most once per new version: "Ignore" remembers the version it dismissed.
        """
        options = self.tomlconfig.config[USER_OPTIONS]
        if not options.get(CK_CHECK_UPDATES, True):
            return

        def run():
            version = newer_release(APP_VERSION)
            if version and version != options.get(CK_SKIPPED_VERSION, ""):
                self.page.run_task(self._show_update_banner, version)

        threading.Thread(target=run, daemon=True).start()

    async def _show_update_banner(self, version: str):
        def ignore(e):
            self.tomlconfig.update(CK_SKIPPED_VERSION, version)
            self.page.pop_dialog()

        # The link opens in the browser, which downloads the APK and hands it to the
        # system installer. Same signing key as the installed app, so it updates in
        # place and the settings stay.
        self.page.show_dialog(
            ft.Banner(
                leading=Icon(Icons.SYSTEM_UPDATE),
                content=Text(gt(GF.update_available).format(version=version)),
                actions=[
                    ft.TextButton(gt(GF.update_ignore), on_click=ignore),
                    ft.TextButton(
                        gt(GF.update_download), url=LATEST_APK_URL, on_click=lambda e: self.page.pop_dialog()
                    ),
                ],
            )
        )

    def load_config(self):
        options = self.tomlconfig.config[USER_OPTIONS]
        self._current_language_name = options[CK_LANGUAGE]
        self.language_button.content = self._language_label(self._current_language_name)
        set_current_language(self._current_language_name)
        self._is_dark = options[CK_THEME]
        self._theme_switch.value = self._is_dark
        self.download_path_text.value = options[CK_DEST_FOLDER]
        self.playlist.value = options[CK_PLAYLIST]
        self.indices.value = options[CK_INDICES]
        self.nle_ready.value = options[CK_NLE_READY]
        self.original_checkbox.value = options.get(CK_ORIGINAL, False)
        self.video_codec.value = options[CK_VCODEC]
        self.quality.value = options[CK_VQUALITY]
        self.framerate.value = options[CK_FRAMERATE]
        self.audio_codec.value = options[CK_ACODEC]
        self.audio_only.value = options[CK_AUDIO_ONLY]
        self.song_only.value = options[CK_SONG_ONLY]
        self.subtitles.value = options[CK_SUBTITLES]
        self.cookies.value = options[CK_COOKIES]
        self._proxy_field.value = options.get(CK_PROXY, "")
        self.check_updates.value = options.get(CK_CHECK_UPDATES, True)
        self.clipboard_link.value = options.get(CK_CLIPBOARD_LINK, True)
        self._update_login_help_hint()
        self.preset.value = self._current_preset()
        self.indices.disabled = not self.playlist.value
        self.indices_selected.disabled = not self.indices.value
        self.original_checkbox.disabled = self.playlist.value or not self._video_formats
        self._apply_audio_only_state(self.audio_only.value)
        self._apply_original_state(self.original_checkbox.value)
        self._change_attribute_based_on_theme(self._is_dark)
        self._refresh_labels()
        self._index_change()
        self._update_encode_indicator()
        self.page.update()


def videodl_fletgui(page: Page):
    icon_path = os.path.join(os.path.dirname(__file__), "..", "icon.ico")
    if os.path.isfile(icon_path):
        page.window.icon = icon_path
    videodl_app = VideodlApp(page)
    videodl_app.build_gui()
    videodl_app.load_config()
    videodl_app.offer_clipboard_link()


def _patch_flet_macos_bundle():
    """Patch the Flet.app bundle to use video-dl's icon and identity on macOS.

    The patched bundle is placed in a dedicated directory so that macOS icon
    caching (keyed on the bundle path) never shows a stale Flet icon.
    We then set FLET_VIEW_PATH so Flet picks up our bundle instead of the
    default one.
    """
    import plistlib
    import shutil

    import flet_desktop.version

    version = flet_desktop.version.version
    view_dir = Path.home() / ".flet" / "client" / "video-dl-view"
    patched_app = view_dir / "video-dl.app"

    # Already patched for this Flet version?
    stamp_file = view_dir / ".patched-version"
    if patched_app.exists() and stamp_file.exists():
        try:
            if stamp_file.read_text().strip() == version:
                os.environ["FLET_VIEW_PATH"] = str(view_dir)
                return
        except OSError:
            pass

    # Clean previous patch
    if view_dir.exists():
        shutil.rmtree(view_dir)
    view_dir.mkdir(parents=True, exist_ok=True)

    # Ensure Flet.app is extracted in the default location
    flet_dir = Path.home() / ".flet" / "client" / f"flet-desktop-{version}"
    original_app = flet_dir / "Flet.app"
    if not original_app.exists():
        bin_dir = flet_desktop.get_package_bin_dir()
        tar_file = os.path.join(bin_dir, "flet-macos.tar.gz")
        if os.path.exists(tar_file):
            import tarfile

            from flet.utils import safe_tar_extractall

            flet_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(str(tar_file), "r:gz") as tar_arch:
                safe_tar_extractall(tar_arch, str(flet_dir))

    if not original_app.exists():
        return

    # Copy to our dedicated directory
    shutil.copytree(original_app, patched_app, symlinks=True)

    # Remove Assets.car - it contains Flutter's compiled AppIcon which macOS
    # reads in priority over AppIcon.icns.
    assets_car = patched_app / "Contents" / "Resources" / "Assets.car"
    if assets_car.exists():
        assets_car.unlink()

    # Patch icon - check both dev layout and PyInstaller bundle
    icon_path = os.path.join(os.path.dirname(__file__), "..", "icon.icns")
    if not os.path.isfile(icon_path):
        icon_path = os.path.join(getattr(sys, "_MEIPASS", ""), "icon.icns")
    if os.path.isfile(icon_path):
        dest_icon = patched_app / "Contents" / "Resources" / "AppIcon.icns"
        shutil.copy2(icon_path, dest_icon)

    # Patch Info.plist
    plist_path = patched_app / "Contents" / "Info.plist"
    with open(plist_path, "rb") as f:
        pl = plistlib.load(f)
    pl["CFBundleIdentifier"] = "com.kenshin.video-dl.view"
    pl["CFBundleName"] = "video-dl"
    pl["CFBundleDisplayName"] = "video-dl"
    pl["CFBundleIconFile"] = "AppIcon.icns"
    pl.pop("CFBundleIconName", None)
    with open(plist_path, "wb") as f:
        plistlib.dump(pl, f)

    # Rename inner bundle dir from Flet.app if needed (already named video-dl.app)

    # Re-sign
    subprocess.run(
        ["codesign", "-s", "-", "--force", "--all-architectures", "--timestamp", "--deep", str(patched_app)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Write version stamp
    stamp_file.write_text(version)

    # Point Flet to our patched bundle
    os.environ["FLET_VIEW_PATH"] = str(view_dir)


def videodl_gui():
    if PLATFORM == "Darwin":
        _patch_flet_macos_bundle()
    ft.run(videodl_fletgui, assets_dir="assets")


def _videodl_fletgui_mobile(page: Page):
    videodl_app = VideodlApp(page, mobile=True)
    videodl_app.build_gui()
    videodl_app.load_config()
    videodl_app.offer_clipboard_link()
    videodl_app.check_for_update()
    # A link shared to video-dl from another app lands in the link field (Android).
    from gui import share_target

    share_target.attach(page, videodl_app)


def videodl_gui_android():
    """Android entry point - fullscreen, no window sizing, no macOS patching."""
    ft.run(_videodl_fletgui_mobile, assets_dir="assets")
