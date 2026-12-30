"""
fox_squirrel.harvest_runner
===========================

Purpose
-------
Conduct one run from end to end, in the same order whether it is driven by
the desk window, the command-line shell, or a test:

  0. **Preflight** -- inspect yt-dlp, ffmpeg, the JavaScript runtime; decide
     the mode actually used.
  1. **Plan** -- list every playlist, gate each, deduplicate into one plan.
  1b. **Choose** -- put the plan before the operator (grid or sheet), or
     apply his earlier strikes when running unattended.
  2. **Verify** -- budget the disk for what was chosen; then fully extract
     one real item to prove YouTube will serve this run at all.
  3. **Execute** -- fetch on a bounded pool, recording each outcome in the
     ledger the moment it is known.
  4. **Settle** -- reconcile each playlist (Stage 2), regenerate the archive
     file, optionally survey for sound-alike duplicates, write the report.

Design
------
**Settle on every exit path.**  An abort at Phase 1, a cancellation at the
grid, a full disk at Phase 2: each still closes the ledger's run row and
writes the report, because those are the runs whose account is most wanted.

**Exit status** follows Magpie 7.0.0, for cron and scripts: 0 complete,
1 partial (some playlist outside its band), 2 aborted before downloading,
3 cancelled by the operator, 4 bad invocation (the shell's own).

**Attribution for Stage 2.**  An item listed by three playlists is fetched
once but counts toward each of the three, so each playlist is reconciled
against what its own listing now holds.  Struck items count as covered;
private and deleted items count as unavailable attrition.

**Callbacks, not prints.**  The runner speaks only through ``log`` (lines),
``status`` (one live line) and ``progress`` (done, total), each safe to call
from any thread; the desk window marshals them onto Tk's thread.

Sources
-------
  * Magpie 7.0.0 README, "What a run does" and "Deployment" (exit codes).
  * Club Ripper v6 ``DownloadEngine.run`` (Stage 1 before, Stage 2 after).
"""

from __future__ import annotations

import collections
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import APP_NAME, APP_VERSION
from . import acoustic_twin_survey, disk_capacity_preflight, environment_preflight
from .completeness_gate import GateConfig, PlaylistTally, judge_download
from .curation_bridge import Chooser, curate_plan
from .harvest_executor import HarvestExecutor, ItemOutcome
from .harvest_planner import PlanAborted, build_plan
from .harvest_report import RunAccount, write_report
from .harvest_settings import (ARCHIVE_FILENAME, LEDGER_FILENAME, REPORT_FILENAME,
                               TWIN_REPORT_FILENAME, HarvestSettings)
from .seed_cache_ledger import SeedCacheLedger
from .tile_selection import is_dead

Log = Callable[[str], None]
Progress = Callable[[int, int], None]

EXIT_COMPLETE, EXIT_PARTIAL, EXIT_ABORTED, EXIT_CANCELLED, EXIT_USAGE = 0, 1, 2, 3, 4

#: How many items the probe may try before concluding the run is healthy.
_PROBE_TRIES = 3


@dataclass
class RunResult:
    """What a run came to."""

    exit_code: int
    headline: str
    report_path: str | None


def _noop(*_args: object) -> None:
    """A callback that does nothing."""


def run_harvest(settings: HarvestSettings, log: Log = print, status: Log = _noop,
                progress: Progress = _noop, cancel_flag: threading.Event | None = None,
                chooser: Chooser | None = None, plan_only: bool = False,
                sleeper: Callable[[float], None] = time.sleep) -> RunResult:
    """Conduct one run; see the module docstring.  Never raises for an
    expected failure; an unexpected one is logged, reported, and re-raised."""
    cancel_flag = cancel_flag or threading.Event()
    started = time.monotonic()
    tail: collections.deque[str] = collections.deque(maxlen=60)

    def say(line: str) -> None:
        tail.append(line)
        log(line)

    os.makedirs(settings.destination, exist_ok=True)
    account = RunAccount(destination=settings.destination, settings_lines=settings.describe())
    report_path = os.path.join(settings.destination, REPORT_FILENAME)
    ledger = SeedCacheLedger(os.path.join(settings.destination, LEDGER_FILENAME))
    run_id: int | None = None

    def settle(code: int, headline: str) -> RunResult:
        account.headline = headline
        account.elapsed_s = time.monotonic() - started
        account.log_tail = list(tail)
        if run_id is not None:
            ledger.finish_run(run_id, headline[:500])
        _write_archive(ledger, settings.destination, say)
        error = write_report(account, report_path)
        ledger.close()
        say(f"Report written: {report_path}" if error is None
            else f"WARNING: could not write the report ({error})")
        status(headline)
        return RunResult(code, headline, report_path if error is None else None)

    try:
        # -- 0. preflight ------------------------------------------------------
        say(f"{APP_NAME} {APP_VERSION}")
        say("--- PHASE 0: PREFLIGHT " + "-" * 45)
        found = environment_preflight.check_environment(settings, say)
        account.engine_version = found.engine_version
        account.effective_mode = found.effective_mode
        account.environment_notes = found.warnings
        run_id = ledger.begin_run(found.effective_mode, found.engine_version,
                                  "\n".join(account.settings_lines))
        if found.fatal:
            return settle(EXIT_ABORTED, "ABORTED before downloading: " + found.fatal)
        if not settings.sources:
            return settle(EXIT_ABORTED, "ABORTED: no playlists were given.")
        cookie_opts = environment_preflight.cookie_options(settings, say)
        if cookie_opts:
            say("Signing in with " + ("a cookies file" if "cookiefile" in cookie_opts
                                      else f"{settings.cookies_from_browser}'s cookies") + ".")
        base_options = dict(cookie_opts, sleep_interval_requests=settings.sleep_interval_requests)

        # -- 1. plan -------------------------------------------------------------
        say("")
        say("--- PHASE 1: PLAN " + "-" * 50)
        try:
            plan = build_plan(settings, ledger, say, base_options, sleeper=sleeper)
        except PlanAborted as exc:
            return settle(EXIT_ABORTED, f"ABORTED (strict mode): {exc}")
        for outcome in plan.outcomes:
            ledger.record_playlist(outcome.url, outcome.label, outcome.verdict.reported,
                                   outcome.verdict.enumerated,
                                   "quarantined" if outcome.quarantined else "passed", run_id)
            account.playlist_lines.append(
                ("QUARANTINED  " if outcome.quarantined else "passed       ") + outcome.verdict.message)
        ledger.plan_items(((i.video_id, i.title, i.duration_s) for i in plan.items + plan.held),
                          found.effective_mode)
        for held in plan.held:
            if ledger.status_of(held.video_id) not in ("done", "unavailable"):
                ledger.mark_done(held.video_id, None, None)   # on disk already
        ledger.record_appearances(((i.video_id, url, index) for i in plan.items + plan.held
                                   for _label, url, index in i.appearances), run_id)
        passing = [o for o in plan.outcomes if not o.quarantined]
        say(f"Plan: {len(plan.items)} to fetch, {plan.already_present} already held, "
            f"{plan.shared_across_playlists} shared between playlists, "
            f"{len(plan.outcomes) - len(passing)} playlist(s) quarantined.")
        if not passing:
            return settle(EXIT_ABORTED, "ABORTED: no playlist could be listed completely.")
        listed = list(plan.items)          # before curation removes anything

        # -- 1b. choose ----------------------------------------------------------
        rate = disk_capacity_preflight.calibrated_rate(ledger, settings, found.effective_mode)
        curation = curate_plan(plan, ledger, chooser, say, rate.value)
        if not curation.proceed:
            return settle(EXIT_CANCELLED, "CANCELLED at the choosing stage; nothing downloaded.")

        # -- 2. verify -----------------------------------------------------------
        say("")
        say("--- PHASE 2: VERIFY " + "-" * 48)
        capacity = disk_capacity_preflight.assess((i.duration_s for i in plan.items), settings, rate)
        account.capacity_lines = disk_capacity_preflight.describe(capacity)
        for line in account.capacity_lines:
            say(line)
        if not capacity.ok:
            return settle(EXIT_ABORTED, "ABORTED: not enough disk space for what was chosen "
                                        "(see Disk space in the report).")
        if plan_only:
            return settle(EXIT_COMPLETE, f"PLANNED ONLY: {len(plan.items)} item(s) would be fetched.")
        if not plan.items:
            return _reconcile_and_settle(settle, account, settings, plan, listed, curation, {})
        if settings.probe_before_download:
            for item in plan.items[:_PROBE_TRIES]:
                cause, diagnosis = environment_preflight.probe_first_item(item.url, base_options)
                if cause is None:
                    say("Test extraction OK: YouTube is serving this run.")
                    break
                if cause in ("error", "bot-check"):
                    say("ERROR: test extraction failed. " + diagnosis)
                    return settle(EXIT_ABORTED, "ABORTED before downloading: " + diagnosis)
                say(f"Test item refused ({cause}); trying another.")

        # -- 3. execute ------------------------------------------------------------
        say("")
        say("--- PHASE 3: FETCH " + "-" * 49)
        results: dict[str, ItemOutcome] = {}
        done_count = [0]
        count_lock = threading.Lock()
        progress(0, len(plan.items))

        def on_outcome(outcome: ItemOutcome) -> None:
            vid = outcome.item.video_id
            results[vid] = outcome
            if outcome.ok:
                ledger.mark_done(vid, os.path.basename(outcome.filepath or "") or None, outcome.size)
            else:
                ledger.mark_failed(vid, outcome.message, outcome.cause or "error",
                                   terminal=outcome.cause == "unavailable")
            with count_lock:
                done_count[0] += 1
                progress(done_count[0], len(plan.items))

        executor = HarvestExecutor(settings, found.effective_mode, cookie_opts, say, status,
                                   on_outcome, cancel_flag, sleeper=sleeper)
        executor.run(plan.items)
        if cancel_flag.is_set():
            say("Cancelled.  Finished items are recorded; partial files resume next run.")
            return settle(EXIT_CANCELLED, f"CANCELLED after {len(results)} of "
                                          f"{len(plan.items)} item(s).")

        # -- 4. settle ---------------------------------------------------------------
        if settings.survey_after_run:
            acoustic_twin_survey.survey(settings.destination,
                                        os.path.join(settings.destination, TWIN_REPORT_FILENAME), say)
        return _reconcile_and_settle(settle, account, settings, plan, listed, curation, results)
    except Exception as exc:
        say(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}")
        settle(EXIT_ABORTED, f"ABORTED by an unexpected error: {type(exc).__name__}: {exc}")
        raise


def _reconcile_and_settle(settle: Callable[[int, str], RunResult], account: RunAccount,
                          settings: HarvestSettings, plan, listed, curation,
                          results: dict[str, ItemOutcome]) -> RunResult:
    """Stage 2 for every passing playlist, then settle."""
    gate = GateConfig(settings.completeness_tolerance, settings.proceed_when_unverifiable)
    tallies: dict[str, PlaylistTally] = {}
    for outcome in plan.outcomes:
        if not outcome.quarantined:
            tallies[outcome.url] = PlaylistTally(outcome.label, outcome.verdict.reported,
                                                 enumerated=outcome.verdict.enumerated)
    for item in plan.held:
        for _label, url, _index in item.appearances:
            if url in tallies:
                tallies[url].present += 1
    for item in listed:
        title = item.title or item.video_id
        for _label, url, _index in item.appearances:
            tally = tallies.get(url)
            if tally is None:
                continue
            if is_dead(item.title, item.duration_s):
                # Filed directly: the placeholder text matches no yt-dlp
                # message, so classify_failure would call it an "error".
                tally.failures["unavailable"].append((title, "listed as private or deleted"))
            elif item.video_id in curation.struck:
                tally.excluded += 1
            elif item.video_id in results:
                result = results[item.video_id]
                if result.ok:
                    tally.downloaded += 1
                else:
                    tally.failures[result.cause or "error"].append((title, result.message))
    verdicts = [judge_download(t, gate) for t in tallies.values()]
    account.verdicts, account.tallies = verdicts, list(tallies.values())
    fetched = sum(1 for r in results.values() if r.ok)
    failed = sum(1 for r in results.values() if not r.ok)
    if all(v.ok for v in verdicts) and not any(o.quarantined for o in plan.outcomes):
        return settle(EXIT_COMPLETE, f"DONE: {fetched} fetched, {failed} failed; "
                                     "every playlist within its band.")
    short = sum(1 for v in verdicts if not v.ok)
    quarantined = sum(1 for o in plan.outcomes if o.quarantined)
    return settle(EXIT_PARTIAL, f"PARTIAL: {fetched} fetched, {failed} failed; "
                                f"{short} playlist(s) outside the band, {quarantined} quarantined.")


def _write_archive(ledger: SeedCacheLedger, folder: str, log: Log) -> None:
    """Regenerate ``foxsquirrel-archive.txt`` from the ledger, single-threaded,
    so that a bare ``yt-dlp --download-archive`` on this folder stays valid."""
    path = os.path.join(folder, ARCHIVE_FILENAME)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            for vid in ledger.done_ids():
                handle.write(f"youtube {vid}\n")
        os.replace(path + ".tmp", path)
    except OSError as exc:
        log(f"WARNING: could not write {ARCHIVE_FILENAME} ({exc})")
