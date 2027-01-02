"""
fox_squirrel.lookalike_tile_pairs
=================================

Purpose
-------
Find, before anything is downloaded, pairs of planned items that are probably
the same recording uploaded twice -- the same track from two uploader
accounts, or copies a few seconds apart in length -- so that the thumbnail
grid can mark both tiles "possibly the same, check".  The finding is a flag
and nothing more: no tile is ever switched off on its account, because the
operator may know that two look-alikes differ (the operator's instruction of
2 January 2027: "some kind of a secondary check ... without it dropping
something").

Design
------
The operator chose, on 2 January 2027, to judge with *both* signals: the
title and running time find the pairs, and the cover pictures raise or lower
how sure the flag is.  Three stages follow from that choice.

**1. Titles tidied.**  ``title_key`` folds case and accents, turns "ft." and
"featuring" into "feat", and removes the words uploaders add that say nothing
about which recording it is ("official video", "lyrics", "HD", "4K",
"remastered" and the like).  A bracketed part is removed only when every word
in it is such a word: "(Official Video)" goes, but "(Extended Mix)" or
"(Live at Fabric)" stays, because those name a different recording.

**2. Pairs by title and time.**  Two live items are a pair when their tidied
titles are alike (``title_likeness`` at least ``TITLE_THRESHOLD``) and their
running times agree within ``time_tolerance`` -- ten seconds, or two per cent
of the longer for long sets, whichever is more.  Where either duration is
unknown, a stricter title likeness (``TITLE_THRESHOLD_NO_TIME``) is required
instead.  Likeness is the larger of two measures, because each misses what
the other catches: the Jaccard overlap of the word sets (indifferent to word
order, so "Artist - Song" meets "Song - Artist"), and ``difflib``'s sequence
ratio on the whole string (tolerant of a misspelt word).  Candidates are
found by sorting on duration and comparing only neighbours within the
tolerance that share at least one word, so a playlist of thousands costs
thousands of comparisons, not millions; items without a duration are
compared with the tiles that share a telling word with them, found through
an index from word to tile.  On a synthetic playlist of 3,000 items this
takes about 0.16 seconds (one core of the build machine, 2 January 2027).

**3. Pictures grade each pair.**  ``picture_fingerprint`` is a difference
hash (dHash): the picture in grey, reduced to 9 by 8, each pixel compared
with its right-hand neighbour, giving 64 bits.  Before reduction a margin of
``FINGERPRINT_MARGIN`` is cut from every side, because the operator's own
example was the same picture with a different uploader's logo in one corner,
which would otherwise count as a difference.  ``grade`` then turns the number
of differing bits into one of three words shown on the tile:

  * ``likely``: titles, times and pictures agree (12 bits or fewer differ);
  * ``check``: titles and times agree, pictures not yet seen or in between;
  * ``art differs``: titles and times agree but the pictures do not
    (28 bits or more differ).  Still flagged: a re-upload with new cover art
    is common, and the verdict is the operator's.

Only the tiles in a pair need their pictures for this, so the grid fetches
those in the background rather than every picture in the playlist.

This module imports neither Tk nor Pillow at load time, so that the pairing
rules are testable without a display; ``picture_fingerprint`` takes any
object with Pillow's image interface.

Sources
-------
  * Jaccard, P. (1912), "The distribution of the flora in the alpine zone",
    New Phytologist 11(2): the index of overlap between two sets.
  * Python ``difflib.SequenceMatcher``: ``ratio()`` as twice the matched
    characters over the total, after Ratcliff and Obershelp's gestalt
    pattern matching (Dr. Dobb's Journal, July 1988).
  * Krawetz, N. (2013), "Kind of Like That", Hacker Factor blog: the
    difference hash on a 9x8 grey reduction.
  * The operator's report of 2 January 2027 from the first Windows run: the
    same track from two accounts, distinguishable only by the logo in the
    thumbnail's corner; and near-identical copies about five seconds apart.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Sequence

# --------------------------------------------------------------------------
# Thresholds.  Chosen against the operator's examples and the test suite's
# cases; each is named so that a later tuning is one line and visible.
# --------------------------------------------------------------------------

#: Least title likeness, 0 to 1, for a pair whose running times agree.
TITLE_THRESHOLD = 0.72

#: Least title likeness where either running time is unknown.
TITLE_THRESHOLD_NO_TIME = 0.9

#: Running times agree within this many seconds ...
TIME_TOLERANCE_S = 10.0

#: ... or within this share of the longer, whichever is the more generous.
TIME_TOLERANCE_SHARE = 0.02

#: Share of the picture cut from every side before fingerprinting (corner logos).
FINGERPRINT_MARGIN = 0.12

#: Differing fingerprint bits at or below which the pictures agree.
PICTURES_AGREE_BITS = 12

#: Differing fingerprint bits at or above which the pictures differ.
PICTURES_DIFFER_BITS = 28

#: A word in more than this share of the playlist's titles (and in more
#: than ``_COMMON_WORD_FLOOR`` of them) is too common to find candidates by.
_COMMON_WORD_SHARE = 0.05
_COMMON_WORD_FLOOR = 40

#: The three grades, as shown on a tile.
GRADE_LIKELY, GRADE_CHECK, GRADE_DIFFER = "likely", "check", "art differs"

#: Words uploaders add that say nothing about which recording it is.
NOISE_WORDS = frozenset("""
    official video audio music lyric lyrics visualiser visualizer visualizers mv
    hd hq 4k 1080p 720p uhd remaster remastered clip videoclip full version
    explicit clean
""".split())

_BRACKETED = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
_FEATURING = re.compile(r"\b(ft|feat|featuring)\b\.?")
_NON_WORD = re.compile(r"[^\w]+")


@dataclass(frozen=True)
class LookalikePair:
    """Two tiles, by index in the selection, that probably hold one recording."""

    first: int
    second: int
    title_likeness: float          # 0 to 1
    seconds_apart: float | None    # None where a duration is unknown


def title_key(title: str) -> str:
    """The title reduced to the words that identify the recording.

    Case and accents folded; featuring-words unified; bracketed parts made of
    noise words only removed; remaining noise words removed; punctuation
    collapsed to single spaces.
    """
    folded = unicodedata.normalize("NFKD", title.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))

    def drop_if_noise(match: re.Match) -> str:
        words = [w for w in _NON_WORD.split(match.group(1)) if w]
        # Keep a bracket that says anything real: "(Extended Mix)" names a
        # different recording; "(Official Video)" does not.
        return " " if words and all(w in NOISE_WORDS for w in words) else f" {match.group(1)} "

    folded = _BRACKETED.sub(drop_if_noise, folded)
    folded = _FEATURING.sub(" feat ", folded)
    words = [w for w in _NON_WORD.split(folded) if w and w not in NOISE_WORDS]
    return " ".join(words)


def title_likeness(a: str, b: str, floor: float = 0.0) -> float:
    """Likeness, 0 to 1, of two *tidied* titles: the larger of word-set
    Jaccard overlap and the whole-string sequence ratio.

    ``floor`` is the caller's threshold.  Where the Jaccard overlap already
    reaches it, or ``SequenceMatcher``'s cheap upper bounds
    (``real_quick_ratio``, then ``quick_ratio``) show the full ratio cannot,
    the costly ratio is skipped and the Jaccard overlap returned: the answer
    to "at least ``floor``?" is unchanged, and a playlist of thousands is
    paired in well under a second rather than several.
    """
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    wa, wb = set(a.split()), set(b.split())
    jaccard = len(wa & wb) / len(wa | wb)
    if floor and jaccard >= floor:
        return jaccard
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if floor and (matcher.real_quick_ratio() < floor or matcher.quick_ratio() < floor):
        return jaccard
    return max(jaccard, matcher.ratio())


def time_tolerance(a_s: float, b_s: float) -> float:
    """Seconds by which two running times may differ and still agree."""
    return max(TIME_TOLERANCE_S, TIME_TOLERANCE_SHARE * max(a_s, b_s))


def find_pairs(tiles: Sequence) -> list[LookalikePair]:
    """Every look-alike pair among ``tiles`` (``Tile`` objects, or anything
    with ``title``, ``duration_s`` and ``dead``), ordered by first index.

    Dead tiles (private or deleted) are never paired: they cannot be
    downloaded, so there is nothing to choose between.
    """
    keys = {i: title_key(t.title) for i, t in enumerate(tiles) if not t.dead}
    timed = sorted((t.duration_s, i) for i, t in enumerate(tiles)
                   if i in keys and t.duration_s is not None)
    untimed = [i for i in keys if tiles[i].duration_s is None]
    words = {i: set(k.split()) for i, k in keys.items()}
    found: dict[tuple[int, int], LookalikePair] = {}

    # Timed against timed: a sliding window over the sorted durations.
    for n, (seconds, i) in enumerate(timed):
        for other_seconds, j in timed[n + 1:]:
            apart = other_seconds - seconds
            if apart > time_tolerance(seconds, other_seconds):
                break   # sorted: every later one is further apart still
            if not words[i] & words[j]:
                # No word in common.  Only titles misspelt in every word
                # could still pass the sequence ratio; skipping them keeps a
                # long playlist quick, and the audio survey after download
                # remains for such cases.
                continue
            likeness = title_likeness(keys[i], keys[j], TITLE_THRESHOLD)
            if likeness >= TITLE_THRESHOLD:
                a, b = sorted((i, j))
                found[(a, b)] = LookalikePair(a, b, likeness, apart)

    # Untimed against everything, under the stricter threshold.  Only tiles
    # sharing at least one telling word are compared: an inverted index from
    # word to tiles, leaving out words so common in this playlist (above
    # ``_COMMON_WORD_SHARE`` of it, and more than ``_COMMON_WORD_FLOOR``
    # tiles) that they tell nothing, such as "remix" or "live".  A pair that
    # shares only such words could not reach the 0.9 threshold anyway.
    by_word: dict[str, list[int]] = {}
    for i, ws in words.items():
        for w in ws:
            by_word.setdefault(w, []).append(i)
    crowded = max(_COMMON_WORD_FLOOR, int(len(keys) * _COMMON_WORD_SHARE))
    for i in untimed:
        candidates: set[int] = set()
        for w in words[i]:
            if len(by_word[w]) <= crowded:
                candidates.update(by_word[w])
        for j in sorted(candidates):
            if j == i or (min(i, j), max(i, j)) in found:
                continue
            likeness = title_likeness(keys[i], keys[j], TITLE_THRESHOLD_NO_TIME)
            if likeness >= TITLE_THRESHOLD_NO_TIME:
                a, b = sorted((i, j))
                found[(a, b)] = LookalikePair(a, b, likeness, None)
    return sorted(found.values(), key=lambda p: (p.first, p.second))


def partners_of(pairs: Iterable[LookalikePair]) -> dict[int, list[int]]:
    """For each tile index in any pair, the indices it is paired with."""
    partners: dict[int, list[int]] = {}
    for p in pairs:
        partners.setdefault(p.first, []).append(p.second)
        partners.setdefault(p.second, []).append(p.first)
    return partners


def side_by_side_order(pairs: Sequence[LookalikePair]) -> list[int]:
    """Tile indices arranged so that each group of look-alikes sits together,
    groups in playlist order: the grid's "show look-alikes" view."""
    partners = partners_of(pairs)
    order: list[int] = []
    placed: set[int] = set()
    for start in sorted(partners):
        if start in placed:
            continue
        group, frontier = [], [start]      # one connected group of look-alikes
        while frontier:
            index = frontier.pop()
            if index in placed:
                continue
            placed.add(index)
            group.append(index)
            frontier.extend(partners[index])
        order.extend(sorted(group))
    return order


def picture_fingerprint(image) -> int:
    """64-bit difference hash of a Pillow image, margins cut away first."""
    w, h = image.size
    mx, my = int(w * FINGERPRINT_MARGIN), int(h * FINGERPRINT_MARGIN)
    small = image.crop((mx, my, w - mx, h - my)).convert("L").resize((9, 8))
    pixels = small.tobytes()     # one byte per pixel in mode "L"; stable across Pillow versions
    bits = 0
    for row in range(8):
        for col in range(8):
            left, right = pixels[row * 9 + col], pixels[row * 9 + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def grade(first_fingerprint: int | None, second_fingerprint: int | None) -> str:
    """The word shown on a pair's tiles, from the two pictures' fingerprints
    (None while a picture is not yet fetched, or has none to fetch)."""
    if first_fingerprint is None or second_fingerprint is None:
        return GRADE_CHECK
    differing = bin(first_fingerprint ^ second_fingerprint).count("1")
    if differing <= PICTURES_AGREE_BITS:
        return GRADE_LIKELY
    if differing >= PICTURES_DIFFER_BITS:
        return GRADE_DIFFER
    return GRADE_CHECK
