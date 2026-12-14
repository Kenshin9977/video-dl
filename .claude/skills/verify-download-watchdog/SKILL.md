---
name: verify-download-watchdog
description: Model check the download watchdog in core/download.py (worker thread, 120 s stall timeout, per-attempt stop signal, cancel, retries, IPv4 retry) with TLA+/TLC. Use before and after any change to _extract_with_retries, _wait_for_attempt_to_end, _kill_new_children, _StallDetector, download(), create_ydl's hooks, core/callbacks.attempt_abort, aria2c_progress._download_with_progress or _wait_watching_file, or how the GUI cancels a download.
---

# Verify the download watchdog

`core/download.py:_extract_with_retries` runs each attempt of `ydl.extract_info` in a daemon worker thread and watches it from the calling thread. Tests check pieces of it; `verification/download_watchdog/DownloadWatchdog.tla` models how the worker, the stall timeout, a cancel, the stop signal and the retries interleave, and TLC checks every interleaving.

## What is checked

One call to `download()` for one URL, `MAX_RETRIES = 3`, on two platforms: `posix` (pgrep exists, `_kill_new_children` kills) and `windows` (no pgrep, `_get_child_pids` returns `set()`, nothing is ever killed that way).

| Property | In plain words | Harm when broken |
|---|---|---|
| `OneAttemptAtATime` | Two attempts of the same download never run at once. | Two threads share one YoutubeDL and two aria2c write the same file. |
| `NothingDownloadsAfterReturn` | Once `download()` has returned or raised, no aria2c keeps downloading (a hooked one after a cancel is allowed: its next progress hook stops it). | The app says "cancelled" or "failed" while a download keeps running and writing in the background. |
| `WatchdogKillsOnlyWedged` | The stall watchdog stops only an attempt that has stopped progressing. | A healthy download is killed after 120 s and retried until `DownloadTimeout`. |
| `TypeOK` | Sanity of the model's variables. | A modeling error. |

How the code keeps them, and what the model leans on:

- Each attempt gets its own `threading.Event`, set as `core.callbacks.attempt_abort` in the worker thread's copy of the context. `_download_with_progress`, `_wait_for_rpc` and `_wait_watching_file` (core/aria2c_progress.py) check it every `_RPC_POLL_INTERVAL` and kill aria2c in `except Exception`; `_stop_if_attempt_aborted`, a progress and postprocessor hook added in `create_ydl`, stops native downloads. This works without pgrep.
- aria2c with no RPC server is never waited on blind: `_wait_watching_file` runs the progress hooks on every change of the file's size or modification time, so the watchdog sees a healthy download and a cancel reaches it.
- After the watchdog fires, `_wait_for_attempt_to_end` waits for the thread to end before any retry; past `ABORT_GRACE` it raises `DownloadTimeout` instead of retrying.

Model phases: `extracting` (log lines tick, no hook, no child), `hooked` (aria2c with RPC or native: hooks every poll), `blind` (aria2c without RPC, file changing: hooks on each change), `wedged` (file no longer changing: no hook, no tick). Every phase with a child checks the stop signal.

Assumption, named `StoppingInTime` in the model: a worker with a child that has been told to stop ends within `CANCEL_JOIN` and `ABORT_GRACE`, because it checks the signal every 0.1 s. Anything else may outlast them. If a change makes a phase with a child stop checking the signal, this assumption is false: update the model, do not keep the assumption.

## Run it

```
python verification/download_watchdog/check.py
```

Needs Java 11+ on PATH. The first run fetches TLC (tla2tools.jar, pinned to v1.8.0 by SHA-256) into a user cache; set `TLA2TOOLS_JAR` to use another copy. About 10 seconds. Exit 0 means every result matches `KNOWN_FINDINGS` in `check.py` (empty: every property holds). Exit 1 means a property broke, or a recorded finding no longer shows.

For a chart of the states, or a counterexample as its shortest path in plain words, read the results with the `/statechart` skill on `DownloadWatchdog.tla`, with the constants `check.py` writes (`CanKillChildren`, `MaxRetries`).

`verification/download_watchdog/reproduce_on_real_code.py` runs the same interleavings on the real code with real child processes standing in for aria2c (about 15 s, any OS). Every line should end in "ok".

## History: the four findings this fixed

Found at `b24bab7`, all through an aria2c with no RPC server, waited on with `process.communicate()`: no hook ran, so neither a cancel nor the watchdog could see it.

1. `windows / OneAttemptAtATime`: 120 s silent, nothing killed (no pgrep), `t.is_alive()` still true, retried: up to three aria2c on one file, then `DownloadTimeout` with them still running.
2. `windows / NothingDownloadsAfterReturn`: cancel raised `DownloadCancelled`, nothing killed, the download kept going.
3. `posix / NothingDownloadsAfterReturn`: cancel during extraction (no child to kill yet), the thread then started a blind aria2c after the cancel.
4. `posix / WatchdogKillsOnlyWedged`: a blind aria2c still downloading was killed as hung after 120 s.

Each fix was seen to matter: in the model, removing the stop signal breaks `NothingDownloadsAfterReturn` on both platforms; removing the wait before a retry breaks `OneAttemptAtATime` on Windows; not counting file changes as activity breaks `WatchdogKillsOnlyWedged` on both. `tests/test_download.py::TestStoppingAnAttempt` and `tests/test_aria2c_progress.py::TestWithoutRpc` fail on the same code mutations.

## Coverage and sync

Sync commit: `b24bab7`, plus the uncommitted watchdog fix on the branch `verify-download-watchdog`. When that fix lands, set `SYNC_COMMIT` in `check.py` and this line to the commit that contains it. Until then `check.py` warns that `core/download.py` and `core/aria2c_progress.py` changed; the model describes that change.

| Model action | Code |
|---|---|
| `StartAttempt` | `_extract_with_retries`, top of the `for attempt` loop: cancel check, `stall.tick()`, `children_before`, `abort = threading.Event()` in a copy of the context, `t.start()`, `watchdog_fired = False` |
| `WatchSeesCancel`, `CancelJoinEnds` | the `while t.is_alive()` loop, cancel branch: `abort.set()`, `_kill_new_children`, `t.join(timeout=CANCEL_JOIN)`, `raise DownloadCancelled` |
| `WatchSeesStall` | same loop, stall branch: `watchdog_fired = True`, `abort.set()`, `_kill_new_children`, `_wait_for_attempt_to_end` |
| `DrainEnds`, `DrainSeesCancel`, `DrainGivesUp` | `_wait_for_attempt_to_end`: thread ended / cancel / past `ABORT_GRACE` |
| `WatchSeesDone`, `Evaluate`, `Retry` | after the loop: `(watchdog_fired and (error or not result)) or (error and stall.is_stalled())` retry, `YtdlpDownloadCancelled`, `is_bot_check` + `force_ipv4`, `raise exc`, `return`, `raise DownloadTimeout` |
| `Victims`, `KillNewChildren` | `_kill_new_children`, `_get_child_pids` (pgrep) |
| `StallTimeoutPasses` | `_StallDetector.is_stalled`, `STALL_TIMEOUT`; ticks from `tick_on_progress` (progress hook) and `_YdlUiLogger.debug` |
| `ExtractionEnds`, `AbortSeen`, `RpcLost`, `Wedges`, `DownloadEnds` | `core/aria2c_progress.py`: `_raise_if_aborted` before Popen, `_wait_for_rpc`, `_download_with_progress` (ConnectionError fallback, idle shutdown), `_wait_watching_file`; `core/download.py:_stop_if_attempt_aborted` |
| `HookSeesCancel` | `gui/app.py:_update_download_bar` raises `YtdlpDownloadCancelled` |
| `UserCancels` | `gui/app.py:_cancel_clicked` sets `_cancel_requested` |

Not covered: the batch loop in `gui/app.py:_run_download_async` (one YoutubeDL across URLs), post-processing in `core/encode.py`, the backoff durations, ffmpeg downloads through `FFmpegFD` (stopped only by hooks and, on posix, pgrep), Android, and an install where `aria2c_progress.install()` found yt-dlp moved (then yt-dlp's own blind wait is back).

## When a check fails or the code changed

1. `git diff <sync commit> -- core/download.py core/aria2c_progress.py core/callbacks.py gui/app.py` and read the changes against the table above.
2. If the change was intended, update `DownloadWatchdog.tla` so each action still matches its code, keeping the comments pointing at real names. Do not touch the properties to make them pass.
3. Run `check.py`. A `BROKEN` is either a bug the change introduced or a model that no longer matches the code. Walk the printed steps in the real code; for a doubt, adapt `reproduce_on_real_code.py` to the path and run it.
4. A real bug stays a finding: add the pair to `KNOWN_FINDINGS`, report it with the steps, and do not change the product code unless asked.
5. Only after confirming that the model describes the code at the new commit, move the sync commit forward in both `check.py` (`SYNC_COMMIT`) and this file.
