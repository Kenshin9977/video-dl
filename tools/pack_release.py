"""Pack the built app with Velopack into the files a release publishes, for this OS.

    python tools/pack_release.py --app dist/video-dl --vpk vpk --out release [--delta-from-latest] [vpk options]

Options it does not know go to `vpk pack` as they are: that is how the signing gets in.

Besides the downloads, a release carries what installed copies update from: the
packages (.nupkg) and the feed (releases.<os>.json), which names them. Both are read
by name, so they keep the names Velopack gives them.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from version import __version__  # noqa: E402

REPO_URL = "https://github.com/Kenshin9977/video-dl"
# Never change it: it is what ties an installed copy to its updates, and on Windows it
# names the install folder, %LOCALAPPDATA%\<id>. Plain "video-dl" is taken there: that
# folder holds ffmpeg and the cookies, and an uninstall deletes the install folder.
PACK_ID = "Kenshin9977.video-dl"

# sys.platform: (channel, runtime, main executable, icon, {what vpk names it: what users download})
PLATFORMS = {
    "win32": (
        "win",
        "win-x64",
        "video-dl.exe",
        "icon.ico",
        {"*-Setup.exe": "video-dl-windows-setup.exe", "*-Portable.zip": "video-dl-windows-portable.zip"},
    ),
    "darwin": ("osx", "osx-arm64", "video-dl", "icon.icns", {"*-Portable.zip": "video-dl-macos-app.zip"}),
    "linux": ("linux", "linux-x64", "video-dl", "icon.png", {"*.AppImage": "video-dl-linux"}),
}


def only_version(feed: dict, version: str) -> dict:
    """The feed without the previous release, which vpk lists too when it made a delta.

    Each release answers for its own packages: the older one is not among its files.
    """
    return {**feed, "Assets": [asset for asset in feed["Assets"] if asset["Version"] == version]}


def collect(packed: Path, out: Path, channel: str, downloads: dict[str, str], version: str) -> None:
    """Move what gets published from vpk's output into `out`. Anything missing is an error."""
    out.mkdir(parents=True, exist_ok=True)
    for pattern, name in downloads.items():
        found = list(packed.glob(pattern))
        if len(found) != 1:
            raise SystemExit(f"expected one {pattern}, got {found}")
        shutil.move(found[0], out / name)

    feed = only_version(json.loads((packed / f"releases.{channel}.json").read_text(encoding="utf-8-sig")), version)
    if not any(asset["Type"] == "Full" for asset in feed["Assets"]):
        raise SystemExit(f"no full package for {version} in the feed: {feed}")
    for asset in feed["Assets"]:
        shutil.move(packed / asset["FileName"], out / asset["FileName"])
    (out / f"releases.{channel}.json").write_text(json.dumps(feed), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--vpk", default="vpk")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--delta-from-latest", action="store_true", help="also make a small update from the last release"
    )
    args, vpk_options = parser.parse_known_args()

    channel, runtime, main_exe, icon, downloads = PLATFORMS[sys.platform]
    with tempfile.TemporaryDirectory() as folder:
        packed = Path(folder)
        if args.delta_from_latest:
            command = [args.vpk, "--skip-updates", "download", "github", "--repoUrl", REPO_URL]
            # Without it users download the whole app instead: slower, not broken. That is
            # also the normal case for the first release packed this way.
            if subprocess.run([*command, "--channel", channel, "--outputDir", packed], check=False).returncode:
                print("::warning::no previous package to make a small update from")
        command = [args.vpk, "--yes", "--skip-updates", "pack", "--packId", PACK_ID, "--packVersion", __version__]
        command += [
            "--packTitle",
            "video-dl",
            "--packAuthors",
            "Kenshin9977",
            "--channel",
            channel,
            "--runtime",
            runtime,
        ]
        command += ["--packDir", args.app, "--mainExe", main_exe, "--icon", ROOT / icon, "--outputDir", packed]
        if sys.platform == "linux":
            command += ["--categories", "AudioVideo;Network"]
        if sys.platform == "darwin":
            # The .pkg needs an installer certificate of its own; the DMG does the job.
            command += ["--noInst"]
        subprocess.run([*command, *vpk_options], check=True)
        collect(packed, args.out, channel, downloads, __version__)
    for path in sorted(args.out.iterdir()):
        print(f"{path.stat().st_size:>12}  {path.name}")


if __name__ == "__main__":
    main()
