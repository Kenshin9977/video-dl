import json

import pytest

from tools.pack_release import collect

DOWNLOADS = {"*-Setup.exe": "video-dl-windows-setup.exe"}


@pytest.fixture
def packed(tmp_path):
    """What vpk leaves behind when it also made a delta from the previous release."""
    folder = tmp_path / "packed"
    folder.mkdir()
    assets = [
        {"Version": "2.6.0", "Type": "Full", "FileName": "app-2.6.0-full.nupkg"},
        {"Version": "2.6.0", "Type": "Delta", "FileName": "app-2.6.0-delta.nupkg"},
        {"Version": "2.5.9", "Type": "Full", "FileName": "app-2.5.9-full.nupkg"},
    ]
    for asset in assets:
        (folder / asset["FileName"]).write_bytes(b"package")
    (folder / "app-win-Setup.exe").write_bytes(b"setup")
    # .NET writes a byte order mark, which json does not accept.
    (folder / "releases.win.json").write_text(json.dumps({"Assets": assets}), encoding="utf-8-sig")
    return folder


def test_publishes_this_version_only(packed, tmp_path):
    out = tmp_path / "out"
    collect(packed, out, "win", DOWNLOADS, "2.6.0")

    assert {p.name for p in out.iterdir()} == {
        "video-dl-windows-setup.exe",
        "app-2.6.0-full.nupkg",
        "app-2.6.0-delta.nupkg",
        "releases.win.json",
    }
    feed = json.loads((out / "releases.win.json").read_text(encoding="utf-8"))
    assert {asset["Version"] for asset in feed["Assets"]} == {"2.6.0"}


def test_a_missing_download_fails(packed, tmp_path):
    (packed / "app-win-Setup.exe").unlink()
    with pytest.raises(SystemExit, match=r"Setup\.exe"):
        collect(packed, tmp_path / "out", "win", DOWNLOADS, "2.6.0")


def test_a_feed_without_this_version_fails(packed, tmp_path):
    """Installed copies would see no update, and nothing else would say so."""
    with pytest.raises(SystemExit, match="no full package"):
        collect(packed, tmp_path / "out", "win", DOWNLOADS, "2.7.0")
