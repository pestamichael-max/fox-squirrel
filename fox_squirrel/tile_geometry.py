"""
fox_squirrel.tile_geometry
==========================

Purpose
-------
Compute where each tile sits on the curation canvas, which tiles a given
scroll position exposes, and which tile a click struck.

Design
------
The arithmetic is kept apart from Tk so that it can be tested without a
display, and because it is exactly the arithmetic most prone to an off-by-one
that would toggle the tile *beside* the one clicked.  Coordinates are canvas
coordinates (scroll-adjusted), in pixels, origin top left.

A tile is a 16:9 picture over a two-line title band; the switch sits at the
band's right end.  A click anywhere on the tile toggles it, because a target
the size of a whole tile is what makes three hundred decisions bearable.

``visible_positions`` treats the viewport as the half-open band
``[top, top + height)``; Nutcracker 7.1.0's first draft counted the bottom
edge as inside, and so requested one row too many.  The corrected form is
kept here.  It is also what makes the grid *windowed*: the dialog draws only
the positions this function returns, plus overscan, so that a playlist of
three thousand items keeps a few hundred canvas items alive rather than
twenty-seven thousand (the 3,000-item patch offered on 25 September 2026).

Sources
-------
  * Nutcracker 7.1.0 ``layout`` module (25 September 2026), carried over.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metrics:
    """Fixed dimensions of the grid, in pixels."""

    thumb_w: int = 192
    thumb_h: int = 108          # 16:9
    band_h: int = 46            # title band beneath the picture
    gap: int = 12
    margin: int = 12
    switch_w: int = 34
    switch_h: int = 18

    @property
    def tile_w(self) -> int:
        return self.thumb_w

    @property
    def tile_h(self) -> int:
        return self.thumb_h + self.band_h

    @property
    def pitch_x(self) -> int:
        return self.tile_w + self.gap

    @property
    def pitch_y(self) -> int:
        return self.tile_h + self.gap


def columns_for(width: int, m: Metrics) -> int:
    """How many tiles fit across ``width``; never fewer than one."""
    return max(1, (width - 2 * m.margin + m.gap) // m.pitch_x)


def tile_origin(position: int, cols: int, m: Metrics) -> tuple[int, int]:
    """Top-left corner of the tile at display ``position``."""
    row, col = divmod(position, cols)
    return m.margin + col * m.pitch_x, m.margin + row * m.pitch_y


def content_height(count: int, cols: int, m: Metrics) -> int:
    """Total scrollable height for ``count`` tiles."""
    rows = (count + cols - 1) // cols if count else 0
    return 2 * m.margin + max(0, rows * m.pitch_y - m.gap)


def visible_positions(top: float, height: float, count: int, cols: int, m: Metrics,
                      overscan_rows: int = 1) -> range:
    """Display positions intersecting ``[top, top + height)``, widened by
    ``overscan_rows`` whole rows each way so that the next row's pictures are
    already on their way before it scrolls into view."""
    if count == 0:
        return range(0)
    first_row = int((top - m.margin) // m.pitch_y) - overscan_rows
    last_row = int((top + height - 1 - m.margin) // m.pitch_y) + overscan_rows
    first = max(0, first_row * cols)
    last = min(count, (last_row + 1) * cols)
    return range(first, max(first, last))


def hit(x: float, y: float, count: int, cols: int, m: Metrics) -> int | None:
    """Display position under canvas point ``(x, y)``, or None.  Points in the
    gutters hit nothing, so a click on empty space never toggles a neighbour."""
    cx, cy = x - m.margin, y - m.margin
    if cx < 0 or cy < 0:
        return None
    col, off_x = divmod(int(cx), m.pitch_x)
    row, off_y = divmod(int(cy), m.pitch_y)
    if col >= cols or off_x >= m.tile_w or off_y >= m.tile_h:
        return None
    position = row * cols + col
    return position if position < count else None


def switch_box(position: int, cols: int, m: Metrics) -> tuple[int, int, int, int]:
    """Bounding box ``(x0, y0, x1, y1)`` of the switch on a tile."""
    x, y = tile_origin(position, cols, m)
    x1 = x + m.tile_w - 6
    x0 = x1 - m.switch_w
    y0 = y + m.thumb_h + (m.band_h - m.switch_h) // 2
    return x0, y0, x1, y0 + m.switch_h
