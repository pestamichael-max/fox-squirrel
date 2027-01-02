"""
fox_squirrel.tile_selection
===========================

Purpose
-------
Hold the operator's verdict upon each planned item -- kept or struck -- and
every operation by which that verdict may be amended, independently of any
means of display.

Design
------
The curation phase has two faces: a Tkinter grid of thumbnails for the
operator at the desk, and a plain-text *selection sheet* for the operator at a
terminal.  Both must reach identical conclusions from identical gestures, so
the state and its algebra are confined here, in a module that imports neither
Tk nor Pillow and is therefore exhaustively testable without a display.

Three kinds of tile are distinguished:

  1. **Live** -- an ordinary item, kept by default.
  2. **Previously struck** -- an item the operator struck on an earlier run,
     recorded in the ledger's exclusions; shown switched off, but freely
     reinstatable.  This spares him rejecting the same eighty items every
     time a playlist grows.
  3. **Dead** -- an item the source lists but will not serve (private or
     deleted).  Shown switched off and *locked*: no gesture can make it
     retrievable.  Dead tiles are moved to the end so that they neither
     interrupt the playlist's own order nor fill the first screen.

Bulk operations (all on, all off, invert, range) respect the lock and, where a
filter is active, respect the filter: "all off" beneath a filter of "live"
switches off only the live recordings the operator can see.  An operation
whose scope silently exceeded what was visible would be a trap.

Carried over from Nutcracker 7.1.0 (25 September 2026), where 22 tests
exercised it; unchanged in substance.

Sources
-------
  * yt-dlp lists unavailable YouTube playlist entries by default, and flat
    entries for private videos carry ``title: "[Private video]"`` with a null
    ``duration`` (yt-dlp issue #9835).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, Sequence

#: Placeholder titles yt-dlp assigns to listed-but-unserved entries; compared
#: case-insensitively after stripping.
DEAD_TITLES = frozenset({"[private video]", "[deleted video]", "[unavailable video]"})

#: Marks used in the selection sheet.
MARK_ON, MARK_OFF, MARK_DEAD = "[x]", "[ ]", "[-]"


@dataclass
class Tile:
    """One item as the operator sees it."""

    video_id: str
    title: str
    duration_s: float | None
    dead: bool = False
    previously_excluded: bool = False
    on: bool = True

    @property
    def locked(self) -> bool:
        """True where the operator may not alter the switch."""
        return self.dead


def is_dead(title: str | None, duration_s: float | None) -> bool:
    """Judge whether a flat entry denotes an unservable item.

    The title alone is decisive; an absent duration only corroborates, since
    live streams and premieres legitimately report none.
    """
    if title is None:
        return duration_s is None
    return title.strip().lower() in DEAD_TITLES


def format_duration(seconds: float | None) -> str:
    """Render a duration as H:MM:SS or M:SS; an unknown one as a dash."""
    if seconds is None or seconds < 0:
        return "-"
    whole = int(round(seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


@dataclass(frozen=True)
class Summary:
    """Aggregate figures for the grid's header line."""

    retained: int
    total: int
    dead: int
    seconds: float
    unknown_duration: int
    estimated_bytes: float | None


class Selection:
    """The ordered set of tiles and the operations upon them."""

    def __init__(self, tiles: Sequence[Tile]) -> None:
        self.tiles: list[Tile] = list(tiles)
        self._index = {t.video_id: i for i, t in enumerate(self.tiles)}
        self._visible: list[int] | None = None    # None means "all"
        self.anchor: int | None = None            # last click, for shift-ranges

    @classmethod
    def from_items(cls, items: Iterable[tuple[str, str | None, float | None]],
                   excluded: set[str]) -> "Selection":
        """Build from ``(video_id, title, duration_s)`` triples."""
        live: list[Tile] = []
        dead: list[Tile] = []
        for video_id, title, duration in items:
            text = title or video_id
            if is_dead(title, duration):
                dead.append(Tile(video_id, text, duration, dead=True, on=False))
                continue
            prior = video_id in excluded
            live.append(Tile(video_id, text, duration, previously_excluded=prior, on=not prior))
        return cls(live + dead)

    def __len__(self) -> int:
        return len(self.tiles)

    def position(self, video_id: str) -> int | None:
        """Index of ``video_id``, or None."""
        return self._index.get(video_id)

    # -- filtering -------------------------------------------------------

    def set_filter(self, text: str) -> list[int]:
        """Restrict visibility to tiles whose title or identifier contains every
        whitespace-separated term of ``text`` (case-insensitive, conjunctive, so
        that "live 2019" narrows rather than widens).  Empty restores all."""
        terms = [t for t in text.lower().split() if t]
        if not terms:
            self._visible = None
            return self.visible()
        self._visible = [i for i, t in enumerate(self.tiles)
                         if all(term in t.title.lower() or term in t.video_id.lower()
                                for term in terms)]
        self.anchor = None   # an anchor outside the new view would mislead
        return self.visible()

    def show_only(self, indices: Sequence[int]) -> list[int]:
        """Restrict visibility to exactly ``indices``, in that order: the
        grid's look-alike view, which sets each group of look-alikes side by
        side.  The bulk operations then act on these tiles alone, exactly as
        beneath a text filter.  ``set_filter`` (even with empty text) leaves
        this view."""
        self._visible = [i for i in indices if 0 <= i < len(self.tiles)]
        self.anchor = None
        return self.visible()

    def visible(self) -> list[int]:
        """Indices presently visible, in display order."""
        return list(range(len(self.tiles))) if self._visible is None else list(self._visible)

    # -- mutation --------------------------------------------------------

    def toggle(self, index: int) -> bool:
        """Invert one tile; return its new state.  Locked tiles do not move."""
        tile = self.tiles[index]
        if not tile.locked:
            tile.on = not tile.on
        self.anchor = index
        return tile.on

    def extend_to(self, index: int) -> None:
        """The shift-click: carry the anchor's state across the visible span
        to ``index``, reckoned in *display* positions so that beneath a filter
        the range covers exactly the tiles the operator sees between clicks."""
        if self.anchor is None:
            self.toggle(index)
            return
        order = self.visible()
        try:
            a, b = order.index(self.anchor), order.index(index)
        except ValueError:
            self.toggle(index)
            return
        lo, hi = sorted((a, b))
        state = self.tiles[self.anchor].on
        for pos in range(lo, hi + 1):
            tile = self.tiles[order[pos]]
            if not tile.locked:
                tile.on = state
        self.anchor = index

    def set_all(self, state: bool) -> None:
        """Switch every visible, unlocked tile to ``state``."""
        for i in self.visible():
            if not self.tiles[i].locked:
                self.tiles[i].on = state

    def set_each(self, states: dict[int, bool]) -> int:
        """Switch each visible, unlocked tile named in ``states`` to its
        given state, leaving every other tile as it was; return how many
        tiles changed.  The grid's experimental song guess uses this, so it
        respects the filter, the look-alike view and the lock exactly as the
        other bulk buttons do."""
        changed = 0
        for i in self.visible():
            if i in states and not self.tiles[i].locked and self.tiles[i].on != states[i]:
                self.tiles[i].on = states[i]
                changed += 1
        return changed

    def invert(self) -> None:
        """Invert every visible, unlocked tile."""
        for i in self.visible():
            if not self.tiles[i].locked:
                self.tiles[i].on = not self.tiles[i].on

    # -- conclusions -----------------------------------------------------

    def retained_ids(self) -> list[str]:
        """Identifiers switched on, in display order."""
        return [t.video_id for t in self.tiles if t.on]

    def newly_excluded(self) -> list[str]:
        """Live identifiers switched off that the ledger does not yet hold."""
        return [t.video_id for t in self.tiles
                if not t.on and not t.dead and not t.previously_excluded]

    def reinstated(self) -> list[str]:
        """Previously struck identifiers the operator switched back on."""
        return [t.video_id for t in self.tiles if t.on and t.previously_excluded]

    def dead_ids(self) -> list[str]:
        """Identifiers listed but not served."""
        return [t.video_id for t in self.tiles if t.dead]

    def summary(self, bytes_per_second: float | None = None) -> Summary:
        """Aggregate the kept set.  The byte estimate uses the same
        ``duration * rate`` model as the capacity preflight, so the figure the
        operator watches fall is the figure the preflight then tests."""
        seconds, unknown, retained = 0.0, 0, 0
        for t in self.tiles:
            if not t.on:
                continue
            retained += 1
            if t.duration_s is None:
                unknown += 1
            else:
                seconds += t.duration_s
        estimate = seconds * bytes_per_second if bytes_per_second else None
        return Summary(retained, len(self.tiles), sum(1 for t in self.tiles if t.dead),
                       seconds, unknown, estimate)


# --------------------------------------------------------------------------
# The selection sheet: the headless face of the same state.
# --------------------------------------------------------------------------

def write_sheet(path: str, selection: Selection) -> None:
    """Write ``selection`` as an editable plain-text sheet, one line per tile:
    mark, identifier, duration, title, separated by tabs.  Written to a
    temporary name and renamed, so an interrupted write never leaves a
    half-sheet that a later run would read as a mass exclusion."""
    lines = [
        "# Fox Squirrel selection sheet.",
        "# Change [x] to [ ] to strike an item; [ ] to [x] to reinstate it.",
        "# Lines marked [-] are private or deleted at the source and are ignored.",
        "# Save, then run again with the same --sheet path to proceed.",
        "",
    ]
    for t in selection.tiles:
        mark = MARK_DEAD if t.dead else (MARK_ON if t.on else MARK_OFF)
        title = t.title.replace("\t", " ").replace("\n", " ")
        lines.append(f"{mark}\t{t.video_id}\t{format_duration(t.duration_s)}\t{title}")
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    os.replace(temporary, path)


def apply_sheet(path: str, selection: Selection) -> list[str]:
    """Apply a sheet's marks; return complaints in GNU ``file:line:`` form.

    Identifiers the sheet names but the selection lacks are reported, not
    fatal: the playlist may have shed them since.  Tiles the sheet does not
    mention keep their default state, so that last week's sheet can be applied
    to a playlist that has since grown.
    """
    complaints: list[str] = []
    with open(path, encoding="utf-8-sig") as handle:
        for number, raw in enumerate(handle, start=1):
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            fields = line.split("\t")
            mark = fields[0].strip().lower()
            if len(fields) < 2:
                complaints.append(f"{path}:{number}: malformed line ignored")
                continue
            if mark == MARK_DEAD:
                continue
            if mark not in (MARK_ON, MARK_OFF):
                complaints.append(f"{path}:{number}: unknown mark {fields[0]!r} ignored")
                continue
            index = selection.position(fields[1].strip())
            if index is None:
                complaints.append(f"{path}:{number}: {fields[1].strip()} is no longer planned")
                continue
            if not selection.tiles[index].locked:
                selection.tiles[index].on = mark == MARK_ON
    return complaints
