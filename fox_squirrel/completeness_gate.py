"""
fox_squirrel.completeness_gate
==============================

Purpose
-------
Turn the question "is the mirror complete?" into two explicit assertions, made
for each playlist separately, and classify every failed item by cause so that
the operator can tell benign attrition from something genuinely amiss.

Design
------
**Stage 1, enumeration integrity** (after a playlist is listed, before any
download).  A shortfall against the total the playlist reports for itself is
almost never attributable to unavailable videos: a private, deleted or
geo-fenced item is still *listed*, and fails only later.  A gap here means that
pagination stopped early, which is the failure of yt-dlp issue #16943.

**Stage 2, download reconciliation** (after the run).  Failures here *are*
expected -- geo-blocks, deletions, private uploads -- and the tolerance band
exists to absorb them.  Beyond the band, the verdict says whether the overshoot
is mostly benign (unavailable) or mostly genuine errors worth a retry.

**Per playlist, never aggregate.**  Summing counts across playlists before
comparing would defeat the gate: one playlist yielding 120 of 932 entries
vanishes beneath seventeen healthy playlists of a thousand, the aggregate reads
95.5 per cent and passes while eight hundred items go silently missing.  Judged
alone it reads 12.9 per cent and is caught.  The tests assert this arithmetic.

**Five causes, not two.**  v6 divided failures into "unavailable" and "error".
Fox Squirrel refines "error" so that the report can say what to *do*:

  ``unavailable``  gone, private, geo-fenced, members-only: terminal, filed so
                   that no later run re-attempts it.
  ``sign-in``      age-restricted: retrievable only with signed-in cookies,
                   which the report then tells the operator how to supply.
  ``bot-check``    "confirm you're not a bot": a statement about the network's
                   reputation, not the item; transient by design.
  ``expired``      HTTP 403 part-way through a long transfer: the stream
                   address timed out; a fresh extraction usually rescues it.
  ``error``        anything unrecognised, deemed transient, that being the
                   safer error.

Only ``unavailable`` counts as benign attrition for the Stage 2 diagnosis;
``sign-in`` items are recoverable and are reported as such.

Sources
-------
  * yt-dlp issue #16943, "[youtube:tab] Playlist extraction only yields 100-120
    results", closed by PR #16948 on 2026-06-13; earlier incarnations #11130,
    #10154, #5373 -- why Stage 1 stays as a seatbelt although the bug is fixed.
  * yt-dlp documentation of ``playlist_count``: "May not be known if entire
    playlist is not extracted" -- why a missing total means *unverifiable*.
  * Club Ripper v6, ``classify_failure`` marker list (12 July 2026), retained
    verbatim and extended.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

#: Signature of the logger bridge: ``report(level, message)``, level being one
#: of ``info``, ``warn`` or ``error``.
Report = Callable[[str, str], None]

#: Causes, in the order the report lists them.
CAUSES = ("unavailable", "sign-in", "bot-check", "expired", "error")

#: Causes that are terminal: never retried, filed against future runs.
TERMINAL_CAUSES = frozenset({"unavailable"})

_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Order matters: the first family whose marker matches wins.  Sign-in is
    # tested before unavailable because YouTube's age-gate text also contains
    # "this video may be inappropriate", which no unavailable marker matches,
    # but some age-gate messages also say "video unavailable".
    ("sign-in", (
        "sign in to confirm your age",
        "age-restricted",
        "age restricted",
        "inappropriate for some users",
        "confirm your age",
    )),
    ("bot-check", (
        "confirm you're not a bot",
        "confirm you’re not a bot",      # typographic apostrophe, as YouTube sends it
        "not a bot",
        "too many requests",
        "http error 429",
    )),
    ("unavailable", (
        "not available in your country",
        "blocked it in your country",
        "blocked it on copyright grounds",
        "private video",
        "this video is private",
        "video unavailable",
        "has been removed",
        "account associated with this video has been terminated",
        "members-only",
        "join this channel",
        "removed for violating",
        "no longer available",
        "deleted video",
        "this video is not available",
    )),
    ("expired", (
        "http error 403",
        "403: forbidden",
        "403 forbidden",
    )),
)


def classify_failure(message: str | None) -> str:
    """Return the cause (one of ``CAUSES``) of a failure message.

    An empty or absent message is a genuine ``error``: nothing about it marks
    it as benign, and treating the unknown as transient is the safer course.
    """
    text = (message or "").lower()
    for cause, markers in _MARKERS:
        if any(marker in text for marker in markers):
            return cause
    return "error"


@dataclass(frozen=True)
class GateConfig:
    """The knobs of the gate, drawn from ``HarvestSettings``."""

    tolerance: float = 0.05
    proceed_when_unverifiable: bool = True


@dataclass
class EnumerationVerdict:
    """Stage 1's ruling on one playlist."""

    label: str
    enumerated: int
    reported: int | None
    passed: bool
    gap: float | None
    message: str


def judge_enumeration(label: str, enumerated: int, reported: int | None,
                      config: GateConfig) -> EnumerationVerdict:
    """STAGE 1 for one playlist.  Pure: computes, never logs or raises.

    A missing or zero ``reported`` total is *unverifiable*, which passes or
    fails according to ``config.proceed_when_unverifiable``.  A gap exactly
    equal to the tolerance passes; the comparison is strict, as in v5 and v6.
    """
    if not reported:
        passed = config.proceed_when_unverifiable
        message = (f"{label}: {enumerated} listed; the host reported no total, "
                   "so completeness cannot be verified up front"
                   + ("" if passed else " (and the settings demand verification)"))
        return EnumerationVerdict(label, enumerated, None, passed, None, message)
    gap = (reported - enumerated) / reported
    if gap > config.tolerance:
        message = (f"{label}: only {enumerated} of {reported} listed "
                   f"({gap:.1%} missing, over the {config.tolerance:.0%} band). "
                   "This is the extraction cap, not unavailable videos, which "
                   "would still be listed.  Update yt-dlp; if it persists on a "
                   "current build, a pagination regression is likely.")
        return EnumerationVerdict(label, enumerated, reported, False, gap, message)
    message = (f"{label}: {enumerated} of {reported} listed "
               f"({gap:.1%} gap, within {config.tolerance:.0%})")
    return EnumerationVerdict(label, enumerated, reported, True, gap, message)


@dataclass
class PlaylistTally:
    """Stage 2's running account for one playlist."""

    label: str
    reported: int | None
    enumerated: int = 0
    present: int = 0            # already on disk before this run
    downloaded: int = 0         # fetched this run
    excluded: int = 0           # struck by the operator at curation
    failures: dict[str, list[tuple[str, str]]] = field(
        default_factory=lambda: {cause: [] for cause in CAUSES})

    def mark_failed(self, title: str, message: str) -> str:
        """File one failure under its cause; return the cause."""
        cause = classify_failure(message)
        self.failures[cause].append((title, message))
        return cause

    def failed(self, cause: str) -> int:
        """How many items failed for ``cause``."""
        return len(self.failures[cause])

    @property
    def have(self) -> int:
        """Items the folder can reasonably be said to hold for this playlist.

        Items the operator excluded count as *covered*: he chose not to have
        them, and the gate must not be muddied by his taste.
        """
        return self.present + self.downloaded + self.excluded


@dataclass
class ReconciliationVerdict:
    """Stage 2's ruling on one playlist."""

    label: str
    ok: bool
    summary: str


def judge_download(tally: PlaylistTally, config: GateConfig) -> ReconciliationVerdict:
    """STAGE 2 for one playlist.  Pure: computes, never logs."""
    counts = (f"{tally.downloaded} new, {tally.present} already present, "
              f"{tally.excluded} excluded by you, "
              + ", ".join(f"{tally.failed(c)} {c}" for c in CAUSES if tally.failed(c)))
    counts = counts.rstrip(", ")
    if not tally.reported:
        return ReconciliationVerdict(
            tally.label, True,
            f"{tally.label}: done, no reported total to check against "
            f"({tally.have} covered). {counts}.")
    gap = max(0.0, (tally.reported - tally.have) / tally.reported)
    head = f"{tally.have} of {tally.reported} covered ({gap:.1%} short)"
    if gap <= config.tolerance:
        return ReconciliationVerdict(
            tally.label, True,
            f"{tally.label}: done, {head}, within the {config.tolerance:.0%} band. {counts}.")
    benign = tally.failed("unavailable")
    recoverable = sum(tally.failed(c) for c in CAUSES if c != "unavailable")
    if tally.failed("sign-in") and tally.failed("sign-in") >= recoverable / 2:
        diagnosis = ("mostly age-restricted items; set a signed-in browser or "
                     "cookies file and run again")
    elif recoverable >= benign:
        diagnosis = "mostly genuine errors; worth running again"
    else:
        diagnosis = "mostly unavailable items (gone, private, geo-blocked); likely real attrition"
    return ReconciliationVerdict(
        tally.label, False,
        f"{tally.label}: INCOMPLETE, {head}, over the {config.tolerance:.0%} band; "
        f"{diagnosis}. {counts}.")
