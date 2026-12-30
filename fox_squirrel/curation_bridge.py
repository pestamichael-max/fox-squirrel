"""
fox_squirrel.curation_bridge
============================

Purpose
-------
The single call the runner makes between planning and the capacity preflight,
which puts the plan before the operator (as a grid or a sheet) and carries his
verdict back into the plan and the ledger; and the headless sheet chooser the
command-line shell supplies in place of the grid.

Design
------
Curation sits **after Plan**, because only then is the deduplicated remainder
known, and **before the capacity preflight**, because that check ought to
budget for what the operator chose, not what the playlists offered.  It does
*not* disturb the completeness gate, which judged enumeration before curation
began: an item switched off was enumerated perfectly well, and the gate's
verdict must not be muddied by taste.  (Stage 2 counts struck items as
covered for the same reason.)

``curate_plan``:

  1. builds a ``Selection`` from the plan and the ledger's exclusions;
  2. hands it to the chooser, if one is supplied, else applies the exclusions
     alone -- so a headless overnight run never fetches what was struck at
     the desk;
  3. writes the operator's strikes and reinstatements back to the ledger;
  4. files dead entries as ``unavailable``, so that no later run plans them;
  5. rewrites ``plan.items`` in place to the kept set, preserving order;
  6. returns the struck identifiers, so the runner can count them per playlist.

A chooser is any callable ``(Selection, bytes_per_second) -> bool`` that
mutates the selection and returns False to cancel the run.

Sources
-------
  * Nutcracker 7.1.0 ``hooks`` module (25 September 2026), from which this
    descends; the integration it described by hand is here performed in code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .harvest_planner import Plan
from .seed_cache_ledger import SeedCacheLedger
from .tile_selection import Selection, apply_sheet, write_sheet

Log = Callable[[str], None]


class Chooser(Protocol):
    """Anything that can put a selection before the operator."""

    def __call__(self, selection: Selection, bytes_per_second: float | None = None) -> bool: ...


@dataclass
class CurationResult:
    """What curation decided."""

    proceed: bool
    struck: set[str] = field(default_factory=set)
    newly_struck: int = 0
    reinstated: int = 0
    dead: int = 0


def curate_plan(plan: Plan, ledger: SeedCacheLedger, chooser: Chooser | None,
                log: Log, bytes_per_second: float | None = None) -> CurationResult:
    """Curate ``plan.items`` in place; see the module docstring."""
    items = plan.items
    selection = Selection.from_items(((i.video_id, i.title, i.duration_s) for i in items),
                                     ledger.excluded_ids())
    log("")
    log("--- PHASE 1b: CHOOSE " + "-" * 47)
    prior = sum(1 for t in selection.tiles if t.previously_excluded)
    if prior:
        log(f"{prior} item(s) start switched off, struck on earlier runs.")

    if chooser is not None and items:
        if not chooser(selection, bytes_per_second):
            log("Cancelled at the choosing stage; nothing was downloaded.")
            return CurationResult(proceed=False)

    titles = {i.video_id: i.title for i in items}
    result = CurationResult(proceed=True)
    result.newly_struck = ledger.exclude(
        ((vid, titles.get(vid)) for vid in selection.newly_excluded()),
        reason="grid" if chooser is not None else "ledger")
    result.reinstated = ledger.reinstate(selection.reinstated())
    struck = [t.video_id for t in selection.tiles if not t.on and not t.dead]
    ledger.mark_items_excluded(struck)
    result.struck = set(struck)

    for vid in selection.dead_ids():
        ledger.mark_failed(vid, "listed as private or deleted", "unavailable", terminal=True)
    result.dead = len(selection.dead_ids())

    keep = set(selection.retained_ids())
    plan.items[:] = [i for i in items if i.video_id in keep]
    summary = selection.summary(bytes_per_second)
    log(f"Kept {summary.retained} of {summary.total}; {result.newly_struck} newly "
        f"struck, {result.reinstated} reinstated, {result.dead} private or deleted.")
    return result


def sheet_chooser(path: str, log: Log) -> Chooser:
    """A chooser that works through a selection sheet at ``path``.

    First run: the sheet is absent, so it is written and the run stops,
    inviting the operator to edit it.  Second run: the sheet is applied and the
    run proceeds; the sheet is then renamed ``.applied``, so that a third run
    offers a fresh sheet rather than replaying a stale one against a playlist
    that has since changed.
    """
    def choose(selection: Selection, bytes_per_second: float | None = None) -> bool:
        if not os.path.exists(path):
            write_sheet(path, selection)
            log(f"Selection sheet written to {path}.")
            log("Edit it, then run again with the same --sheet to proceed.")
            return False
        for complaint in apply_sheet(path, selection):
            log(f"sheet: {complaint}")
        os.replace(path, path + ".applied")
        return True
    return choose
