"""Prove that the packaged app updates itself, on the OS this runs on.

    python tools/prove_update.py --app dist/video-dl --vpk vpk --work some/empty/dir

Packs the built app twice, installs the older package, and opens the real window:
  1. the old version opens and downloads the new one
  2. the next launch is the new version, and opens
  3. a feed with a damaged package leaves the app opening
  4. so does a downloaded package damaged before it is installed
  5. which is then downloaded again, and installed

3 and 4 are the ones that matter most. An update that is missed can be sent again; an
app that no longer opens cannot be reached, which is what tufup did to 2.4.4.

Everything happens in --work, under a package id of its own, so an installed video-dl
is left alone. Needs psutil and, on Linux, a display.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil

PACK_ID = "video-dl-update-test"
SOURCE = "VIDEO_DL_UPDATE_SOURCE"
OPENED = "encode_indicator result"  # logged once the window's controls are laid out


class Proof:
    def __init__(self, app: Path, vpk: str, work: Path):
        self.app, self.vpk, self.work = app.resolve(), vpk, work.resolve()
        self.feed, self.home, self.target = self.work / "feed", self.work / "home", self.work / "installed"
        self.home.mkdir(parents=True)
        for folder in ("AppData/Local", "AppData/Roaming", "tmp"):
            (self.home / folder).mkdir(parents=True)
        self.log = self.home / ".videodl" / "logs" / "videodl.log"
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            LOCALAPPDATA=str(self.home / "AppData/Local"),
            APPDATA=str(self.home / "AppData/Roaming"),
            **{SOURCE: str(self.feed)},
        )

    def pack(self, version: str) -> None:
        main_exe = "video-dl.exe" if sys.platform == "win32" else "video-dl"
        icon = {"win32": "icon.ico", "darwin": "icon.icns"}.get(sys.platform, "icon.png")
        command = [self.vpk, "--yes", "--skip-updates", "pack", "--packId", PACK_ID, "--packVersion", version]
        command += ["--packDir", str(self.app), "--mainExe", main_exe, "--outputDir", str(self.feed), "--icon", icon]
        if sys.platform == "win32":
            command += ["--shortcuts", ""]
        subprocess.run(command, check=True)

    def install(self) -> Path:
        """Install from what a user would download. Returns what to launch."""
        if sys.platform == "win32":
            setup = next(self.feed.glob("*Setup.exe"))
            subprocess.run([setup, "--silent", "--installto", self.target], env=self.env, check=True, timeout=120)
            return self.target / "current" / "video-dl.exe"
        self.target.mkdir()
        if sys.platform == "darwin":
            # ditto, not zipfile: the bundle has symlinks and executable bits.
            subprocess.run(["ditto", "-x", "-k", next(self.feed.glob("*Portable.zip")), self.target], check=True)
            return next(self.target.glob("*.app")) / "Contents" / "MacOS" / "video-dl"
        image = self.target / "video-dl.AppImage"
        shutil.copy2(next(self.feed.glob("*.AppImage")), image)
        image.chmod(0o755)
        return image

    def ours(self) -> list[psutil.Process]:
        """Every process this test started, the ones Velopack restarted included."""
        found = []
        for process in psutil.process_iter():
            try:
                if process.pid != os.getpid() and process.environ().get(SOURCE) == str(self.feed):
                    found.append(process)
            except (psutil.Error, OSError):
                continue
        return found

    def close(self) -> None:
        for _ in range(5):
            running = self.ours()
            if not running:
                return
            for process in running:
                try:
                    process.kill()
                except psutil.Error:
                    continue
            psutil.wait_procs(running, timeout=5)
        raise SystemExit(f"could not close {self.ours()}")

    def launch(self, exe: Path, *expected: str, timeout: int = 150) -> str:
        """Open the app, wait until its log holds every `expected`, close it."""
        self.log.unlink(missing_ok=True)
        with (self.work / "output.txt").open("a") as output:
            subprocess.Popen([exe, "--debug"], env=self.env, stdout=output, stderr=output, cwd=self.work)
        text, deadline = "", time.time() + timeout
        while time.time() < deadline:
            text = self.log.read_text(encoding="utf-8", errors="replace") if self.log.exists() else ""
            if all(line in text for line in expected):
                # Logged and then died is not open.
                time.sleep(3)
                alive = [p.name() for p in self.ours()]
                self.close()
                if not alive:
                    raise SystemExit(f"the app logged {expected} and then quit:\n{text}")
                return text
            time.sleep(1)
        self.close()
        missing = [line for line in expected if line not in text]
        raise SystemExit(f"never logged {missing} in {timeout} s:\n{text}\n{(self.work / 'output.txt').read_text()}")

    def packages(self) -> list[Path]:
        """Downloaded packages waiting to be installed."""
        roots = [self.target, self.home, Path("/var/tmp"), Path.home() / "Library/Caches/velopack"]
        return [p for root in roots if root.exists() for p in root.rglob(f"{PACK_ID}*.nupkg")]

    def run(self) -> None:
        self.pack("90.0.1")
        exe = self.install()
        self.pack("90.0.2")

        self.launch(exe, "Installed version: 90.0.1", "Update downloaded: 90.0.2", OPENED)
        print("PASS 1: the old version opened and downloaded the new one", flush=True)

        self.launch(exe, "Installed version: 90.0.2", "No update available", OPENED)
        print("PASS 2: the next launch was the new version, and it opened", flush=True)

        self.pack("90.0.3")
        full = next(self.feed.glob("*90.0.3*full.nupkg"))
        good = full.read_bytes()
        for package in self.feed.glob("*90.0.3*.nupkg"):
            package.write_bytes(b"\0" * package.stat().st_size)
        self.launch(exe, "Installed version: 90.0.2", "Update check failed", OPENED)
        print("PASS 3: a damaged feed left the app opening", flush=True)

        # Damaged after the download was checked, where only the install can notice.
        for package in self.feed.glob("*90.0.3*delta.nupkg"):
            package.unlink()
        full.write_bytes(good)
        self.launch(exe, "Update downloaded: 90.0.3", OPENED)
        waiting = [p for p in self.packages() if "90.0.3" in p.name]
        if not waiting:
            raise SystemExit(f"no downloaded package to damage among {self.packages()}")
        for package in waiting:
            self.damage(package)
        self.launch(exe, "Installed version: 90.0.2", "Update downloaded: 90.0.3", OPENED)
        print("PASS 4: a damaged download left the app opening", flush=True)

        self.launch(exe, "Installed version: 90.0.3", "No update available", OPENED)
        print("PASS 5: it downloaded the update again, and installed it", flush=True)

    @staticmethod
    def damage(package: Path) -> None:
        """Overwrite a stretch in the middle, as a bad disk would.

        The index at the end survives, so Velopack still reads the version and does try
        to install it. A valid package without the app in it would be installed as is:
        the contents are checked when downloaded, and only for corruption after that.
        """
        size = package.stat().st_size
        with package.open("r+b") as f:
            f.seek(size // 4)
            f.write(os.urandom(size // 4))

    def uninstall(self) -> None:
        self.close()
        update = self.target / "Update.exe"
        if sys.platform == "win32" and update.exists():
            subprocess.run([update, "--uninstall", "--silent"], env=self.env, timeout=90, check=False)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--vpk", default="vpk")
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    if args.work.exists() and any(args.work.iterdir()):
        raise SystemExit(f"{args.work} is not empty")
    proof = Proof(args.app, args.vpk, args.work)
    try:
        proof.run()
    finally:
        proof.uninstall()


if __name__ == "__main__":
    main()
