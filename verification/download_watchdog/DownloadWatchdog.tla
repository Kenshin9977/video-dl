------------------------------ MODULE DownloadWatchdog ------------------------------
(***************************************************************************)
(* One call to core.download.download() for one URL.                      *)
(*                                                                         *)
(* _extract_with_retries (core/download.py) runs each attempt of           *)
(* ydl.extract_info in a worker thread and watches it from the calling     *)
(* thread: it polls with t.join(timeout=WATCH_POLL), stops the attempt on  *)
(* a cancel, stops it and retries when _StallDetector has seen no activity *)
(* for STALL_TIMEOUT, and retries once over IPv4 after a bot check.        *)
(*                                                                         *)
(* Each attempt has its own stop signal (core.callbacks.attempt_abort, set *)
(* in the worker thread's context). Every downloader loop checks it on     *)
(* each poll. Killing child processes is a best effort on top, and only    *)
(* where pgrep exists.                                                     *)
(*                                                                         *)
(* A worker thread that the watching thread stops waiting for is not       *)
(* stopped: it is a daemon thread and keeps running, which is why old      *)
(* workers stay in the model.                                              *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets

CONSTANTS
    CanKillChildren, \* _get_child_pids works: pgrep exists (macOS, Linux). Windows has no pgrep: FALSE.
    MaxRetries       \* MAX_RETRIES in core/download.py

Attempts == 1..MaxRetries

(* What a worker thread (one attempt) is doing.                             *)
(*  "idle"       not started                                                *)
(*  "extracting" extract_info resolving the page. Log lines reach           *)
(*               _YdlUiLogger.debug, which ticks the watchdog. No progress  *)
(*               hook fires and no downloader loop runs, so neither a       *)
(*               cancel nor the stop signal is seen yet. No child process.  *)
(*  "hooked"     the download, with progress hooks firing on every poll:    *)
(*               aria2c with its RPC server (_download_with_progress) or    *)
(*               yt-dlp's native downloader. Ticks the watchdog. Sees the   *)
(*               GUI cancel (_update_download_bar) and the stop signal      *)
(*               (_raise_if_aborted, _stop_if_attempt_aborted).             *)
(*  "blind"      aria2c with no RPC server to ask (none allocated, never    *)
(*               came up, lost mid-way): _wait_watching_file. The file is   *)
(*               changing, and each change runs the progress hooks: ticks   *)
(*               and sees a cancel. Checks the stop signal every poll.      *)
(*  "wedged"     the same aria2c with the file no longer changing. No hook, *)
(*               no tick: what the watchdog is for. Still checks the stop   *)
(*               signal every poll.                                         *)
(*  "done"       the thread has returned or raised.                         *)
Live     == {"extracting", "hooked", "blind", "wedged"}
HasChild == {"hooked", "blind", "wedged"}
Ticking  == {"extracting", "hooked", "blind"}

Terminal == {"returned", "failed", "cancelled", "timeout"}

VARIABLES
    phase,          \* [Attempts -> phase of that attempt's worker thread]
    outcome,        \* [Attempts -> "none" | "ok" | "error" | "bot" | "hook_cancel" | "stopped"]
    childBorn,      \* [Attempts -> the attempt during which its aria2c child started, 0 if none]
    abort,          \* [Attempts -> that attempt's stop signal is set]
    attempt,        \* the loop variable of _extract_with_retries, 1-based
    pc,             \* where the watching thread is
    watchdogFired,  \* watchdog_fired in _extract_with_retries, for the current attempt
    stalled,        \* stall.is_stalled()
    cancel,         \* the GUI's _cancel_requested event
    ipv4,           \* ydl.params["source_address"] set by force_ipv4
    healthyKilled   \* the watchdog has stopped an aria2c that was still downloading

vars == <<phase, outcome, childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

Init ==
    /\ phase = [i \in Attempts |-> "idle"]
    /\ outcome = [i \in Attempts |-> "none"]
    /\ childBorn = [i \in Attempts |-> 0]
    /\ abort = [i \in Attempts |-> FALSE]
    /\ attempt = 1
    /\ pc = "top"
    /\ watchdogFired = FALSE
    /\ stalled = FALSE
    /\ cancel = FALSE
    /\ ipv4 = FALSE
    /\ healthyKilled = FALSE

-----------------------------------------------------------------------------
(* The watching thread: _extract_with_retries.                              *)

(* Top of the for loop: `if cancel.is_cancelled(): raise DownloadCancelled`, *)
(* then stall.tick(), children_before, a fresh abort Event in a copy of the *)
(* context, t.start(), watchdog_fired = False.                              *)
StartAttempt ==
    /\ pc = "top"
    /\ IF cancel
          THEN /\ pc' = "cancelled"
               /\ UNCHANGED <<phase, stalled, watchdogFired>>
          ELSE /\ phase' = [phase EXCEPT ![attempt] = "extracting"]
               /\ stalled' = FALSE
               /\ watchdogFired' = FALSE
               /\ pc' = "poll"
    /\ UNCHANGED <<outcome, childBorn, abort, attempt, cancel, ipv4, healthyKilled>>

(* _kill_new_children(children_before): SIGTERM every child that is not in   *)
(* the snapshot taken at the top of this attempt. With no pgrep it finds    *)
(* none. A killed aria2c makes its thread raise.                            *)
Victims == IF CanKillChildren
              THEN {i \in Attempts : phase[i] \in HasChild /\ childBorn[i] >= attempt}
              ELSE {}

KillNewChildren ==
    LET v == Victims IN
    /\ phase' = [i \in Attempts |-> IF i \in v THEN "done" ELSE phase[i]]
    /\ outcome' = [i \in Attempts |-> IF i \in v THEN "error" ELSE outcome[i]]

(* while t.is_alive(): ... if cancel.is_cancelled(): abort.set(), kill,      *)
(* t.join(timeout=CANCEL_JOIN), raise DownloadCancelled.                    *)
WatchSeesCancel ==
    /\ pc = "poll"
    /\ phase[attempt] \in Live
    /\ cancel
    /\ abort' = [abort EXCEPT ![attempt] = TRUE]
    /\ KillNewChildren
    /\ pc' = "cancelJoin"
    /\ UNCHANGED <<childBorn, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* ... if stall.is_stalled(): watchdog_fired = True, abort.set(), kill,      *)
(* _wait_for_attempt_to_end(t, cancel, url).                                *)
WatchSeesStall ==
    /\ pc = "poll"
    /\ phase[attempt] \in Live
    /\ ~cancel
    /\ stalled
    /\ watchdogFired' = TRUE
    /\ abort' = [abort EXCEPT ![attempt] = TRUE]
    /\ healthyKilled' = (healthyKilled \/ phase[attempt] \in {"hooked", "blind"})
    /\ KillNewChildren
    /\ pc' = "draining"
    /\ UNCHANGED <<childBorn, attempt, stalled, cancel, ipv4>>

(* The thread finished on its own: the while loop exits.                    *)
WatchSeesDone ==
    /\ pc = "poll"
    /\ phase[attempt] = "done"
    /\ pc' = "evaluate"
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* _wait_for_attempt_to_end: wait while t.is_alive(), then `break` out of    *)
(* the watching loop.                                                       *)
DrainEnds ==
    /\ pc = "draining"
    /\ phase[attempt] = "done"
    /\ pc' = "evaluate"
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* _wait_for_attempt_to_end, cancel.is_cancelled(): t.join(CANCEL_JOIN),     *)
(* raise DownloadCancelled.                                                 *)
DrainSeesCancel ==
    /\ pc = "draining"
    /\ phase[attempt] \in Live
    /\ cancel
    /\ pc' = "cancelJoin"
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* The t.join(timeout=CANCEL_JOIN) before raise DownloadCancelled: it      *)
(* raises whether or not the thread has ended. Assumed: a worker with a      *)
(* child that has been told to stop ends within the join, since every phase *)
(* with a child checks the stop signal each _RPC_POLL_INTERVAL. Any other   *)
(* thread may still be running when it raises.                              *)
StoppingInTime == phase[attempt] \in HasChild /\ abort[attempt]

CancelJoinEnds ==
    /\ pc = "cancelJoin"
    /\ ~StoppingInTime
    /\ pc' = "cancelled"
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* _wait_for_attempt_to_end past ABORT_GRACE: raise DownloadTimeout instead  *)
(* of retrying. Same assumption: a worker with a child that was told to     *)
(* stop never outlasts the grace period; anything else may.                 *)
DrainGivesUp ==
    /\ pc = "draining"
    /\ phase[attempt] \in Live
    /\ ~StoppingInTime
    /\ pc' = "timeout"
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* `continue` to the next attempt, after time.sleep(backoff). After the last *)
(* attempt the for loop ends: raise DownloadTimeout.                        *)
Retry ==
    IF attempt = MaxRetries
       THEN /\ pc' = "timeout"
            /\ UNCHANGED attempt
       ELSE /\ attempt' = attempt + 1
            /\ pc' = "top"

(* After the while loop, the thread has ended:                              *)
(*   if (watchdog_fired and (error or not result)) or                      *)
(*      (error and stall.is_stalled()): retry                               *)
(*   if error: YtdlpDownloadCancelled -> raise DownloadCancelled            *)
(*             bot check, not retried yet, no source_address -> IPv4, retry *)
(*             else raise                                                    *)
(*   return result                                                           *)
Evaluate ==
    /\ pc = "evaluate"
    /\ LET w == attempt IN
       IF (watchdogFired /\ outcome[w] # "ok") \/ (outcome[w] \notin {"none", "ok"} /\ stalled)
          THEN /\ Retry
               /\ UNCHANGED ipv4
       ELSE IF outcome[w] \in {"hook_cancel", "stopped"}
          THEN /\ pc' = "cancelled"
               /\ UNCHANGED <<attempt, ipv4>>
       ELSE IF outcome[w] = "bot" /\ ~ipv4
          THEN /\ ipv4' = TRUE
               /\ Retry
       ELSE IF outcome[w] \in {"error", "bot"}
          THEN /\ pc' = "failed"
               /\ UNCHANGED <<attempt, ipv4>>
       ELSE /\ pc' = "returned"
            /\ UNCHANGED <<attempt, ipv4>>
    /\ UNCHANGED <<phase, outcome, childBorn, abort, watchdogFired, stalled, cancel, healthyKilled>>

-----------------------------------------------------------------------------
(* Worker threads. Any started thread moves, including ones the watching    *)
(* thread has stopped waiting for.                                          *)

Finish(i, o) ==
    /\ phase' = [phase EXCEPT ![i] = "done"]
    /\ outcome' = [outcome EXCEPT ![i] = o]

(* extract_info resolved the page and hands the file to a downloader. An    *)
(* attempt already told to stop raises before starting aria2c               *)
(* (_raise_if_aborted at the top of _download_with_progress, or the native  *)
(* downloader's first hook). Otherwise: with hooks, without RPC, or an      *)
(* aria2c that hangs at once. Or extraction raises before any of that.      *)
ExtractionEnds(i) ==
    /\ phase[i] = "extracting"
    /\ \/ /\ abort[i]
          /\ Finish(i, "stopped")
          /\ UNCHANGED childBorn
       \/ /\ ~abort[i]
          /\ \E p \in {"hooked", "blind", "wedged"} : phase' = [phase EXCEPT ![i] = p]
          /\ childBorn' = [childBorn EXCEPT ![i] = attempt]
          /\ UNCHANGED outcome
       \/ /\ \E o \in {"error", "bot"} : Finish(i, o)
          /\ UNCHANGED childBorn
    /\ UNCHANGED <<abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* A downloader loop sees its attempt's stop signal: aria2c is killed in    *)
(* `except Exception`, DownloadCancelled propagates out of extract_info.    *)
AbortSeen(i) ==
    /\ phase[i] \in HasChild
    /\ abort[i]
    /\ Finish(i, "stopped")
    /\ UNCHANGED <<childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* A progress hook fires and the GUI hook raises YtdlpDownloadCancelled on a *)
(* cancel; aria2c is killed on that path.                                   *)
HookSeesCancel(i) ==
    /\ phase[i] \in {"hooked", "blind"}
    /\ cancel
    /\ Finish(i, "hook_cancel")
    /\ UNCHANGED <<childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* aria2c's RPC answers ConnectionError mid-download: "RPC connection lost,  *)
(* waiting for the download to finish", then _wait_watching_file.           *)
RpcLost(i) ==
    /\ phase[i] = "hooked"
    /\ phase' = [phase EXCEPT ![i] = "blind"]
    /\ UNCHANGED <<outcome, childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* A blind aria2c's file stops changing.                                    *)
Wedges(i) ==
    /\ phase[i] = "blind"
    /\ phase' = [phase EXCEPT ![i] = "wedged"]
    /\ UNCHANGED <<outcome, childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

(* The download ends by itself, well or badly. A wedged one never does.     *)
DownloadEnds(i) ==
    /\ phase[i] \in {"hooked", "blind"}
    /\ \E o \in {"ok", "error"} : Finish(i, o)
    /\ UNCHANGED <<childBorn, abort, attempt, pc, watchdogFired, stalled, cancel, ipv4, healthyKilled>>

-----------------------------------------------------------------------------
(* The environment.                                                         *)

(* The user presses Cancel (_cancel_clicked), once, any time before the     *)
(* download has ended.                                                      *)
UserCancels ==
    /\ ~cancel
    /\ pc \notin Terminal
    /\ cancel' = TRUE
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, pc, watchdogFired, stalled, ipv4, healthyKilled>>

(* STALL_TIMEOUT seconds pass with no tick: possible only while no live     *)
(* worker is in a phase that ticks.                                         *)
StallTimeoutPasses ==
    /\ ~stalled
    /\ pc = "poll"
    /\ \E i \in Attempts : phase[i] \in Live
    /\ \A i \in Attempts : phase[i] \notin Ticking
    /\ stalled' = TRUE
    /\ UNCHANGED <<phase, outcome, childBorn, abort, attempt, pc, watchdogFired, cancel, ipv4, healthyKilled>>

Next ==
    \/ StartAttempt
    \/ WatchSeesCancel
    \/ WatchSeesStall
    \/ WatchSeesDone
    \/ DrainEnds
    \/ DrainSeesCancel
    \/ CancelJoinEnds
    \/ DrainGivesUp
    \/ Evaluate
    \/ \E i \in Attempts :
          \/ ExtractionEnds(i)
          \/ AbortSeen(i)
          \/ HookSeesCancel(i)
          \/ RpcLost(i)
          \/ Wedges(i)
          \/ DownloadEnds(i)
    \/ UserCancels
    \/ StallTimeoutPasses

Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
(* Properties. Unchanged since the model first found the bugs.              *)

TypeOK ==
    /\ phase \in [Attempts -> {"idle"} \cup Live \cup {"done"}]
    /\ outcome \in [Attempts -> {"none", "ok", "error", "bot", "hook_cancel", "stopped"}]
    /\ abort \in [Attempts -> BOOLEAN]
    /\ attempt \in Attempts
    /\ pc \in {"top", "poll", "draining", "cancelJoin", "evaluate"} \cup Terminal

(* Two attempts never run at once. A second attempt started while the first *)
(* is alive shares the same YoutubeDL and writes the same file: two aria2c  *)
(* on one download.                                                         *)
OneAttemptAtATime ==
    Cardinality({i \in Attempts : phase[i] \in Live}) <= 1

(* Once download() has returned or raised, nothing keeps downloading. A     *)
(* hooked download after a cancel is allowed: its next hook stops it.       *)
NothingDownloadsAfterReturn ==
    pc \in Terminal =>
        \A i \in Attempts : phase[i] \in HasChild => (phase[i] = "hooked" /\ cancel)

(* The watchdog kills only what has stopped progressing.                    *)
WatchdogKillsOnlyWedged ==
    ~healthyKilled
=============================================================================
