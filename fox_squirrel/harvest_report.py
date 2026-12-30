"""
fox_squirrel.harvest_report
===========================

Purpose
-------
Compose the durable account of a run, ``foxsquirrel-report.txt`` in the
destination folder: what was asked for, what was admitted, what was declined
and on what grounds, what the volume was expected to bear, and every failure
with its cause and yt-dlp's own words.

Design
------
The on-screen log is a stream, consumed as it passes and capped so that a bad
night does not bury the verdict.  The report is a document, consulted
afterwards, usually when a folder looks thinner than expected.  It is
therefore organised by question rather than by time, and it is exhaustive
where the log is capped: every failure appears here.

Failures are grouped first by cause, with the remedy for each cause stated
once at the head of its group, then listed individually.  Forty failures
reading "HTTP Error 403" are one finding, not forty.

The report is written on *every* exit path, including aborts and
cancellations, because the circumstances in which a report is most wanted are
precisely those in which the run did not finish.  It is written to a
temporary name and renamed, so a crash mid-write never leaves half a report.

Sources
-------
  * Club Ripper v6 ``_write_report`` and Magpie 7.0.0 ``report`` designs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime

from . import APP_NAME, APP_VERSION, PROJECT_ID
from .completeness_gate import CAUSES, PlaylistTally, ReconciliationVerdict

#: The remedy printed at the head of each cause's group.
REMEDIES = {
    "unavailable": "Gone, private, geo-blocked or members-only at the source.  "
                   "Filed so no later run tries them again.  Nothing to do.",
    "sign-in": "Age-restricted.  Choose a signed-in browser (a throwaway Google "
               "account is wise) or a cookies.txt file under Signing in, then run again.",
    "bot-check": "YouTube asked for proof this is not a bot.  Wait an hour, then "
                 "run again; signing in or a lower speed limit also helps.",
    "expired": "The stream address expired part-way (common on long videos).  "
               "Run again: partial files resume where they stopped.",
    "error": "Unrecognised errors.  Run again first; if they persist, update "
             "yt-dlp and restart Fox Squirrel.",
}


@dataclass
class RunAccount:
    """Everything the report needs, gathered by the runner as it goes."""

    destination: str
    started: datetime = field(default_factory=datetime.now)
    engine_version: str = "unknown"
    effective_mode: str = "video-max"
    settings_lines: list[str] = field(default_factory=list)
    environment_notes: list[str] = field(default_factory=list)
    playlist_lines: list[str] = field(default_factory=list)
    capacity_lines: list[str] = field(default_factory=list)
    verdicts: list[ReconciliationVerdict] = field(default_factory=list)
    tallies: list[PlaylistTally] = field(default_factory=list)
    headline: str = ""
    elapsed_s: float = 0.0
    log_tail: list[str] = field(default_factory=list)


def render(account: RunAccount) -> str:
    """The report as text."""
    rule = "=" * 72
    thin = "-" * 72
    lines = [
        f"{APP_NAME} {APP_VERSION} ({PROJECT_ID}) -- run report",
        rule,
        f"Started:        {account.started.isoformat(timespec='seconds')}",
        f"Elapsed:        {int(account.elapsed_s) // 60}m {int(account.elapsed_s) % 60:02d}s",
        f"Destination:    {account.destination}",
        f"yt-dlp:         {account.engine_version}",
        f"Mode used:      {account.effective_mode}",
        "",
        f"RESULT: {account.headline}",
        "",
        "Playlists", thin, *(account.playlist_lines or ["(none listed)"]),
        "",
        "Per-playlist verdicts", thin,
        *([v.summary for v in account.verdicts] or ["(no downloads were attempted)"]),
    ]
    if account.capacity_lines:
        lines += ["", "Disk space", thin, *account.capacity_lines]
    if account.environment_notes:
        lines += ["", "Environment", thin, *account.environment_notes]

    merged: dict[str, list[tuple[str, str, str]]] = {cause: [] for cause in CAUSES}
    for tally in account.tallies:
        for cause in CAUSES:
            for title, message in tally.failures[cause]:
                merged[cause].append((tally.label, title, message))
    if any(merged.values()):
        lines += ["", "Failures, by cause", thin]
        for cause in CAUSES:
            if not merged[cause]:
                continue
            lines += ["", f"{cause.upper()} ({len(merged[cause])})", f"  What to do: {REMEDIES[cause]}"]
            for label, title, message in merged[cause]:
                lines += [f"  - [{label}] {title}", f"      yt-dlp: {message.strip()[:500]}"]
    lines += ["", "Settings", thin, *account.settings_lines]
    if account.log_tail:
        lines += ["", "Last lines of the log", thin, *account.log_tail]
    return "\n".join(lines) + "\n"


def write_report(account: RunAccount, path: str) -> str | None:
    """Write the report atomically; return None on success, else the error."""
    temporary = path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", errors="replace") as handle:
            handle.write(render(account))
        os.replace(temporary, path)
    except OSError as exc:
        return str(exc)
    return None
