import sys
from pathlib import Path

import pytest

from updater import previous_install as old


@pytest.fixture
def install(tmp_path, monkeypatch):
    """The folder 2.5.0 installs, its registry entry, and an uninstaller that works."""
    folder = tmp_path / "Programs" / "video-dl"
    folder.mkdir(parents=True)
    for name in ("video-dl.exe", "root.json", "unins000.exe", "unins000.dat"):
        (folder / name).write_bytes(b"old")
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    registry = {(old._KEY, "InstallLocation"): str(folder), (old._SHELL_FOLDERS, "Desktop"): str(desktop)}
    monkeypatch.setattr(old, "_read_registry", lambda key, name: registry.get((key, name)))
    monkeypatch.setattr("sys.executable", str(tmp_path / "Kenshin9977.video-dl" / "current" / "video-dl.exe"))

    def uninstall(command, **_):
        assert Path(command[0]) == folder / "unins000.exe"
        for entry in folder.iterdir():
            entry.unlink()
        folder.rmdir()
        (desktop / "video-dl.lnk").unlink(missing_ok=True)
        del registry[old._KEY, "InstallLocation"]

    monkeypatch.setattr(old.subprocess, "run", uninstall)
    return folder, desktop / "video-dl.lnk"


def test_removes_it_and_keeps_the_new_shortcut(install):
    folder, shortcut = install
    content = b"L\0" + r"C:\Users\me\AppData\Local\Kenshin9977.video-dl\video-dl.exe".encode("utf-16-le")
    shortcut.write_bytes(content)

    assert old.remove()
    assert not folder.exists()
    assert shortcut.read_bytes() == content


def test_a_shortcut_to_the_old_copy_goes_with_it(install):
    _, shortcut = install
    shortcut.write_bytes(rb"C:\Users\me\AppData\Local\Programs\video-dl\video-dl.exe")

    assert old.remove()
    assert not shortcut.exists()


@pytest.mark.parametrize("name", ["holiday.mp4", "STORE_EDITION"])
def test_a_folder_holding_anything_else_is_left_alone(install, name):
    folder, _ = install
    (folder / name).write_bytes(b"not ours")

    assert not old.remove()
    assert (folder / name).exists()
    assert (folder / "video-dl.exe").exists()


def test_a_running_copy_is_left_for_later(install, monkeypatch):
    folder, _ = install
    monkeypatch.setattr(old, "is_running", lambda exe: True)

    assert not old.remove()
    assert (folder / "video-dl.exe").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_knows_a_running_program():
    assert old.is_running(Path(sys.executable))


@pytest.mark.parametrize("installed", [True, False])
def test_a_portable_copy_removes_nothing(monkeypatch, installed):
    calls = []
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(old, "FROZEN", True)
    monkeypatch.setattr(old, "is_store_edition", lambda: False)
    monkeypatch.setattr(old, "installed_by_velopack", lambda: installed)
    monkeypatch.setattr(old, "remove", lambda: calls.append(1))

    old.remove_previous_install()
    assert bool(calls) is installed
