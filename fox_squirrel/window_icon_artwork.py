"""
fox_squirrel.window_icon_artwork
================================

Purpose
-------
Give every Fox Squirrel window, and its button on the Windows taskbar, the
project's own squirrel in place of Python's feather, and choose among the
three renderings of it: *light* (squirrel on white), *dark* (the same squirrel,
outlined in white, on black) and *developer* (a russet squirrel at a valve
amplifier, within cream and orange rings).

Design
------
**Originals kept untouched.**  The three 1024 x 1024 JPEGs supplied by the
operator on 30 December 2026 live in ``fox_squirrel/artwork`` as
``foxsquirrel-icon-<mode>-original.jpg`` and are never rewritten.  Every
smaller size is derived from them by :func:`regenerate_icon_sizes`, so the
derivation is reproducible and auditable rather than a set of hand-edited
files of unknown provenance.

**Derived sizes.**  For each rendering: PNGs at 256, 64, 48, 32 and 16 pixels
(Tk's ``iconphoto`` picks among them for the title bar, the Alt-Tab switcher
and the taskbar), and one multi-resolution ``.ico`` for Windows, which
``iconbitmap`` uses for a crisper title-bar glyph.  Lanczos resampling is used
for the reduction, as it preserves the line work of a drawn image best at
small sizes.  At 16 pixels so detailed a drawing reduces to a silhouette; that
is a property of the artwork at that scale, not a defect of the reduction.

**No new dependency at run time.**  Tk 8.6 reads PNG natively, so showing the
icon needs only tkinter.  Pillow (already required for the thumbnail grid) is
needed only to regenerate the sizes.

**Which rendering.**  Each look of the window carries its own icon (see
``desk_colour_schemes``): light on a fresh install, dark when the operator
turns on dark mode, developer while the window is unfolded to show every
option.  The caller names the rendering; anything unrecognised gets light.
(A first draft followed the Windows taskbar theme; the operator chose on
30 December 2026 that a fresh install opens light and dark is his switch.)

**Taskbar grouping on Windows.**  A Tk program runs inside ``python.exe``, and
Windows otherwise groups its button under Python with Python's icon.  Calling
``SetCurrentProcessExplicitAppUserModelID`` before the first window opens
gives Fox Squirrel a taskbar identity of its own, so its own icon shows.

Sources
-------
  * Tcl/Tk 8.6 manual, ``wm iconphoto`` (``-default`` applies the images to
    every later toplevel) and ``wm iconbitmap`` (Windows ``.ico`` support).
  * Microsoft Learn, "Application User Model IDs (AppUserModelIDs)" and
    ``SetCurrentProcessExplicitAppUserModelID`` (shell32).
  * Pillow documentation, ``Image.resize`` with ``Image.LANCZOS`` and the ICO
    writer's ``sizes`` argument.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk

#: The three renderings, in the order the operator supplied them.
ICON_MODES = ("light", "dark", "developer")

#: PNG edge lengths derived for Tk, largest first (Tk prefers the first).
PNG_SIZES = (256, 64, 48, 32, 16)

#: Edge lengths packed into each Windows ``.ico``.
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

#: Taskbar identity on Windows; company.product.subproduct.version form.
APP_USER_MODEL_ID = "GriswoldHamilton.FoxSquirrel.Desk.1"

ARTWORK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "artwork")


def original_path(mode: str) -> str:
    """Path of the operator's untouched 1024-pixel original for ``mode``."""
    return os.path.join(ARTWORK_DIR, f"foxsquirrel-icon-{mode}-original.jpg")


def png_path(mode: str, size: int) -> str:
    """Path of the derived square PNG of ``size`` pixels for ``mode``."""
    return os.path.join(ARTWORK_DIR, f"foxsquirrel-icon-{mode}-{size}.png")


def ico_path(mode: str) -> str:
    """Path of the derived multi-resolution Windows icon for ``mode``."""
    return os.path.join(ARTWORK_DIR, f"foxsquirrel-icon-{mode}.ico")


def choose_icon_mode(requested: str | None = None) -> str:
    """Return ``requested`` if it names a rendering, else light."""
    return requested if requested in ICON_MODES else "light"


def claim_taskbar_identity() -> None:
    """On Windows, give this process its own taskbar button and icon.

    Must run before the first Tk window is created.  Harmless elsewhere, and
    silently skipped if the shell call is unavailable.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def apply_window_icon(root: tk.Tk, requested: str | None = None) -> str | None:
    """Set the icon on ``root`` and every later window; return the mode used.

    The PhotoImages are kept on ``root`` so that Tk does not lose them to
    garbage collection, which would blank the icon.  Missing files (a source
    tree whose sizes were never generated) leave Tk's default icon in place
    and return ``None``; an icon is never worth failing to start for.
    """
    mode = choose_icon_mode(requested)
    paths = [png_path(mode, size) for size in PNG_SIZES]
    if not all(os.path.exists(path) for path in paths):
        return None
    try:
        photos = [tk.PhotoImage(master=root, file=path) for path in paths]
        root.iconphoto(True, *photos)           # True: also every later Toplevel
        root._foxsquirrel_icon_photos = photos   # keep references alive (replaces the last)
        if sys.platform == "win32" and os.path.exists(ico_path(mode)):
            root.iconbitmap(default=ico_path(mode))
    except tk.TclError:
        return None
    return mode


def regenerate_icon_sizes() -> list[str]:
    """Derive every PNG and ICO from the originals; return the files written.

    Run as ``python -m fox_squirrel.window_icon_artwork`` after replacing an
    original.  Requires Pillow.
    """
    from PIL import Image

    written: list[str] = []
    for mode in ICON_MODES:
        with Image.open(original_path(mode)) as source:
            source = source.convert("RGB")
            for size in PNG_SIZES:
                path = png_path(mode, size)
                source.resize((size, size), Image.LANCZOS).save(
                    path, format="PNG", optimize=True)
                written.append(path)
            path = ico_path(mode)
            source.resize((256, 256), Image.LANCZOS).save(
                path, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
            written.append(path)
    return written


if __name__ == "__main__":
    for written_path in regenerate_icon_sizes():
        print(written_path)
