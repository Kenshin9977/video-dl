import hashlib
import sys
from unittest.mock import MagicMock, patch

import pytest

from updater import client


@pytest.fixture
def velopack(monkeypatch):
    fake = MagicMock()
    fake.UpdateManager.return_value.get_current_version.return_value = "2.5.0"
    monkeypatch.setitem(sys.modules, "velopack", fake)
    monkeypatch.delenv(client.SOURCE_OVERRIDE, raising=False)
    return fake


class TestDownloadUpdate:
    def test_downloads_a_newer_version_without_installing_it(self, velopack):
        manager = velopack.UpdateManager.return_value
        manager.check_for_updates.return_value.TargetFullRelease.Version = "2.6.0"

        assert client.download_update() == "2.6.0"
        manager.download_updates.assert_called_once_with(manager.check_for_updates.return_value)
        # Installing closes the app, and the user may be in the middle of a download.
        manager.apply_updates_and_restart.assert_not_called()
        manager.apply_updates_and_exit.assert_not_called()

    def test_nothing_newer(self, velopack):
        manager = velopack.UpdateManager.return_value
        manager.check_for_updates.return_value = None

        assert client.download_update() is None
        manager.download_updates.assert_not_called()

    @pytest.mark.parametrize("step", ["UpdateManager", "check_for_updates", "download_updates"])
    def test_a_failure_at_any_step_is_not_fatal(self, velopack, step):
        target = velopack if step == "UpdateManager" else velopack.UpdateManager.return_value
        getattr(target, step).side_effect = Exception("no network")

        assert client.download_update() is None

    def test_reads_the_github_releases(self, velopack):
        client.download_update()

        velopack.GithubSource.assert_called_once_with(client.RELEASES_URL)
        velopack.UpdateManager.assert_called_once_with(velopack.GithubSource.return_value)

    def test_pre_releases_only_when_asked(self, velopack, monkeypatch):
        monkeypatch.setenv(client.SOURCE_OVERRIDE, "prerelease")
        client.download_update()
        velopack.GithubSource.assert_called_once_with(client.RELEASES_URL, None, True)


class TestDamagedPackage:
    @pytest.fixture
    def package(self, tmp_path, monkeypatch):
        monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
        package = tmp_path / "Library/Caches/velopack/video-dl/packages/video-dl-2.6.0-full.nupkg"
        package.parent.mkdir(parents=True)
        package.write_bytes(b"app")
        return package

    def _release(self, package, content):
        return MagicMock(FileName=package.name, SHA256=hashlib.sha256(content).hexdigest().upper())

    def test_a_damaged_one_is_deleted_on_macos(self, package):
        with patch("sys.platform", "darwin"):
            client._drop_damaged_package("video-dl", self._release(package, b"what was published"))
        assert not package.exists()

    def test_a_good_one_is_kept(self, package):
        with patch("sys.platform", "darwin"):
            client._drop_damaged_package("video-dl", self._release(package, b"app"))
        assert package.exists()

    def test_the_other_systems_are_left_to_velopack(self, package):
        with patch("sys.platform", "win32"):
            client._drop_damaged_package("video-dl", self._release(package, b"what was published"))
        assert package.exists()


class TestStartVelopack:
    def test_runs_in_the_packaged_app(self, velopack):
        with patch.object(client, "FROZEN", True):
            client.start_velopack()
        velopack.App.return_value.run.assert_called_once_with()

    def test_a_failure_does_not_stop_the_app(self, velopack):
        velopack.App.return_value.run.side_effect = Exception("broken")
        with patch.object(client, "FROZEN", True):
            client.start_velopack()

    def test_does_nothing_from_source(self, velopack):
        client.start_velopack()
        velopack.App.assert_not_called()


class TestStoreEdition:
    def test_the_marker_turns_every_update_step_off(self, velopack, tmp_path):
        (tmp_path / "STORE_EDITION").touch()
        with (
            patch.object(client, "FROZEN", True),
            patch("sys.executable", str(tmp_path / "video-dl.exe")),
            patch("threading.Thread") as thread,
        ):
            assert client.is_store_edition()
            client.start_velopack()
            client.update_in_background()
        velopack.App.assert_not_called()
        thread.assert_not_called()
