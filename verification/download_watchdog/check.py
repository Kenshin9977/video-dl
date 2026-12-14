"""Model check the download watchdog (DownloadWatchdog.tla) with TLC.

    python verification/download_watchdog/check.py

Runs every property on both platform models and compares the result with
KNOWN_FINDINGS below. Exit 0: every result is as recorded. Exit 1: a property
broke that was not broken before, or a known finding no longer shows (the code
or the model changed; see .claude/skills/verify-download-watchdog/SKILL.md).

Needs Java 11+ on PATH. TLC itself is fetched once, pinned by hash.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SPEC = HERE / "DownloadWatchdog.tla"

TLC_VERSION = "v1.8.0"
TLC_URL = f"https://github.com/tlaplus/tlaplus/releases/download/{TLC_VERSION}/tla2tools.jar"
TLC_SHA256 = "a44d1d017b5f3c3c3e55434793e4ab35e740d08f3da2327b4733a184f90ed8b6"

# The commit at which the model was last confirmed to describe the covered code.
SYNC_COMMIT = "b24bab7"
COVERED = [
    "core/download.py",  # download, create_ydl hooks, _extract_with_retries, _wait_for_attempt_to_end, _kill_new_children
    "core/callbacks.py",  # attempt_abort, attempt_aborted
    "core/aria2c_progress.py",  # _download_with_progress, _wait_for_rpc, _wait_watching_file
    "gui/app.py",  # _update_download_bar (raises on cancel), _cancel_clicked, _run_download_async
]

PLATFORMS = {
    "posix": "TRUE",  # macOS, Linux: pgrep exists, so _kill_new_children kills
    "windows": "FALSE",  # no pgrep: _get_child_pids returns set(), nothing is killed
}
MAX_RETRIES = 3  # MAX_RETRIES in core/download.py

PROPERTIES = ["TypeOK", "OneAttemptAtATime", "NothingDownloadsAfterReturn", "WatchdogKillsOnlyWedged"]

# (platform, property) pairs that fail on the code at SYNC_COMMIT. Each is a real
# bug, reported, not fixed. Remove a pair only when the code is fixed and the
# property passes. Never weaken a property or the model to empty this set.
# Empty since the fix that gave each attempt its own stop signal and stopped
# waiting on aria2c blind; the four findings it fixed are in the skill.
KNOWN_FINDINGS: set[tuple[str, str]] = set()

PLAIN = {
    "Initial predicate": "download() is called",
    "StartAttempt": "an attempt starts its worker thread (or the loop sees the cancel and raises)",
    "WatchSeesCancel": "the watching loop sees the cancel and tells the attempt to stop",
    "WatchSeesStall": "the watching loop sees 120 s without activity and tells the attempt to stop",
    "WatchSeesDone": "the watching loop sees the worker thread has finished",
    "Evaluate": "the loop decides: retry, raise, or return",
    "DrainEnds": "the stopped attempt's thread has ended",
    "DrainSeesCancel": "the user cancels while the stopped attempt winds down",
    "CancelJoinEnds": "the loop raises DownloadCancelled",
    "DrainGivesUp": "the stopped attempt outlasts ABORT_GRACE: DownloadTimeout, no retry",
    "AbortSeen": "a downloader loop sees its attempt's stop signal and kills aria2c",
    "ExtractionEnds": "a worker finishes extracting: it starts a download, or raises",
    "HookSeesCancel": "a progress hook sees the cancel and the worker stops",
    "RpcLost": "aria2c's RPC is lost; the worker keeps downloading, watching the file",
    "Wedges": "the file aria2c writes stops changing",
    "DownloadEnds": "a worker's download ends by itself",
    "UserCancels": "the user presses Cancel",
    "StallTimeoutPasses": "120 s pass with no tick",
}


def tlc_jar() -> Path:
    override = os.environ.get("TLA2TOOLS_JAR")
    if override:
        return Path(override)
    cache = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "video-dl-verify"
    jar = cache / f"tla2tools-{TLC_VERSION}.jar"
    if not jar.exists():
        cache.mkdir(parents=True, exist_ok=True)
        print(f"Fetching TLC {TLC_VERSION} into {jar}")
        tmp = jar.with_suffix(".part")
        urllib.request.urlretrieve(TLC_URL, tmp)
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if digest != TLC_SHA256:
            tmp.unlink()
            sys.exit(f"TLC download hash mismatch: got {digest}, expected {TLC_SHA256}")
        tmp.replace(jar)
    return jar


def stale_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", SYNC_COMMIT, "--", *COVERED],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ["(git diff failed: cannot tell)"]
    return out.split()


def run_tlc(java: str, jar: Path, platform: str, prop: str, workdir: Path) -> tuple[bool, str]:
    cfg = workdir / f"{platform}-{prop}.cfg"
    cfg.write_text(
        f"CONSTANTS\n    CanKillChildren = {PLATFORMS[platform]}\n    MaxRetries = {MAX_RETRIES}\n"
        f"SPECIFICATION Spec\nINVARIANT {prop}\n"
    )
    shutil.copy(SPEC, workdir / SPEC.name)
    proc = subprocess.run(
        [
            java,
            "-XX:+UseParallelGC",
            "-cp",
            str(jar),
            "tlc2.TLC",
            "-deadlock",
            "-workers",
            "1",
            "-cleanup",
            "-metadir",
            str(workdir / f"states-{platform}-{prop}"),
            "-config",
            cfg.name,
            SPEC.name,
        ],
        cwd=workdir,
        capture_output=True,
        text=True,
    )
    out = proc.stdout + proc.stderr
    if "violated" in out:
        return False, out
    if "Model checking completed. No error has been found." in out:
        return True, out
    sys.exit(f"TLC did not finish on {platform}/{prop}:\n{out}")


def story(out: str) -> list[str]:
    """The counterexample as numbered steps, in the code's words."""
    lines = []
    for m in re.finditer(r"^State (\d+): <([^>]*?)(?: line [^>]*)?>\n((?:/\\ .*\n?)+)", out, re.M):
        n, action, body = m.groups()
        values = dict(re.findall(r"/\\ (\w+) = (.*)", body))
        name, _, arg = action.partition("(")
        who = f" (worker of attempt {arg.rstrip(')')})" if arg else ""
        lines.append(
            f"  {n}. {PLAIN.get(name, name)}{who}"
            f"   [attempt {values.get('attempt')}, watcher {values.get('pc')}, workers {values.get('phase')},"
            f" cancel {values.get('cancel')}]"
        )
    return lines


def main() -> int:
    java = shutil.which("java")
    if not java:
        sys.exit("Java 11+ is needed on PATH to run TLC.")
    jar = tlc_jar()

    stale = stale_files()
    if stale:
        print(f"WARNING: covered code changed since sync commit {SYNC_COMMIT}: {', '.join(stale)}")
        print("         Re-read it against DownloadWatchdog.tla before trusting this result.\n")

    unexpected = []
    with tempfile.TemporaryDirectory() as tmp:
        for platform in PLATFORMS:
            for prop in PROPERTIES:
                ok, out = run_tlc(java, jar, platform, prop, Path(tmp))
                known = (platform, prop) in KNOWN_FINDINGS
                if ok:
                    verdict = "holds" if not known else "HOLDS NOW, but recorded as a finding"
                else:
                    verdict = "BROKEN (known finding)" if known else "BROKEN (new)"
                print(f"{platform:8} {prop:28} {verdict}")
                if not ok:
                    print("\n".join(story(out)))
                if ok == known:
                    unexpected.append((platform, prop))
    if unexpected:
        print(f"\nUnexpected results: {unexpected}")
        return 1
    print("\nEvery result is as recorded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
