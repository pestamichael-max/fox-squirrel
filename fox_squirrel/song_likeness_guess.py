"""
fox_squirrel.song_likeness_guess
================================

Purpose
-------
EXPERIMENTAL.  Guess, from a planned item's title and running time alone,
whether it is a piece of music or something else found in the same playlists
(a review, a news report, a podcast episode, a reaction, a tutorial), so that
the grid's "Guess songs (experimental)" button can pre-select the music for
the operator to check.  The operator asked for this on 2 January 2027 "with
the full acknowledgment that this is meant to be double checked", and chose
the same day to judge by title and length only, without the uploader's name.

Design
------
**Evidence, weighed.**  ``score`` adds up signals found in the title:

  * music words and phrases (``MUSIC_SIGNALS``: "official video", "remix",
    "feat", "extended mix", "dj set", genre names and the like), +2 each;
  * the "Artist - Title" shape (a spaced dash, hyphen or en dash between two
    non-empty halves), +1;
  * words that mark talk rather than music (``TALK_SIGNALS``: "review",
    "reaction", "podcast", "episode", "interview", "news", "tutorial",
    "explained" and the like), -4 each, so that one of them outweighs a
    music word together with the dash shape ("Album review: Artist - Song
    (Official Video)" is a review);
  * the running time: +1 between 1:30 and 12:00, the span of nearly all
    released tracks; -1 under one minute (clips and Shorts); nothing for
    longer items, because an hour-long DJ set and an hour-long podcast are
    equally common in the operator's playlists and length cannot tell them
    apart.

**Three verdicts, not two.**  ``guess`` returns ``SONG`` for a score of 2 or
more, ``NOT_SONG`` for a score below 0, and ``UNSURE`` otherwise.  The button
switches songs on and not-songs off and *leaves unsure items as they were*,
so that, for instance, a plainly titled hour-long set the operator had kept
is not struck on a guess.  It then says how many of each it found.

**Limits, stated.**  Without the uploader's name (the option declined on
2 January 2027) a song with a plain title and a long running time stays
unsure, and a talk episode titled like a track may pass as a song.  The word
lists are English; other languages fall to the length and dash signals.
Every word list and weight is a named constant, so a correction after use is
one line.

This module imports neither Tk nor Pillow, so it is tested without a display.

Sources
-------
  * The operator's request and choice of 2 January 2027 (see Purpose).
  * Typical lengths of released recordings: the great majority of singles
    fall between about two and five minutes, and extended club mixes rarely
    exceed ten to twelve; the 1:30 to 12:00 band is set to include both.
"""

from __future__ import annotations

import re
import unicodedata

#: The three verdicts.
SONG, NOT_SONG, UNSURE = "song", "not a song", "unsure"

#: Words and phrases that mark music; each found adds ``MUSIC_WEIGHT``.
MUSIC_SIGNALS = (
    "official video", "official music video", "official audio", "music video",
    "lyric video", "lyrics", "visualizer", "visualiser", "remix", "bootleg",
    "extended mix", "radio edit", "club mix", "original mix", "vip", "flip",
    "feat", "ft", "prod", "instrumental", "acapella", "a cappella", "cover",
    "dj set", "live set", "boiler room", "essential mix", "mixtape",
    "dubstep", "riddim", "drum and bass", "dnb", "jungle", "house", "techno",
    "trance", "phonk", "breakcore", "lofi", "lo fi", "hardstyle", "garage",
    "trap", "synthwave", "vocaloid", "hatsune miku", "kasane teto", "amv",
)

#: Words and phrases that mark talk; each found adds ``TALK_WEIGHT``.
TALK_SIGNALS = (
    "review", "reviews", "reaction", "reacts", "reacting", "podcast",
    "episode", "interview", "news", "tutorial", "how to", "explained",
    "explaining", "documentary", "unboxing", "trailer", "gameplay",
    "lets play", "vlog", "lecture", "debate", "q a", "ama", "analysis",
    "top 10", "top ten", "ranking", "tier list", "shorts", "breakdown of",
    "commentary", "discussion", "live stream", "livestream", "stream vod",
)

MUSIC_WEIGHT, TALK_WEIGHT, DASH_WEIGHT = 2, -4, 1

#: Running times, in seconds, that count for and against a song.
SONG_SPAN_S = (90.0, 720.0)
CLIP_LIMIT_S = 60.0

#: Least score for a song; scores below zero are not songs.
SONG_THRESHOLD = 2

_NON_WORD = re.compile(r"[^\w]+")
_ARTIST_DASH = re.compile(r"\S\s+[-\u2013\u2014]\s+\S")


def _plain(title: str) -> str:
    """Title folded to lower-case words separated by single spaces, accents
    removed, padded with a space at each end so phrase matching can insist
    on whole words (" ft " must not match inside " left ")."""
    folded = unicodedata.normalize("NFKD", title.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = folded.replace("'", "")            # "let's" -> "lets"
    return " " + " ".join(w for w in _NON_WORD.split(folded) if w) + " "


def _count(plain: str, phrases: tuple[str, ...]) -> int:
    """How many of ``phrases`` occur in ``plain`` as whole words."""
    return sum(1 for phrase in phrases if f" {phrase} " in plain)


def score(title: str, duration_s: float | None) -> int:
    """The weighed evidence that an item is music (see the module docstring)."""
    plain = _plain(title)
    total = MUSIC_WEIGHT * _count(plain, MUSIC_SIGNALS) + TALK_WEIGHT * _count(plain, TALK_SIGNALS)
    if _ARTIST_DASH.search(title):
        total += DASH_WEIGHT
    if duration_s is not None:
        if SONG_SPAN_S[0] <= duration_s <= SONG_SPAN_S[1]:
            total += 1
        elif duration_s < CLIP_LIMIT_S:
            total -= 1
    return total


def guess(title: str, duration_s: float | None) -> str:
    """``SONG``, ``NOT_SONG`` or ``UNSURE`` for one item."""
    value = score(title, duration_s)
    if value >= SONG_THRESHOLD:
        return SONG
    if value < 0:
        return NOT_SONG
    return UNSURE
