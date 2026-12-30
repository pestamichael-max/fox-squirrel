"""
fox_squirrel.desk_colour_schemes
================================

Purpose
-------
The three looks of Fox Squirrel, each a complete colour scheme with its own
icon, and the means of putting one on the windows:

  * **light**: the look a fresh install opens in;
  * **dark**: the operator's alternative, chosen with a switch and remembered;
  * **developer**: put on automatically, and only, while the window is
    expanded to show every option, and taken off again when it is folded
    away.  The window thus "evolves" as it is opened out, and the change of
    colour and icon tells the operator at a glance which face he is using.

Design
------
**Colours drawn from the artwork.**  Each scheme takes its colours from the
icon it travels with (sampled from the 1024-pixel originals on 30 December
2026, then adjusted for legible contrast):

  * light: white ground, the near-black slate of the headphones for ink, and
    the squirrel's tawny tail for the accent;
  * dark: black ground, warm off-white ink, the same tawny accent lifted a
    shade so that it holds against black;
  * developer: the cream field (#FAEBCC) of the developer icon, its navy line
    (#132533) for ink, and its russet ring (#C6542F) for the accent.

**One scheme object, two consumers.**  A ``ColourScheme`` carries the colours
for ttk widgets and plain Tk widgets, and a nested ``GridColours`` for the
thumbnail grid's canvas, so the grid opened mid-run wears the same look as
the window that opened it.

**The ttk theme.**  Windows' native ``vista`` theme ignores most colour
options, so a scheme is applied on ttk's portable ``clam`` theme, which
honours them on every platform.  The cost is a less native outline to
buttons; the gain is that dark and developer actually look dark and
developer.

**Contrast.**  Ink on ground in every scheme exceeds the WCAG 2.x 4.5:1
contrast ratio for body text; the accent on its ground exceeds 3:1, the
ratio for large text and interface components (checked by the test suite).

Sources
-------
  * Tk 8.6 ``ttk::style`` manual (``configure``, ``map``, ``theme use``) and
    the ``clam`` theme's element options.
  * W3C, Web Content Accessibility Guidelines 2.2, success criteria 1.4.3
    (contrast minimum) and 1.4.11 (non-text contrast), and the relative
    luminance formula they define.
  * The operator's three icons, ``fox_squirrel/artwork``.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True)
class GridColours:
    """Colours of the thumbnail grid's canvas."""

    ground: str      # behind the tiles
    tile: str        # a tile's own panel
    buff: str        # secondary text; a struck tile's title
    cream: str       # titles and durations on a retained tile
    rust: str        # the track of a switch that is on
    knob_off: str    # the track of a switch that is off; the dimming frame
    veil: str        # cover over a struck tile; placeholder before a picture
    dead: str        # a private or deleted item
    knob: str        # the switch's sliding knob


@dataclass(frozen=True)
class ColourScheme:
    """Every colour one look needs, and the icon that goes with it."""

    name: str
    icon_mode: str
    ground: str        # window background
    panel: str         # framed groups
    ink: str           # body text
    muted: str         # hints and secondary text
    accent: str        # the main button; selected marks
    accent_ink: str    # text on the accent
    accent_hover: str  # the accent under the pointer
    field: str         # entry and text-box background
    field_ink: str     # entry and text-box text
    border: str        # outlines
    grid: GridColours


SCHEMES: dict[str, ColourScheme] = {
    "light": ColourScheme(
        name="light", icon_mode="light",
        ground="#FFFFFF", panel="#F6F3EE", ink="#1D212D", muted="#5E6470",
        accent="#9A5A22", accent_ink="#FFFFFF", accent_hover="#7E4818",
        field="#FFFFFF", field_ink="#1D212D", border="#C9C3B8",
        grid=GridColours(ground="#F6F3EE", tile="#FFFFFF", buff="#6B6458",
                         cream="#1D212D", rust="#B8692F", knob_off="#B9B2A6",
                         veil="#E6E0D5", dead="#D7B5AC", knob="#FFFFFF")),
    "dark": ColourScheme(
        name="dark", icon_mode="dark",
        ground="#000000", panel="#16171A", ink="#F2EFE9", muted="#A9A49B",
        accent="#D08A4C", accent_ink="#000000", accent_hover="#E3A266",
        field="#1D1E22", field_ink="#F2EFE9", border="#3A3B40",
        grid=GridColours(ground="#0B0B0D", tile="#1B1C20", buff="#A7A198",
                         cream="#F2EFE9", rust="#D08A4C", knob_off="#4A4B50",
                         veil="#050505", dead="#5A3A35", knob="#F2EFE9")),
    "developer": ColourScheme(
        name="developer", icon_mode="developer",
        ground="#FAEBCC", panel="#F4DFB5", ink="#132533", muted="#466061",
        accent="#C6542F", accent_ink="#FFFFFF", accent_hover="#A84424",
        field="#FFF8EA", field_ink="#132533", border="#C6542F",
        grid=GridColours(ground="#F4DFB5", tile="#FBECCD", buff="#466061",
                         cream="#132533", rust="#C6542F", knob_off="#B9A888",
                         veil="#E8D6B0", dead="#C9A08A", knob="#FFF8EA")),
}

#: The look a fresh install opens in.
DEFAULT_SCHEME = "light"


def scheme_for(dark: bool, expanded: bool) -> ColourScheme:
    """The scheme for the window's state: expanded wins, then dark or light."""
    if expanded:
        return SCHEMES["developer"]
    return SCHEMES["dark" if dark else "light"]


def relative_luminance(colour: str) -> float:
    """WCAG relative luminance of a ``#RRGGBB`` colour."""
    channels = []
    for i in (1, 3, 5):
        c = int(colour[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two colours, from 1 to 21."""
    la, lb = sorted((relative_luminance(a), relative_luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def apply_scheme(root: tk.Misc, scheme: ColourScheme) -> None:
    """Put ``scheme`` on every ttk widget style and on Tk's option database.

    Plain Tk widgets already built (text boxes, canvases) are recoloured by
    their owners; this sets the styles and the defaults for widgets made
    afterwards, such as a combobox's drop-down list.
    """
    s = scheme
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=s.ground, foreground=s.ink,
                    fieldbackground=s.field, bordercolor=s.border,
                    lightcolor=s.ground, darkcolor=s.ground,
                    troughcolor=s.panel, focuscolor=s.accent,
                    selectbackground=s.accent, selectforeground=s.accent_ink,
                    insertcolor=s.field_ink, arrowcolor=s.ink)
    style.map(".", foreground=[("disabled", s.muted)])
    for name in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton"):
        style.configure(name, background=s.ground, foreground=s.ink)
    style.map("TCheckbutton", background=[("active", s.ground)],
              indicatorcolor=[("selected", s.accent), ("!selected", s.field)])
    style.map("TRadiobutton", background=[("active", s.ground)],
              indicatorcolor=[("selected", s.accent), ("!selected", s.field)])
    style.configure("Muted.TLabel", background=s.ground, foreground=s.muted)
    style.configure("Heading.TLabel", background=s.ground, foreground=s.ink)
    style.configure("TLabelframe", background=s.ground, bordercolor=s.border)
    style.configure("TLabelframe.Label", background=s.ground, foreground=s.accent)
    style.configure("TButton", background=s.panel, foreground=s.ink,
                    bordercolor=s.border, padding=(10, 4))
    style.map("TButton", background=[("disabled", s.ground), ("active", s.field)])
    style.configure("Accent.TButton", background=s.accent, foreground=s.accent_ink,
                    bordercolor=s.accent, padding=(14, 8))
    style.map("Accent.TButton",
              background=[("disabled", s.panel), ("active", s.accent_hover)],
              foreground=[("disabled", s.muted)])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, fieldbackground=s.field, foreground=s.field_ink,
                        background=s.panel, bordercolor=s.border)
    style.map("TCombobox", fieldbackground=[("readonly", s.field)],
              foreground=[("readonly", s.field_ink)])
    style.configure("Horizontal.TProgressbar", background=s.accent,
                    troughcolor=s.panel, bordercolor=s.border)
    style.configure("Vertical.TScrollbar", background=s.panel, troughcolor=s.ground,
                    bordercolor=s.border, arrowcolor=s.ink)
    root.option_add("*TCombobox*Listbox.background", s.field)
    root.option_add("*TCombobox*Listbox.foreground", s.field_ink)
    root.option_add("*TCombobox*Listbox.selectBackground", s.accent)
    root.option_add("*TCombobox*Listbox.selectForeground", s.accent_ink)
    try:
        root.configure(background=s.ground)
    except tk.TclError:
        pass


def colour_text_box(widget: tk.Text, scheme: ColourScheme) -> None:
    """Recolour a plain Tk text box (or ScrolledText) to ``scheme``."""
    widget.configure(background=scheme.field, foreground=scheme.field_ink,
                     insertbackground=scheme.field_ink,
                     selectbackground=scheme.accent, selectforeground=scheme.accent_ink,
                     highlightbackground=scheme.border, highlightcolor=scheme.accent,
                     highlightthickness=1, relief="flat")
