"""
fox_squirrel.acoustic_twin_survey
=================================

Purpose
-------
Find files in the destination folder that are probably the same recording
under different identifiers -- the label's upload, the artist's auto-generated
"Topic" upload, an aggregator's, and somebody's with a static picture -- and
*report* them.  It never deletes, moves or renames anything.

Design
------
Identifier deduplication catches every case of one video in several
playlists, and none of the case that dominates a music collection: four
uploads, four identifiers, four files, one piece of music.  Only acoustic
comparison resolves that.

  1. **Fingerprint.**  Chromaprint's ``fpcalc -raw -json -length 120`` yields,
     for the first two minutes of each file, a sequence of 32-bit
     sub-fingerprints (about eight per second) and the file's duration.
     ``fpcalc`` decodes through FFmpeg and reads video containers as readily
     as audio ones.
  2. **Bucket by duration.**  Only files whose durations agree within
     ``max(3 s, 2 %)`` are compared, which turns an n-squared survey of a
     thousand files into a few thousand comparisons.
  3. **Align and score.**  For each candidate pair, the two sequences are
     slid against each other over ``+-_MAX_OFFSET`` sub-fingerprints (about
     five seconds, enough to absorb a silent intro), and at each offset the
     mean proportion of agreeing bits over the overlap is taken.  The best
     offset's score is the pair's similarity.
  4. **Cluster.**  Pairs at or above ``THRESHOLD`` are joined by union-find,
     and each cluster of two or more is reported with every member's name,
     duration and size, largest first, so that the operator can see which
     upload is likely the best.

**Why report-only.**  Perceptual matching has a small but non-zero
false-positive rate: two takes of one piece by one performer, or a remix
whose first two minutes follow the original, can cross any threshold.  An
automated process holding delete authority over a DJ's crate on that basis is
not an acceptable arrangement.  The decision stays with the operator.

If ``fpcalc`` is absent the survey says so and does nothing.

Sources
-------
  * Chromaprint documentation and ``fpcalc --help``: ``-raw`` prints the
    uncompressed sub-fingerprint integers, ``-json`` the machine-readable
    form, ``-length`` the seconds analysed.
  * Lalinský, L., "How does Chromaprint work?" (2011): 32-bit sub-fingerprints
    from chroma features; similarity by bit-error rate between aligned
    sequences, which is the measure used here.
  * Magpie 7.0.0 ``fingerprint`` design (30 July 2026): bucket by duration,
    align over a bounded window, cluster, report only.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable

from .disk_capacity_preflight import human_bytes

Log = Callable[[str], None]

#: Mean bit agreement at or above which two files are reported as twins.
THRESHOLD = 0.88

#: Largest alignment shift tried, in sub-fingerprints (~0.124 s each).
_MAX_OFFSET = 40

#: Fewest overlapping sub-fingerprints for a comparison to count.
_MIN_OVERLAP = 60

#: File extensions surveyed.
MEDIA_EXTENSIONS = (".mkv", ".mp4", ".webm", ".m4a", ".mp3", ".opus", ".ogg", ".flac", ".wav")


@dataclass
class Print:
    """One file's fingerprint."""

    path: str
    duration: float
    codes: list[int]


def bit_agreement(a: list[int], b: list[int], offset: int) -> tuple[float, int]:
    """Mean proportion of agreeing bits with ``b`` shifted by ``offset``;
    returns ``(score, overlap)``."""
    if offset >= 0:
        pairs = zip(a[offset:], b)
    else:
        pairs = zip(a, b[-offset:])
    agree = total = 0
    for x, y in pairs:
        agree += 32 - bin((x ^ y) & 0xFFFFFFFF).count("1")
        total += 32
    return (agree / total if total else 0.0), total // 32


def similarity(a: list[int], b: list[int]) -> float:
    """Best mean bit agreement over every offset in the window."""
    best = 0.0
    for offset in range(-_MAX_OFFSET, _MAX_OFFSET + 1):
        score, overlap = bit_agreement(a, b, offset)
        if overlap >= _MIN_OVERLAP and score > best:
            best = score
    return best


def fingerprint(path: str, fpcalc: str, runner: Callable = subprocess.run) -> Print | None:
    """Run ``fpcalc`` on one file; None if it cannot be fingerprinted."""
    try:
        done = runner([fpcalc, "-raw", "-json", "-length", "120", path],
                      capture_output=True, text=True, timeout=120)
        data = json.loads(done.stdout or "{}")
        codes = [int(c) & 0xFFFFFFFF for c in data.get("fingerprint", [])]
        return Print(path, float(data.get("duration", 0.0)), codes) if codes else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def cluster(prints: list[Print]) -> list[list[Print]]:
    """Group probable twins; return clusters of two or more, largest first."""
    parent = list(range(len(prints)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(prints)), key=lambda i: prints[i].duration)
    for pos, i in enumerate(order):
        for j in order[pos + 1:]:
            gap = prints[j].duration - prints[i].duration
            if gap > max(3.0, 0.02 * prints[i].duration):
                break   # sorted by duration: nothing further can qualify
            if find(i) != find(j) and similarity(prints[i].codes, prints[j].codes) >= THRESHOLD:
                parent[find(j)] = find(i)
    groups: dict[int, list[Print]] = {}
    for i in range(len(prints)):
        groups.setdefault(find(i), []).append(prints[i])
    found = [g for g in groups.values() if len(g) > 1]
    return sorted(found, key=len, reverse=True)


def survey(folder: str, report_path: str, log: Log,
           fpcalc: str | None = None, runner: Callable = subprocess.run) -> int | None:
    """Survey ``folder``; write the findings to ``report_path``.

    Returns the number of clusters found, or None if ``fpcalc`` is absent.
    """
    fpcalc = fpcalc or shutil.which("fpcalc")
    if not fpcalc:
        log("Sound-alike survey skipped: fpcalc (Chromaprint) is not on PATH.  "
            "Download it from acoustid.org/chromaprint and put fpcalc.exe beside ffmpeg.")
        return None
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(MEDIA_EXTENSIONS))
    log(f"Sound-alike survey: fingerprinting {len(names)} file(s) ...")
    prints = [p for p in (fingerprint(os.path.join(folder, n), fpcalc, runner) for n in names) if p]
    groups = cluster(prints)
    lines = ["Fox Squirrel -- probable duplicate recordings (report only; nothing deleted)",
             "=" * 72,
             f"Files fingerprinted: {len(prints)} of {len(names)}",
             f"Clusters found:      {len(groups)}", ""]
    for number, group in enumerate(groups, start=1):
        lines.append(f"Cluster {number}:")
        for member in sorted(group, key=lambda p: os.path.getsize(p.path), reverse=True):
            lines.append(f"  {os.path.basename(member.path)}   "
                         f"({member.duration:.0f} s, {human_bytes(os.path.getsize(member.path))})")
        lines.append("")
    with open(report_path, "w", encoding="utf-8", errors="replace") as handle:
        handle.write("\n".join(lines))
    log(f"Sound-alike survey: {len(groups)} cluster(s); see {os.path.basename(report_path)}.")
    return len(groups)
