"""
fox_squirrel.curation_grid
==========================

Purpose
-------
Present the planned items as a scrolling grid of cover pictures, each with a
switch, so that the operator may strike what does not matter before a single
byte is downloaded or a single byte of disk is budgeted.

Design
------
**One canvas, windowed.**  Every tile is a handful of items on one
``tk.Canvas``, never a Frame with widgets of its own.  Nutcracker 7.1.0 drew
every tile at once, which its own author reckoned at about 27,000 canvas items
and a perceptible stall for a 3,000-item playlist.  This grid draws only the
tiles ``tile_geometry.visible_positions`` reports for the current scroll
position, plus overscan, and redraws that window as the operator scrolls; the
canvas therefore holds a few hundred items whatever the playlist's length.

**Pictures held, but not all.**  Tk keeps each decoded picture uncompressed,
about 80 KiB at 192x108.  At most ``_PHOTO_CAP`` are kept alive, the least
recently shown evicted first; an evicted picture returns instantly from the
fetcher's disk cache when its tile next comes into view.

**Palette.**  The grid wears the look of the window that opened it (light,
dark or developer; see ``desk_colour_schemes``), handed in as ``GridColours``.
In every look one colour, the accent, is reserved for one thing only, a
switch that is on.  An off tile is not recoloured but veiled, so that its
picture stays legible for an operator who changes his mind.  (The bark-brown
palette of the first draft gave way to the three looks on 30 December 2026.)

**A window of its own size.**  The grid opens at most of the screen and may
be resized from any edge, maximised, or put full screen (the button in the
header, or F11), the tiles reflowing into however many columns the width
allows.  It is deliberately *not* marked transient for the desk window:
Windows gives a transient window no maximise box, which is how the first
Windows run (2 January 2027) found the grid stuck at its opening size.
Modality is kept by the grab alone.  In full screen, Escape leaves full
screen rather than cancelling the run, so that the key an operator reaches
for to get out of full screen never throws away his choices.

**Running time on its own line.**  Each tile shows its running time in a
larger, bold face at the left of the line that also holds the switch, below
the title, rather than in the picture's corner, where it was illegible on
more than half the pictures (the operator's report of 2 January 2027).

**Look-alike flags.**  On opening, ``lookalike_tile_pairs.find_pairs``
pairs items that are probably one recording uploaded twice, by tidied title
and running time.  Each tile in a pair carries a blue badge across the top of
its picture, "#12 ≈ #214: check", giving its own playlist number and its
partner's and saying how sure the flag is; the pictures of the paired tiles
alone are fetched in the background and fingerprinted, and each arriving
fingerprint re-grades its pairs ("likely", "check", "art differs").  The
header's "Look-alikes" button sets each group side by side, with the bulk
buttons then acting on those tiles only, as beneath a filter; pressing it
again shows everything.  The flag never switches anything: the operator
decides.  The badge is blue, never the orange that means "switch on", and
always carries words, so it reads the same to every kind of colour vision.

**Guess songs (experimental).**  A fourth bulk button, labelled as
experimental, asks ``song_likeness_guess`` about each tile shown, from its
title and running time alone (the operator's choice of 2 January 2027): it
switches on what looks like music, switches off what looks like talk
(reviews, news, podcasts, reactions), leaves the unsure as they were, and
says how many of each it found, with a reminder to check.  Like the other
bulk buttons it acts only on the tiles shown and never on a locked one;
"All on" undoes it.

**Scroll bar.**  A quarter larger than the theme's own, as everywhere in Fox
Squirrel (see ``desk_colour_schemes.scrollbar_thickness``).

**Gestures.**  Click a tile: toggle it.  Shift-click: carry the last-clicked
tile's state across every tile between.  Type in the filter: narrow the grid,
whereupon the bulk buttons act only on what is shown.  Escape cancels the
run; Ctrl+Return proceeds.  The wheel scrolls on every platform.

**Thread discipline.**  The runner works on a background thread; Tk lives on
the main thread.  ``TkChooser`` bridges them: the runner calls it and blocks
on an Event; the main thread, polling a queue, opens the dialog and releases
the runner with the verdict.  Should the main window be destroyed while the
runner waits, the chooser answers "cancel" rather than leave the worker
blocked for ever.

Sources
-------
  * Tk canvas(n): ``-stipple`` renders a veil on X11 only; on Windows and macOS
    it is ignored, so there the veil is drawn solid and slightly offset.
  * Tk bind(n): X11 delivers wheel motion as Button-4/5; Windows and macOS send
    ``<MouseWheel>`` with a signed delta (multiples of 120 on Windows).
  * Tkinter ``wait_window`` runs a nested event loop until the window is
    destroyed: a modal dialog that blocks its caller while the rest repaints.
  * Nutcracker 7.1.0 ``curation`` module (25 September 2026), from which the
    gestures, ``TkChooser`` and the painting logic descend.
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from collections import OrderedDict
from tkinter import messagebox, ttk

from . import APP_NAME
from . import lookalike_tile_pairs as lookalikes
from . import song_likeness_guess as song_guess
from . import tile_geometry as geometry
from .desk_colour_schemes import (DEFAULT_SCHEME, SCHEMES, GridColours,
                                  scrollbar_thickness)
from .disk_capacity_preflight import human_bytes
from .thumbnail_fetcher import ThumbnailFetcher
from .tile_selection import Selection, format_duration

try:
    from PIL import ImageTk
except ImportError:  # pragma: no cover
    ImageTk = None  # type: ignore[assignment]

# --------------------------------------------------------------------------
# Tokens.
# --------------------------------------------------------------------------

#: Colours when no look is handed in (the light scheme's); the desk window
#: hands in the grid colours of whichever look it is wearing.
DEFAULT_GRID_COLOURS = SCHEMES[DEFAULT_SCHEME].grid

#: Characters of title shown on a tile; the band holds two lines at this width.
TITLE_CHARS = 58

#: Share of the screen's width and height the grid opens at (it may then be
#: resized, maximised or put full screen).
_OPENING_SHARE = 0.85

#: Smallest opening size, in pixels: the size the grid always had before.
_OPENING_FLOOR = (1100, 760)

#: Workers fetching the paired tiles' pictures for fingerprinting; fewer than
#: the display's six, so that what is on screen is never starved.
_FINGERPRINT_WORKERS = 3

#: A tile with several look-alikes wears the surest grade among its pairs.
_GRADE_RANK = {lookalikes.GRADE_LIKELY: 0, lookalikes.GRADE_CHECK: 1,
               lookalikes.GRADE_DIFFER: 2}

#: Most decoded pictures kept alive at once.
_PHOTO_CAP = 400

#: Whole rows drawn beyond the viewport, above and below.
_OVERSCAN_ROWS = 2

_POLL_MS = 60
_SHIFT_MASK = 0x0001


def _fonts(windowing: str) -> tuple[tuple, tuple, tuple, tuple]:
    """Title, small, header and running-time fonts suited to the platform.

    The running time is a point larger than the title, and bold, because it
    is the one figure the operator must read on every tile.
    """
    family = {"win32": "Segoe UI", "aqua": "Helvetica Neue"}.get(windowing, "DejaVu Sans")
    return (family, 9), (family, 8), (family, 10), (family, 10, "bold")


def running_time_label(seconds: float | None) -> str:
    """The text of a tile's running-time line: H:MM:SS or M:SS, or the words
    "length unknown" where the listing gave no duration (a bare dash, as in
    the selection sheet, is too easy to miss on a tile)."""
    text = format_duration(seconds)
    return "length unknown" if text == "-" else text


def badge_text(own_number: int, partner_numbers: list[int], grade: str) -> str:
    """The words on a look-alike badge: this tile's playlist number, its
    first partner's, how many more partners there are, and the grade.  E.g.
    "#12 ≈ #214: likely", "#12 ≈ #214 +1: check".  Both numbers are given
    because the grid shows no numbers elsewhere: each of the pair then names
    the other, and the two can be matched at a glance."""
    more = f" +{len(partner_numbers) - 1}" if len(partner_numbers) > 1 else ""
    return f"#{own_number} \u2248 #{partner_numbers[0]}{more}: {grade}"


def opening_size(screen_w: int, screen_h: int) -> tuple[int, int]:
    """Width and height the grid opens at on a screen of the given size:
    ``_OPENING_SHARE`` of it, never below ``_OPENING_FLOOR``, never above
    the screen itself."""
    w = max(_OPENING_FLOOR[0], int(screen_w * _OPENING_SHARE))
    h = max(_OPENING_FLOOR[1], int(screen_h * _OPENING_SHARE))
    return min(w, screen_w), min(h, screen_h)


class CurationDialog(tk.Toplevel):
    """Modal grid for amending a ``Selection``; read ``.confirmed`` after."""

    def __init__(self, master: tk.Misc, selection: Selection,
                 bytes_per_second: float | None = None,
                 metrics: geometry.Metrics | None = None,
                 colours: GridColours | None = None) -> None:
        super().__init__(master)
        self.k = colours or DEFAULT_GRID_COLOURS   # the window's current look
        self.selection = selection
        self.rate = bytes_per_second
        self.m = metrics or geometry.Metrics()
        self.confirmed = False
        self.fetcher = ThumbnailFetcher((self.m.thumb_w, self.m.thumb_h))
        self._photos: "OrderedDict[str, object]" = OrderedDict()   # LRU
        self._order: list[int] = selection.visible()
        self._cols = 1
        self._items: dict[int, dict[str, int]] = {}   # drawn position -> items
        self._pos_of: dict[str, int] = {}             # video_id -> drawn position
        windowing = self._windowing()
        self._stipple = "gray50" if windowing == "x11" else ""
        self.font_title, self.font_small, self.font_header, self.font_time = _fonts(windowing)
        self.font_badge = (self.font_small[0], 8, "bold")
        self.full_screen = False
        self._setup_lookalikes()

        self.title(f"{APP_NAME}: choose what to download")
        self.configure(bg=self.k.ground)
        w, h = opening_size(self.winfo_screenwidth(), self.winfo_screenheight())
        left = max(0, (self.winfo_screenwidth() - w) // 2)
        top = max(0, (self.winfo_screenheight() - h) // 3)
        self.geometry(f"{w}x{h}+{left}+{top}")
        self.minsize(460, 360)
        self.resizable(True, True)
        self._size_scroll_bar()
        self._build()
        self._wire_gestures()
        # Not transient: see "A window of its own size" in the module
        # docstring.  Lift and focus it instead, so it opens in front.
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self._drain_after = self.after(_POLL_MS, self._drain_pictures)
        self.after_idle(self._relayout)
        self.lift()
        # Focus is taken once the window is on screen, not here: "focus
        # -force" on a toplevel not yet mapped crashed Tk 8.6 under X11 in
        # this suite's virtual display, and is pointless before mapping.
        self.bind("<Map>", self._take_focus_once, add="+")
        self.grab_set()

    # -- construction ------------------------------------------------------

    def _windowing(self) -> str:
        try:
            return str(self.tk.call("tk", "windowingsystem"))
        except tk.TclError:
            return "x11"

    def _setup_lookalikes(self) -> None:
        """Find the look-alike pairs and start fingerprinting their pictures.

        Pairs are found once, from the whole playlist, so a later text filter
        never hides a tile's partner from the reckoning.
        """
        tiles = self.selection.tiles
        self.pairs = lookalikes.find_pairs(tiles)
        self._partners = lookalikes.partners_of(self.pairs)
        self._grades = {(p.first, p.second): lookalikes.GRADE_CHECK for p in self.pairs}
        self._fingerprints: dict[str, int] = {}
        self.lookalike_view = False
        self.print_fetcher = None
        if self.pairs:
            # Same picture size as the display, so both share one disk cache:
            # a picture fetched here is instant when its tile scrolls in.
            self.print_fetcher = ThumbnailFetcher((self.m.thumb_w, self.m.thumb_h),
                                                  workers=_FINGERPRINT_WORKERS)
            self.print_fetcher.request([tiles[i].video_id for i in sorted(self._partners)])

    def _tile_grade(self, index: int) -> str:
        """The surest grade among the pairs tile ``index`` belongs to."""
        grades = [self._grades[(min(index, j), max(index, j))] for j in self._partners[index]]
        return min(grades, key=_GRADE_RANK.__getitem__)

    def _take_fingerprint(self, video_id: str, image: object) -> None:
        """Fingerprint a delivered picture of a paired tile and re-grade its
        pairs, repainting any of their badges now drawn."""
        index = self.selection.position(video_id)
        if index is None or index not in self._partners or video_id in self._fingerprints:
            return
        try:
            self._fingerprints[video_id] = lookalikes.picture_fingerprint(image)
        except Exception:  # noqa: BLE001 -- an odd picture only leaves "check"
            return
        tiles = self.selection.tiles
        touched = {index}
        for j in self._partners[index]:
            key = (min(index, j), max(index, j))
            self._grades[key] = lookalikes.grade(
                self._fingerprints.get(tiles[key[0]].video_id),
                self._fingerprints.get(tiles[key[1]].video_id))
            touched.add(j)
        for i in touched:
            position = self._pos_of.get(tiles[i].video_id)
            if position is not None and position in self._items:
                self._draw_badge(position, i)

    def _take_focus_once(self, event: tk.Event) -> None:
        """On the grid's first mapping, bring it to the front with focus."""
        if event.widget is not self:     # <Map> also arrives from children
            return
        self.unbind("<Map>")
        try:
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass   # a window manager that refuses focus leaves it where it is

    def _size_scroll_bar(self) -> None:
        """Make the vertical scroll bar a quarter larger than the theme's.

        The desk window's look already does this for every scroll bar; it is
        repeated here so that the grid opened from the command line, where
        no look is applied, is as easy to hit.
        """
        try:
            scaling = float(self.tk.call("tk", "scaling"))
            ttk.Style(self).configure("Vertical.TScrollbar",
                                      arrowsize=scrollbar_thickness(scaling))
        except tk.TclError:
            pass  # a theme without the option keeps its own size

    def _build(self) -> None:
        """Header with filter and bulk buttons; the grid; the footer."""
        top = tk.Frame(self, bg=self.k.ground)
        top.pack(side="top", fill="x", padx=12, pady=(10, 6))
        # First line: the summary at the left; the view buttons (look-alikes,
        # full screen) at the right, off the crowded second line so that
        # nothing is clipped at the grid's smallest opening width.
        summary_row = tk.Frame(top, bg=self.k.ground)
        summary_row.pack(side="top", fill="x")
        self.header = tk.Label(summary_row, bg=self.k.ground, fg=self.k.cream,
                               font=self.font_header, anchor="w")
        controls = tk.Frame(top, bg=self.k.ground)
        controls.pack(side="top", fill="x", pady=(8, 0))
        tk.Label(controls, text="Filter", bg=self.k.ground, fg=self.k.buff,
                 font=self.font_small).pack(side="left")
        self.filter_var = tk.StringVar()
        self.filter_entry = ttk.Entry(controls, textvariable=self.filter_var, width=28)
        self.filter_entry.pack(side="left", padx=(6, 16))
        for label, command in (("All on", lambda: self._bulk(True)),
                               ("All off", lambda: self._bulk(False)),
                               ("Invert", self._invert)):
            ttk.Button(controls, text=label, command=command).pack(side="left", padx=2)
        self.guess_button = ttk.Button(controls, text="Guess songs (experimental)",
                                       command=self._guess_songs)
        self.guess_button.pack(side="left", padx=2)
        self.scope_note = tk.Label(controls, bg=self.k.ground, fg=self.k.buff, font=self.font_small)
        self.scope_note.pack(side="left", padx=10)
        self.full_screen_button = ttk.Button(summary_row, text="Full screen (F11)",
                                             command=self._toggle_full_screen)
        self.full_screen_button.pack(side="right", padx=2)
        self.lookalike_button = ttk.Button(summary_row, command=self._toggle_lookalike_view)
        if self.pairs:
            self.lookalike_button.configure(text=f"Look-alikes ({len(self.pairs)})")
            self.lookalike_button.pack(side="right", padx=2)
        self.header.pack(side="left", fill="x", expand=True)

        body = tk.Frame(self, bg=self.k.ground)
        body.pack(side="top", fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=self.k.ground, highlightthickness=0)
        bar = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=lambda a, b: (bar.set(a, b), self._on_scrolled()))
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        foot = tk.Frame(self, bg=self.k.ground)
        foot.pack(side="bottom", fill="x", padx=12, pady=10)
        ttk.Button(foot, text="Cancel run", command=self._cancel).pack(side="left")
        self.guess_note = tk.Label(foot, bg=self.k.ground, fg=self.k.cream, font=self.font_small)
        self.guess_note.pack(side="left", padx=12)
        self.go = ttk.Button(foot, command=self._confirm)
        self.go.pack(side="right")
        tk.Label(foot, text="Click to switch; shift-click for a range.",
                 bg=self.k.ground, fg=self.k.buff, font=self.font_small).pack(side="right", padx=12)

    def _wire_gestures(self) -> None:
        """Attach gestures to handlers.  (Not ``_bind``: that name is
        Tkinter's own internal method, and shadowing it breaks ``bind``.)"""
        self.canvas.bind("<Configure>", lambda e: self._relayout())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))
        self.bind("<MouseWheel>", self._on_wheel)   # on the dialog: wheel works anywhere
        self.filter_var.trace_add("write", lambda *_: self._on_filter())
        self.bind("<Escape>", lambda e: self._on_escape())
        self.bind("<F11>", lambda e: self._toggle_full_screen())
        self.bind("<Control-Return>", lambda e: self._confirm())
        self.bind("<Control-f>", lambda e: self.filter_entry.focus_set())

    # -- the window of drawn tiles --------------------------------------

    def _relayout(self) -> None:
        """Recompute columns; if they changed, discard and redraw the window."""
        cols = geometry.columns_for(max(1, self.canvas.winfo_width()), self.m)
        if cols != self._cols:
            self._cols = cols
            self._clear()
        height = geometry.content_height(len(self._order), self._cols, self.m)
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), height))
        self._on_scrolled()
        self._refresh_header()

    def _clear(self) -> None:
        self.canvas.delete("all")
        self._items.clear()
        self._pos_of.clear()

    def _window(self) -> range:
        top = self.canvas.canvasy(0)
        return geometry.visible_positions(top, self.canvas.winfo_height(), len(self._order),
                                          self._cols, self.m, _OVERSCAN_ROWS)

    def _on_scrolled(self) -> None:
        """Draw tiles entering the window, delete those leaving it, and ask
        for the pictures now in view."""
        window = self._window()
        wanted = set(window)
        for position in [p for p in self._items if p not in wanted]:
            for item in self._items.pop(position).values():
                self.canvas.delete(item)
            self.canvas.delete(f"sw{position}")
            self.canvas.delete(f"la{position}")
        self._pos_of = {self.selection.tiles[self._order[p]].video_id: p for p in self._items}
        for position in window:
            if position not in self._items:
                self._draw_tile(position, self._order[position])
        ids = [self.selection.tiles[self._order[p]].video_id for p in window
               if not self.selection.tiles[self._order[p]].dead]
        missing = [v for v in ids if v not in self._photos]
        self.fetcher.retain_only(missing)
        self.fetcher.request(missing)
        for vid in ids:                       # mark as recently used
            if vid in self._photos:
                self._photos.move_to_end(vid)

    def _draw_tile(self, position: int, index: int) -> None:
        """Create the canvas items for one tile and paint its state."""
        m, c = self.m, self.canvas
        tile = self.selection.tiles[index]
        x, y = geometry.tile_origin(position, self._cols, m)
        ids: dict[str, int] = {"bg": c.create_rectangle(x, y, x + m.tile_w, y + m.tile_h,
                                                        fill=self.k.tile, outline="")}
        photo = self._photos.get(tile.video_id)
        if photo is not None:
            ids["pic"] = c.create_image(x, y, image=photo, anchor="nw")
        else:
            ids["pic"] = c.create_rectangle(x, y, x + m.thumb_w, y + m.thumb_h,
                                            fill=self.k.dead if tile.dead else self.k.veil, outline="")
        title = tile.title if len(tile.title) <= TITLE_CHARS else tile.title[:TITLE_CHARS - 1] + "…"
        # The title now has the band's full width: the switch moved down to
        # the time-and-switch line beneath it.
        ids["title"] = c.create_text(x + 6, y + m.thumb_h + 5, anchor="nw", text=title,
                                     width=m.tile_w - 12,
                                     fill=self.k.cream, font=self.font_title)
        tx, ty = geometry.time_anchor(position, self._cols, m)
        ids["dur"] = c.create_text(tx, ty, anchor="w",
                                   text=running_time_label(tile.duration_s),
                                   fill=self.k.cream, font=self.font_time)
        ids["veil"] = c.create_rectangle(x, y, x + m.tile_w, y + m.tile_h, fill=self.k.veil,
                                         outline="", stipple=self._stipple, state="hidden")
        x0, y0, x1, y1 = geometry.switch_box(position, self._cols, m)
        r = y1 - y0
        tag = f"sw{position}"
        c.create_oval(x0, y0, x0 + r, y1, outline="", tags=(tag,))
        c.create_oval(x1 - r, y0, x1, y1, outline="", tags=(tag,))
        c.create_rectangle(x0 + r / 2, y0, x1 - r / 2, y1, outline="", tags=(tag,))
        ids["knob"] = c.create_oval(0, 0, 0, 0, fill=self.k.knob, outline="")
        self._items[position] = ids
        self._pos_of[tile.video_id] = position
        if index in self._partners:
            self._draw_badge(position, index)
        self._paint(position)

    def _draw_badge(self, position: int, index: int) -> None:
        """Draw (or redraw) the look-alike badge across the top of a tile's
        picture: a blue band with its words, tagged ``la<position>``."""
        c, m = self.canvas, self.m
        c.delete(f"la{position}")
        x, y = geometry.tile_origin(position, self._cols, m)
        numbers = [j + 1 for j in sorted(self._partners[index])]   # playlist numbers
        tag = f"la{position}"
        c.create_rectangle(x, y, x + m.tile_w, y + 18, fill=self.k.flag, outline="",
                           tags=(tag,))
        c.create_text(x + 6, y + 9, anchor="w",
                      text=badge_text(index + 1, numbers, self._tile_grade(index)),
                      fill=self.k.flag_ink, font=self.font_badge, tags=(tag,))
        c.tag_raise(tag)

    def _paint(self, position: int) -> None:
        """Bring one drawn tile's colours and switch into line with its state."""
        if position not in self._items:
            return
        tile = self.selection.tiles[self._order[position]]
        ids, c = self._items[position], self.canvas
        x0, y0, x1, y1 = geometry.switch_box(position, self._cols, self.m)
        pad = 3
        knob = y1 - y0 - 2 * pad
        if tile.on:
            track, kx = self.k.rust, x1 - pad - knob
        else:
            track, kx = (self.k.dead if tile.dead else self.k.knob_off), x0 + pad
        c.itemconfigure(f"sw{position}", fill=track)
        c.coords(ids["knob"], kx, y0 + pad, kx + knob, y0 + pad + knob)
        if self._stipple:
            c.itemconfigure(ids["veil"], state="hidden" if tile.on else "normal")
        else:
            # Without stipple a solid veil would hide the picture entirely, so
            # on Windows the veil covers the title band only and the picture
            # is dimmed by a frame instead.
            x, y = geometry.tile_origin(position, self._cols, self.m)
            c.coords(ids["veil"], x, y + self.m.thumb_h, x + self.m.tile_w, y + self.m.tile_h)
            c.itemconfigure(ids["veil"], state="hidden" if tile.on else "normal")
            c.itemconfigure(ids["bg"], outline="" if tile.on else self.k.knob_off, width=3)
            c.itemconfigure(ids["title"], fill=self.k.cream if tile.on else self.k.buff)
            c.itemconfigure(ids["dur"], fill=self.k.cream if tile.on else self.k.buff)
            c.tag_raise(ids["title"])
            c.tag_raise(ids["dur"])
        c.tag_raise(f"la{position}")
        c.tag_raise(f"sw{position}")
        c.tag_raise(ids["knob"])

    def _repaint_all(self) -> None:
        for position in list(self._items):
            self._paint(position)
        self._refresh_header()

    def _refresh_header(self) -> None:
        """Summary line, scope note, and the proceed button's count."""
        s = self.selection.summary(self.rate)
        parts = [f"{s.retained} of {s.total} selected", f"{format_duration(s.seconds)} total"]
        if s.estimated_bytes is not None:
            parts.append(f"about {human_bytes(s.estimated_bytes)}")
        if s.unknown_duration:
            parts.append(f"{s.unknown_duration} of unknown length")
        if s.dead:
            parts.append(f"{s.dead} private or deleted")
        if self.pairs:
            parts.append(f"{len(self.pairs)} look-alike pair{'s' if len(self.pairs) != 1 else ''} to check")
        self.header.configure(text=",  ".join(parts))
        shown = len(self._order)
        self.scope_note.configure(text="" if shown == s.total else f"buttons act on the {shown} shown")
        self.go.configure(text=f"Download {s.retained} items")

    # -- window size ---------------------------------------------------------

    def _toggle_full_screen(self) -> None:
        """Enter or leave full screen; the tiles reflow either way, because
        the canvas's <Configure> event calls ``_relayout``."""
        self.full_screen = not self.full_screen
        try:
            self.attributes("-fullscreen", self.full_screen)
        except tk.TclError:          # a window manager without the hint
            self.full_screen = False
        self.full_screen_button.configure(
            text="Leave full screen (F11)" if self.full_screen else "Full screen (F11)")

    def _on_escape(self) -> None:
        """Escape leaves full screen if the grid is in it; otherwise it
        cancels the run, as it always has."""
        if self.full_screen:
            self._toggle_full_screen()
        else:
            self._cancel()

    # -- pictures ------------------------------------------------------------

    def _on_wheel(self, event: tk.Event) -> None:
        delta = event.delta // 120 if abs(event.delta) >= 120 else event.delta
        self.canvas.yview_scroll(-delta * 3, "units")

    def _drain_pictures(self) -> None:
        """Turn delivered images into PhotoImages, place them, evict the oldest."""
        try:
            while True:
                vid, image = self.fetcher.results.get_nowait()
                if image is None or ImageTk is None:
                    continue
                self._take_fingerprint(vid, image)   # free, if the tile is paired
                self._photos[vid] = ImageTk.PhotoImage(image, master=self)
                self._photos.move_to_end(vid)
                position = self._pos_of.get(vid)
                if position is not None and position in self._items:
                    self._place_photo(position, self._photos[vid])
        except queue.Empty:
            pass
        if self.print_fetcher is not None:
            try:
                while True:
                    vid, image = self.print_fetcher.results.get_nowait()
                    if image is not None:
                        self._take_fingerprint(vid, image)
            except queue.Empty:
                pass
        while len(self._photos) > _PHOTO_CAP:
            vid, _ = self._photos.popitem(last=False)
            self.fetcher.forget(vid)
        if self.winfo_exists():
            self._drain_after = self.after(_POLL_MS, self._drain_pictures)

    def _place_photo(self, position: int, photo: object) -> None:
        """Swap a tile's placeholder for its picture, beneath the veil."""
        ids = self._items[position]
        x, y = geometry.tile_origin(position, self._cols, self.m)
        self.canvas.delete(ids["pic"])
        ids["pic"] = self.canvas.create_image(x, y, image=photo, anchor="nw")
        self.canvas.tag_raise(ids["pic"], ids["bg"])
        for key in ("dur", "veil", "title"):
            self.canvas.tag_raise(ids[key])
        self.canvas.tag_raise(f"la{position}")
        self._paint(position)

    # -- gestures ------------------------------------------------------------

    def _on_click(self, event: tk.Event) -> None:
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        position = geometry.hit(x, y, len(self._order), self._cols, self.m)
        if position is None:
            return
        index = self._order[position]
        if event.state & _SHIFT_MASK:
            self.selection.extend_to(index)
            self._repaint_all()
        else:
            self.selection.toggle(index)
            self._paint(position)
            self._refresh_header()

    def _on_filter(self) -> None:
        if self.lookalike_view:        # typing in the filter leaves that view
            self.lookalike_view = False
            self.lookalike_button.configure(text=f"Look-alikes ({len(self.pairs)})")
        self.selection.set_filter(self.filter_var.get())
        self._order = self.selection.visible()
        self._clear()
        self.canvas.yview_moveto(0)
        self._relayout()

    def _toggle_lookalike_view(self) -> None:
        """Set each group of look-alikes side by side, or show everything
        again (under whatever the filter says)."""
        self.lookalike_view = not self.lookalike_view
        if self.lookalike_view:
            self._order = self.selection.show_only(lookalikes.side_by_side_order(self.pairs))
            self.lookalike_button.configure(text="Show all")
        else:
            self._order = self.selection.set_filter(self.filter_var.get())
            self.lookalike_button.configure(text=f"Look-alikes ({len(self.pairs)})")
        self._clear()
        self.canvas.yview_moveto(0)
        self._relayout()

    def _bulk(self, state: bool) -> None:
        self.selection.set_all(state)
        self._repaint_all()

    def _guess_songs(self) -> None:
        """Apply the experimental song guess to the tiles shown and say what
        it did, with the reminder that it is a guess to be checked."""
        tiles = self.selection.tiles
        verdicts = {i: song_guess.guess(tiles[i].title, tiles[i].duration_s)
                    for i in self._order if not tiles[i].locked}
        states = {i: v == song_guess.SONG for i, v in verdicts.items() if v != song_guess.UNSURE}
        self.selection.set_each(states)
        songs = sum(1 for v in verdicts.values() if v == song_guess.SONG)
        talk = sum(1 for v in verdicts.values() if v == song_guess.NOT_SONG)
        unsure = len(verdicts) - songs - talk
        self._repaint_all()
        # Its own line in the footer, so that it stays in view while the
        # operator checks the guess tile by tile.
        self.guess_note.configure(
            text=f"Experimental guess: {songs} songs on, {talk} not songs off, "
                 f"{unsure} unsure left as they were. Please check.")

    def _invert(self) -> None:
        self.selection.invert()
        self._repaint_all()

    # -- conclusion ----------------------------------------------------------

    def _confirm(self) -> None:
        if not self.selection.retained_ids() and not messagebox.askokcancel(
                "Nothing selected", "Every item is switched off, so this run will "
                "download nothing.  Proceed anyway?", parent=self):
            return
        self.confirmed = True
        self._close()

    def _cancel(self) -> None:
        self.confirmed = False
        self._close()

    def _close(self) -> None:
        # Cancel the pending picture poll first: once the dialog is destroyed
        # its Tcl command is gone, and a poll still queued would print an
        # "invalid command name" error to the console.
        try:
            self.after_cancel(self._drain_after)
        except (tk.TclError, ValueError):
            pass
        self.fetcher.stop()
        if self.print_fetcher is not None:
            self.print_fetcher.stop()
        self.grab_release()
        self.destroy()


def choose(master: tk.Misc, selection: Selection, bytes_per_second: float | None = None,
           colours: GridColours | None = None) -> bool:
    """Open the dialog modally on the Tk thread; return True to proceed."""
    dialog = CurationDialog(master, selection, bytes_per_second, colours=colours)
    master.wait_window(dialog)
    return dialog.confirmed


class TkChooser:
    """A thread-safe chooser: the runner calls it; Tk answers.

    Construct on the Tk thread, once, before any run; pass it to the runner.
    """

    def __init__(self, root: tk.Tk, poll_ms: int = 100,
                 colours_source=None) -> None:
        """``colours_source``, if given, is called on the Tk thread each time
        the grid opens and returns the ``GridColours`` to wear, so the grid
        follows whatever look the window has at that moment."""
        self.root = root
        self.colours_source = colours_source
        self.poll_ms = poll_ms
        self._owner = threading.get_ident()
        self._requests: "queue.Queue[tuple]" = queue.Queue()
        self._alive = True
        root.bind("<Destroy>", self._on_destroy, add="+")
        root.after(poll_ms, self._poll)

    def __call__(self, selection: Selection, bytes_per_second: float | None = None) -> bool:
        """Present ``selection``; block until the operator decides."""
        if threading.get_ident() == self._owner:
            return choose(self.root, selection, bytes_per_second, self._colours())
        done, box = threading.Event(), {}
        self._requests.put((selection, bytes_per_second, done, box))
        while not done.wait(0.25):
            if not self._alive:
                return False
        return box.get("result", False)

    def _colours(self) -> GridColours | None:
        return self.colours_source() if self.colours_source else None

    def _poll(self) -> None:
        try:
            while True:
                selection, rate, done, box = self._requests.get_nowait()
                try:
                    box["result"] = choose(self.root, selection, rate, self._colours())
                except Exception as exc:  # noqa: BLE001 -- never leave the runner blocked
                    print(f"fox-squirrel: curation grid failed: {exc}", file=sys.stderr)
                    box["result"] = False
                finally:
                    done.set()
        except queue.Empty:
            pass
        if self._alive:
            self.root.after(self.poll_ms, self._poll)

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self.root:   # <Destroy> propagates from every child
            self._alive = False
