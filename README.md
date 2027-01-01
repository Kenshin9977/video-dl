# video-dl

**English** · [Français](README.fr.md)

A desktop and Android app that puts a window in front of [yt-dlp](https://github.com/yt-dlp/yt-dlp): paste a link, pick what you want, download. It downloads from every site yt-dlp supports, and it hands you a file your video editor will actually open.

[![CI](https://github.com/Kenshin9977/video-dl/actions/workflows/ci.yml/badge.svg)](https://github.com/Kenshin9977/video-dl/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Kenshin9977/video-dl)](https://github.com/Kenshin9977/video-dl/releases/latest)

<p align="center">
<img src="assets/screenshot-en.png" width="420" alt="video-dl on Windows">
</p>

## Download

| Windows | macOS | Linux | Android |
|:-------:|:-----:|:-----:|:-------:|
| [Installer](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-windows-setup.exe) | [video-dl-macos.dmg](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-macos.dmg) | [video-dl-linux](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-linux) | [video-dl-arm64-v8a.apk](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-arm64-v8a.apk) |

On Windows the installer adds Start Menu and desktop shortcuts. If you would rather not install, the portable version on the [releases page](https://github.com/Kenshin9977/video-dl/releases/latest) runs on its own.

Every [release](https://github.com/Kenshin9977/video-dl/releases) is here. The app updates itself: new versions are downloaded while you use it and installed the next time it opens.

## What it needs

**Windows** and **Android**: nothing. FFmpeg, aria2c and QuickJS are fetched on first launch (Windows) or shipped inside the APK.

**Linux**: install `ffmpeg` (which brings `ffprobe`) from your package manager. For Intel QuickSync, add `intel-mediasdk` (apt) or `intel-media-sdk` (pacman).

**macOS**: `brew install ffmpeg`.

## What it does

- **Downloads from anything yt-dlp supports.** [The list](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) is long.
- **Picks up the link you just copied.** When the link field is empty and you come back to the window (or start the app), a link from the clipboard fills it. Never over what you typed, never the same link twice; it can be turned off in Advanced.
- **Hands you an editable file.** *NLE Ready* remuxes the video when the codec is already one your editor likes, which is instant and lossless, and re-encodes only when it has to. Hardware encoders (NVENC, QuickSync, AMF, VideoToolbox) are detected and used instead of your CPU.
- **Presets** for the usual cases: *For editing* (NLE Ready, 1080p), *Music* (audio only, no conversion), *Best quality* (the highest resolution, left as downloaded). Change an option by hand and it says *Custom*. The choice is remembered.
- **Picks the quality you asked for**, and the closest one below when it does not exist.
- **Shows what you are about to get** as soon as you paste a link: thumbnail, title, length, and the size the quality you picked will weigh (with `~` when the site only gives an estimate). Change the quality and the size follows, without asking the site again.
- **Audio only**, in the codec of your choice. *Song only* goes further and cuts the non-music parts out, using SponsorBlock.
- **Cuts a range**, with a start and an end timecode.
- **Whole playlists**, or the exact items you name.
- **Videos that need a login**, using the cookies from your browser. When a download fails for want of one, a *Login help* button shows up next to the error and walks you through it (it is also in Advanced, next to *Login from*). On Windows, Chrome 127+ encrypts its cookie store so that only Chrome can read it: export a `cookies.txt` and hand it to the app, or use Firefox or Edge, which it can read directly.
- **Subtitles**, and a proxy if you need one.
- **Tells you when it is done.** A system notification when a download finishes or fails while the window is in the background (Windows, macOS, and Linux with `notify-send`), and buttons to open the file or show it in its folder.
- **Several links at a time**: the `+` button opens the queue. Paste one link or many, and each shows where it stands (waiting, downloading with its progress, done, or failed with the reason), with a button to remove it or retry it. Links added while a batch runs join it.
- **History**: the clock button at the top lists the last 100 downloads, with their date and options. Open a file, show it in its folder, or download it again with the same options. Kept on this device only, without cookies, proxy or passwords.
- **Share to video-dl on Android.** From the YouTube app, a browser or any app with a *Share* button, pick video-dl: it opens, or comes back to the front, with the link already in the field. Words around the link are left out.
- Downloads run through **aria2c** over several connections, and both bars, the download and the processing one, actually move.
- English, French and German. Light and dark.

## Under the hood

Upstream yt-dlp from PyPI, pinned to an exact version. No fork.

yt-dlp reports no progress while FFmpeg runs or while aria2c downloads. Four extensions in this repository add it (`core/ytdlp_patch.py`, `core/ffmpegfd_progress.py`, `core/aria2c_progress.py`, `core/vk_extractor.py`), on yt-dlp's own extension points. A hook that stops applying costs a progress bar, never a download. CI checks each hook against the installed yt-dlp, and the packaged binary refuses to build if one no longer applies.

The Android share sheet entry is a Flet user extension, `extensions/videodl-share-target`: a small Flutter plugin that `flet build apk` links in (see `[tool.flet.android]` in `pyproject.toml`), and that hands the shared text to `gui/share_target.py`. CI reads the manifest of the built APK and fails if the entry is missing.

yt-dlp bumps are opened, tested and released automatically.

## Build from source

Needs Python >= 3.12, [uv](https://docs.astral.sh/uv/), and ffmpeg on your PATH.

```bash
git clone https://github.com/Kenshin9977/video-dl.git
cd video-dl
uv sync --extra dev

uv run python main.py            # run it
uv run python main.py --debug    # with logs
uv run pytest                    # the tests
```

Package it:

```bash
uv run pyinstaller specs/Windows-video-dl.spec   # or macOS-, or Linux-
```

## Code signing

The Windows binary is Authenticode-signed and timestamped with a Certum Open Source Code Signing certificate. The certificate never touches CI: the build streams the binary to a signing host over SSH, and the release refuses to publish if Windows does not report the signature as valid.

The APK is signed with a release key, and the build reads the signature back out of the finished APK and refuses to publish unless its fingerprint is the pinned one. Android has no certificate authority — every APK is self-signed — so there is nothing to buy from Certum here, and reputation attaches to the signing key itself. Which is why Play Protect greets a first install with *Play Protect has never seen this developer before*: it is a statement about the key's age, not about the app. Tap *More details → Install anyway*. The warning goes away only for apps on the Play Store, and the Play Store does not accept apps that download videos from YouTube.

- Committers, reviewers and approvers: [Kenshin9977](https://github.com/Kenshin9977)

## Privacy

This program sends nothing anywhere, except what you ask it to: fetching the video at the URL you gave it, and checking for its own updates.

## Built with

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [FFmpeg](https://github.com/yt-dlp/FFmpeg-Builds)
- [aria2](https://aria2.github.io/)
- [Flet](https://flet.dev/)
- [Velopack](https://velopack.io), for installing and updating the app
