"""
fox_squirrel.harvest_planner
============================

Purpose
-------
Phase 1 of a run: list every playlist on the roster, judge each by the
completeness gate, and fold the distinct items of every passing playlist into
one plan of work, from which everything already held has been removed.

Design
------
**Serial enumeration, jittered.**  Listing a dozen playlists back to back is a
burst of requests, and a burst is what draws YouTube's bot check.  Playlists
are therefore listed one at a time, with a pause of ``enum_delay_seconds`` plus
up to ``enum_jitter_seconds`` of random jitter between them, whatever the
number of download workers.

**Flat extraction, default arguments first.**  Each playlist is listed with
``extract_flat`` and *no* extractor arguments, which is the path PR #16948
fixed.  Only if that pass falls short of the gate is a remedial pass made with
``youtubetab:skip=webpage``, and the longer of the two lists adopted.  This
corrects v6's error of using ``skip=webpage`` first (12 July 2026: 202 of 638).

**Quarantine, not abort.**  A playlist failing its gate is excluded from the
plan and recorded; the run proceeds with the rest.  A twelve-playlist run
abandoned at the ninth would have spent its enumeration for nothing.  In
``strict_mode`` the older, unforgiving behaviour is restored.

**Three layers of "already held", plus the session.**  An item is not planned
if any of these knows it:

  1. the ledger -- done or proven unavailable on an earlier run;
  2. the folder -- an identifier in a ``Title [id].ext`` filename (the v6 and
     later convention), or in a legacy archive file left by Club Ripper
     (``.yt-dlp-archive.txt``) or Magpie (``magpie-archive.txt``), read in
     place and never renamed;
  3. the legacy title match -- a file whose name is exactly the sanitised
     title, as v1 to v5 wrote them before identifiers were appended.  This
     layer is best-effort by nature and is applied last;
  4. the session -- an identifier already claimed by an earlier playlist in
     this run is not claimed again, but its appearance is still recorded, so
     that the ledger can answer which playlists a file is there on account of.

Suppression applies to the download and never to the record.

**Dead entries are planned, not dropped.**  Private and deleted videos are
still listed by YouTube, with a placeholder title.  They pass into the plan so
that curation can show them, locked off, and file them as unavailable through
the ledger; a headless run does the same without a display.

Sources
-------
  * Magpie 7.0.0 README (30 July 2026), "Phase 1 -- Plan" and "Deduplication
    is three-layered, and preserves provenance".
  * Club Ripper v6 ``build_existing_indexes``: the 11-character identifier
    pattern and the ``.part`` caveat (a partial file's stem ends in the real
    extension, so it can never match a trailing ``]``).
  * yt-dlp issue #16943 for the ``skip=webpage`` remedial pass.
"""

from __future__ import annotations

import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from . import extractor_seam as seam
from .completeness_gate import EnumerationVerdict, GateConfig, judge_enumeration
from .harvest_settings import LEGACY_ARCHIVE_FILENAMES, ARCHIVE_FILENAME, HarvestSettings
from .seed_cache_ledger import SeedCacheLedger

Log = Callable[[str], None]

#: YouTube identifiers are 11 characters of the URL-safe base64 alphabet; the
#: output template ends every stem with `` [<id>]``.
_FILENAME_ID = re.compile(r"\[([0-9A-Za-z_-]{11})\]$")


class PlanAborted(RuntimeError):
    """Strict mode: a playlist failed its gate, so nothing is downloaded."""


@dataclass
class PlannedItem:
    """One distinct item the run intends to fetch."""

    video_id: str
    title: str | None
    duration_s: float | None
    url: str
    appearances: list[tuple[str, str, int]] = field(default_factory=list)
    """``(playlist_label, playlist_url, index)`` for every playlist listing it."""


@dataclass
class PlaylistOutcome:
    """Phase 1's account of one roster entry."""

    label: str
    url: str
    verdict: EnumerationVerdict
    entry_ids: list[str] = field(default_factory=list)
    already_present: int = 0
    used_remedial_pass: bool = False

    @property
    def quarantined(self) -> bool:
        return not self.verdict.passed


@dataclass
class Plan:
    """The work list, and the account of how it was arrived at."""

    items: list[PlannedItem] = field(default_factory=list)
    outcomes: list[PlaylistOutcome] = field(default_factory=list)
    held: list[PlannedItem] = field(default_factory=list)
    """Items listed but already held; kept so their appearances are recorded."""
    already_present: int = 0
    shared_across_playlists: int = 0

    def outcome_for(self, url: str) -> PlaylistOutcome | None:
        """The outcome for a playlist URL, or None."""
        return next((o for o in self.outcomes if o.url == url), None)


@dataclass
class FolderIndex:
    """What the destination folder already holds, by identifier and by stem."""

    ids: set[str] = field(default_factory=set)
    legacy_stems: set[str] = field(default_factory=set)


def scan_folder(folder: str) -> FolderIndex:
    """Index the destination folder once: identifiers and legacy stems.

    Identifiers come from ``[id]``-suffixed filenames and from every legacy
    archive file present (each line ``<extractor> <id>``).  Our own archive is
    read too, which matters only if the ledger was lost.
    """
    index = FolderIndex()
    try:
        names = os.listdir(folder)
    except OSError:
        return index
    for name in names:
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        stem = os.path.splitext(name)[0]
        match = _FILENAME_ID.search(stem)
        if match:
            index.ids.add(match.group(1))
        else:
            index.legacy_stems.add(stem)
    for archive in (*LEGACY_ARCHIVE_FILENAMES, ARCHIVE_FILENAME):
        path = os.path.join(folder, archive)
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    parts = line.split()
                    if len(parts) >= 2:
                        index.ids.add(parts[1])
        except OSError:
            continue
    return index


def legacy_stem(title: str) -> str:
    """The stem v1 to v5 would have written for ``title`` (no identifier)."""
    try:
        return seam.sanitize_filename(title)
    except Exception:  # noqa: BLE001 -- best-effort layer, never fatal
        return re.sub(r'[\\/:*?"<>|]', "_", title).strip()


def entry_url(entry: dict) -> str | None:
    """A fetchable URL for a flat entry, reconstructed from its id if need be."""
    url = entry.get("url") or entry.get("webpage_url")
    if url and url.startswith("http"):
        return url
    vid = entry.get("id")
    return f"https://www.youtube.com/watch?v={vid}" if vid else None


def list_playlist(url: str, base_options: dict, extractor_args: dict | None = None
                  ) -> tuple[list[dict] | None, int | None, str | None]:
    """Flat-list one playlist; return ``(entries, reported_total, error)``.

    A single-video URL yields a one-entry list with no reported total.
    """
    options = dict(base_options)
    options.update({"extract_flat": True, "quiet": True, "no_warnings": True,
                    "ignoreerrors": True})
    if extractor_args:
        options["extractor_args"] = extractor_args
    try:
        with seam.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except seam.DownloadError as exc:
        return None, None, str(exc)
    except Exception as exc:  # noqa: BLE001 -- reported, never fatal to the run
        return None, None, f"{type(exc).__name__}: {exc}"
    if not info:
        return None, None, "yt-dlp returned nothing for that URL"
    if info.get("entries") is not None:
        entries = [e for e in info["entries"] if e]
        return entries, info.get("playlist_count"), None
    return [info], None, None


def build_plan(settings: HarvestSettings, ledger: SeedCacheLedger, log: Log,
               base_options: dict, sleeper: Callable[[float], None] = time.sleep,
               rng: random.Random | None = None) -> Plan:
    """Phase 1.  Enumerate, gate, deduplicate; return the plan.

    ``sleeper`` and ``rng`` are injectable so that tests run instantly and
    deterministically.  Raises ``PlanAborted`` in strict mode on a failed gate.
    """
    rng = rng or random.Random()
    gate = GateConfig(settings.completeness_tolerance, settings.proceed_when_unverifiable)
    settled = ledger.settled_ids()
    folder = scan_folder(settings.destination)
    plan = Plan()
    claimed: dict[str, PlannedItem] = {}

    for position, (label, url) in enumerate(settings.sources):
        if position:
            sleeper(settings.enum_delay_seconds + rng.uniform(0, settings.enum_jitter_seconds))
        log(f"Listing {label} ...")
        entries, reported, error = list_playlist(url, base_options)
        remedial = False
        if entries is None:
            verdict = EnumerationVerdict(label, 0, None, False, None,
                                         f"{label}: could not be listed: {error}")
            plan.outcomes.append(PlaylistOutcome(label, url, verdict))
            log("ERROR: " + verdict.message)
            if settings.strict_mode:
                raise PlanAborted(verdict.message)
            continue
        verdict = judge_enumeration(label, len(entries), reported, gate)
        if not verdict.passed and reported and settings.enum_retry_skip_webpage:
            log(f"{label}: listed short; trying the remedial pass (skip=webpage) ...")
            second, second_reported, _ = list_playlist(
                url, base_options, {"youtubetab": {"skip": ["webpage"]}})
            if second and len(second) > len(entries):
                entries, remedial = second, True
                reported = second_reported or reported
                verdict = judge_enumeration(label, len(entries), reported, gate)
        outcome = PlaylistOutcome(label, url, verdict, used_remedial_pass=remedial)
        plan.outcomes.append(outcome)
        log(("" if verdict.passed else "ERROR: ") + verdict.message
            + ("  (remedial pass adopted)" if remedial else ""))
        if not verdict.passed:
            if settings.strict_mode:
                raise PlanAborted(verdict.message)
            log(f"{label}: quarantined; the other playlists continue.")
            continue

        for index, entry in enumerate(entries, start=1):
            vid = entry.get("id")
            if not vid:
                continue
            outcome.entry_ids.append(vid)
            title = entry.get("title")
            if vid in claimed:
                claimed[vid].appearances.append((label, url, index))
                plan.shared_across_playlists += 1
                continue
            if (vid in settled or vid in folder.ids
                    or (title and legacy_stem(title) in folder.legacy_stems)):
                outcome.already_present += 1
                plan.already_present += 1
                held = PlannedItem(vid, title, entry.get("duration"),
                                   entry_url(entry) or "", [(label, url, index)])
                claimed[vid] = held
                plan.held.append(held)
                continue  # held already: recorded for provenance, not planned
            item = PlannedItem(vid, title, entry.get("duration"),
                               entry_url(entry) or "", [(label, url, index)])
            claimed[vid] = item
            plan.items.append(item)
    return plan
