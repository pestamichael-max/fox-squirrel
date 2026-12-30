"""
fox_squirrel.harvest_settings
=============================

Purpose
-------
The sole repository of every tunable in Fox Squirrel.  No module beneath this one
reads a literal constant of its own devising; each receives a ``HarvestSettings``
instance and consults it.  An operator may therefore alter the conduct of an
entire run by amending this one file, by passing flags to the command-line
shell, or by the controls of the desk window, and never by recourse to the body
of the code.

Design
------
Two categories are distinguished, as in Magpie 7.0.0:

  1. **Invariants** -- module-level constants describing the program's own
     conventions: schema version, the names of files it keeps in the
     destination folder, the seed bitrate table.  These do not vary per run.
  2. **HarvestSettings** -- a frozen dataclass enumerating everything an
     operator may legitimately vary.  It is frozen so that no downstream
     module may amend the configuration midway and thereby render the run's
     report a falsehood about what was attempted.

The defaults are v6's, not Magpie's, wherever the two disagreed, because v6's
were proven in use and Magpie's were not:

  * **Video, not audio.**  Magpie 7.0.0 defaulted to ``audio-mp3``.  Fox
    Squirrel exists to feed video DJ sets, which want the highest-quality
    video file.  ``video-max`` is therefore the default, and audio survives
    only as an explicit, non-default mode.
  * **No ``skip=webpage`` on the first enumeration pass.**  v6 shipped with
    ``youtubetab:skip=webpage`` as its default extractor argument; on 12 July
    2026 that setting routed enumeration around the very pagination fix it was
    meant to supplement (202 of 638 items found).  It survives here only as
    Magpie's remedial second pass on a playlist that has already fallen short.

Sources
-------
  * yt-dlp issue #16943 and PR #16948 (pagination fix merged 2026-06-13): the
    ``skip=webpage`` argument yields a *different* partial cap, not the whole.
  * LAME V0 MP3 averages about 245 kbit/s; YouTube Opus (itag 251) lands near
    130 kbit/s on music; 1080p AVC+AAC runs 4-6 Mbit/s; YouTube's 4K VP9/AV1
    streams commonly run 12-20 Mbit/s.  These seed the capacity estimator only
    until the ledger holds measurements of the operator's own files.
  * FAT32 forbids any single file of 4 GiB or more (Microsoft, "File Allocation
    Table file system" documentation).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Mapping

from . import APP_NAME, APP_VERSION

# --------------------------------------------------------------------------
# Invariants -- the program's own conventions.
# --------------------------------------------------------------------------

#: Schema version of the ledger database.  Fox Squirrel's ledger is a new file
#: under a new name, so its schema history begins afresh at 1; a Magpie or
#: Nutcracker manifest can never be mistaken for it, bearing another filename.
LEDGER_SCHEMA_VERSION = 1

#: Files kept inside the destination folder.  All bear the program's name, so
#: that a folder of videos says plainly which tool keeps the books.
LEDGER_FILENAME = "foxsquirrel-ledger.sqlite3"
ARCHIVE_FILENAME = "foxsquirrel-archive.txt"
REPORT_FILENAME = "foxsquirrel-report.txt"
TWIN_REPORT_FILENAME = "foxsquirrel-duplicate-candidates.txt"

#: Files left by earlier generations of the tool.  They are *read* where they
#: stand, so that nothing already fetched is fetched again, and they are never
#: renamed or rewritten: the house rule forbids retroactive renaming.
LEGACY_ARCHIVE_FILENAMES = (
    ".yt-dlp-archive.txt",       # Club Ripper v2 to v6
    "magpie-archive.txt",        # Magpie 7.0.0
    "nutcracker-archive.txt",    # Nutcracker 7.1.0, had it ever run
)

#: Output filename template.  The bracketed identifier is load-bearing: it is
#: what permits the planner to recognise a file already present even where no
#: ledger survives.  ``.150B`` truncates the title to 150 *bytes*, which keeps
#: the whole path inside Windows' historic 260-character limit for any sane
#: destination folder.
OUTPUT_TEMPLATE = "%(title).150B [%(id)s].%(ext)s"

#: Seed estimates, in bytes of finished file per second of media, keyed by mode.
SEED_RATES_BYTES_PER_SEC: Mapping[str, float] = {
    "video-max": 8_000_000 / 8,        # 1 MB/s: generous, between 1080p and 4K
    "video-single": 2_500_000 / 8,     # ~720p pre-merged single file
    "audio-mp3": 245_000 / 8,
}

#: The modes an operator may choose.  ``video-single`` is never chosen by
#: hand: the preflight substitutes it when ffmpeg is absent.
MODES = ("video-max", "audio-mp3")

#: Format selectors.  ``bestvideo*+bestaudio`` takes the best video stream at
#: any resolution and codec together with the best audio stream, and merges
#: them; YouTube's pre-merged single files top out near 720p.
FORMAT_VIDEO_MAX = "bestvideo*+bestaudio/best"
FORMAT_VIDEO_SINGLE = "best[ext=mp4]/best"
FORMAT_AUDIO = "bestaudio/best"

#: yt-dlp releases older than this many days draw a warning at preflight.
#: YouTube changes its player every few weeks; on 12 December 2026 a July
#: build failed 41 of 41 downloads for no other reason.
YTDLP_STALE_AFTER_DAYS = 45

#: The yt-dlp release that carries the pagination fix (PR #16948).
PAGINATION_FIX_DATE = (2026, 6, 13)

#: Number of recent completed items sampled when calibrating the byte rate.
CALIBRATION_SAMPLE_SIZE = 60

#: Below this many samples, the estimator blends measurement with the seed.
CALIBRATION_MIN_SAMPLES = 8

#: Items shorter than this are excluded from calibration: container overhead
#: dominates their size and would inflate the median.
CALIBRATION_MIN_DURATION_S = 30.0


# --------------------------------------------------------------------------
# HarvestSettings -- what an operator may vary per run.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class HarvestSettings:
    """The complete configuration of a single run.

    Frozen deliberately: the report transcribes these values as the account
    of what was attempted, and a mutable configuration could falsify it.
    Use ``dataclasses.replace`` (re-exported as ``amend``) to derive a variant.
    """

    # ---- Destination and sources -----------------------------------------
    destination: str
    """Folder into which every item of every playlist is deposited."""

    sources: tuple[tuple[str, str], ...] = ()
    """``(label, url)`` pairs, already parsed by ``playlist_roster``."""

    temp_dir: str | None = None
    """Optional scratch directory for yt-dlp's partial files.  If it lies on a
    different volume from ``destination``, the capacity preflight budgets the
    two devices separately."""

    # ---- Mode and quality -------------------------------------------------
    mode: str = "video-max"
    """One of ``MODES``.  Video is the default; see the module docstring."""

    video_container: str = "mkv"
    """Container for merged video.  ``mkv`` holds any stream (VP9, AV1, Opus)
    without re-encoding.  ``mp4`` is offered for DJ software that insists;
    yt-dlp remuxes, losslessly, but some players dislike VP9 or Opus in mp4."""

    embed_metadata: bool = True
    """Write title, uploader and the like into each file (needs ffmpeg)."""

    audio_codec: str = "mp3"
    """Codec for the non-default audio mode."""

    # ---- Enumeration and the completeness gate ---------------------------
    completeness_tolerance: float = 0.05
    """Permitted fractional shortfall, per playlist, between the count a
    playlist reports for itself and the count enumerated (Stage 1), and
    between that count and what the folder holds afterwards (Stage 2)."""

    strict_mode: bool = False
    """If True, any playlist failing Stage 1 aborts the whole run before
    downloading.  If False, the offender is quarantined and the rest proceed."""

    proceed_when_unverifiable: bool = True
    """If the host reports no total, warn and continue (True) or stop."""

    enum_retry_skip_webpage: bool = True
    """On a Stage 1 shortfall, retry that playlist once with
    ``youtubetab:skip=webpage`` and adopt whichever pass yielded more."""

    # ---- Politeness -------------------------------------------------------
    enum_delay_seconds: float = 2.0
    """Base pause between successive playlist enumerations."""

    enum_jitter_seconds: float = 1.5
    """Uniform jitter added to that pause, so the request pattern is not
    metronomic.  Enumeration is always serial whatever ``workers`` says."""

    sleep_between_items: tuple[float, float] | None = (1.0, 3.0)
    """Randomised pause yt-dlp inserts before each item's download (v6)."""

    sleep_interval_requests: float = 0.75
    """yt-dlp's pause between its own constituent requests."""

    rate_limit: int | None = None
    """Bytes-per-second ceiling, or None for unthrottled."""

    # ---- Signing in (age-restricted and members-only items) --------------
    cookies_from_browser: str | None = None
    """Browser whose cookies yt-dlp should borrow: ``firefox``, ``librewolf``
    (handled as Firefox with an explicit profile), ``brave``, ``chrome``,
    ``edge``.  None disables.  Use a throwaway Google account: heavy
    downloading can get an account flagged."""

    cookies_profile: str | None = None
    """Explicit browser profile directory; required for LibreWolf where
    autodetection fails."""

    cookies_file: str | None = None
    """A Netscape-format ``cookies.txt``, as an alternative to a browser."""

    # ---- Execution --------------------------------------------------------
    workers: int = 2
    """Concurrent item downloads.  The constraint is the host's patience, not
    the local machine; two rarely provokes a challenge."""

    per_item_attempts: int = 3
    """Whole-item attempts above yt-dlp's internal retries.  Three rather than
    v6's two, because the third is the one that rescues a long video whose
    stream address expired mid-transfer (see ``harvest_executor``)."""

    network_retries: int = 10
    fragment_retries: int = 10
    socket_timeout: float = 30.0
    concurrent_fragments: int = 4

    http_chunk_size: int = 10 * 1024 * 1024
    """Fetch progressive streams in 10 MiB ranged requests.  Short requests
    are less exposed to an address expiring mid-request and to throttling."""

    # ---- Environment -------------------------------------------------------
    probe_before_download: bool = True
    """Fully extract the first planned item before downloading anything, and
    stop with a plain diagnosis if YouTube refuses it.  This is the 'test one
    video first' idea of 13 December 2026, without spending a download."""

    # ---- Capacity preflight ----------------------------------------------
    capacity_headroom: float = 1.25
    capacity_floor_bytes: int = 2 * 1024 ** 3
    capacity_transient_multiple: float = 2.0
    capacity_enforce: bool = True
    """If False, the preflight still reports but does not refuse to proceed
    (for network mounts whose free-space report is untrustworthy)."""

    # ---- Reporting and the acoustic survey --------------------------------
    log_offender_cap: int = 40
    """Most failures listed on screen.  The report file always holds all."""

    survey_after_run: bool = False
    """Run the acoustic twin survey (Chromaprint ``fpcalc``) once the run is
    done.  Report-only; it never deletes."""

    def rate_seed(self) -> float:
        """Return the seed bytes-per-second figure for this run's mode."""
        return SEED_RATES_BYTES_PER_SEC.get(
            self.mode, SEED_RATES_BYTES_PER_SEC["video-max"])

    def describe(self) -> list[str]:
        """Render the settings as report lines, one ``name: value`` each."""
        lines = [f"{APP_NAME} {APP_VERSION}"]
        for name in self.__dataclass_fields__:
            value = getattr(self, name)
            if name == "sources":
                value = f"{len(value)} playlist(s)"
            lines.append(f"  {name}: {value}")
        return lines


#: Derive a variant of a frozen settings object.
amend = replace
