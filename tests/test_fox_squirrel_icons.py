"""
tests.test_fox_squirrel_icons
=============================

Purpose
-------
Check the window-icon artwork and the three looks: that every derived size
exists for every rendering at its stated edge; that the choice of rendering
honours a request and falls back to light; that each look's colours are
legible (WCAG contrast); that the window opens simple and light, turns dark
on the switch, turns developer when unfolded and returns on folding; and that
Tk accepts each icon.

Design
------
The Tk check is skipped when no display can be opened, so the suite still
runs headless; on the build machine it runs under a virtual display.

Sources
-------
  * fox_squirrel.window_icon_artwork, whose contract this file states.
"""

from __future__ import annotations

import os
import sys
import struct
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fox_squirrel import desk_colour_schemes as looks  # noqa: E402
from fox_squirrel import window_icon_artwork as art  # noqa: E402


def _tk_root_or_skip(case: unittest.TestCase):
    """A Tk root, or skip the test when no display can be opened."""
    try:
        import tkinter as tk
        return tk.Tk()
    except Exception as error:   # no display: nothing to show a window on
        case.skipTest(f"no display: {error}")


def _png_size(path: str) -> tuple[int, int]:
    """Width and height from a PNG's IHDR chunk, without Pillow."""
    with open(path, "rb") as handle:
        header = handle.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", header[16:24])


def _icons_present() -> bool:
    """True where the icon files, which may be held back, are in the tree."""
    return os.path.exists(art.original_path("light"))


class IconArtworkTest(unittest.TestCase):

    @unittest.skipUnless(_icons_present(), "the icon files are held back")
    def test_every_size_exists_at_its_stated_edge(self):
        for mode in art.ICON_MODES:
            self.assertTrue(os.path.exists(art.original_path(mode)), mode)
            self.assertTrue(os.path.exists(art.ico_path(mode)), mode)
            for size in art.PNG_SIZES:
                self.assertEqual(_png_size(art.png_path(mode, size)), (size, size))

    def test_requested_mode_wins_and_nonsense_falls_back_to_light(self):
        self.assertEqual(art.choose_icon_mode("developer"), "developer")
        self.assertEqual(art.choose_icon_mode("chartreuse"), "light")
        self.assertEqual(art.choose_icon_mode(None), "light")

    def test_missing_icons_leave_the_default(self):
        root = _tk_root_or_skip(self)
        import tempfile
        from unittest import mock
        try:
            root.withdraw()
            with tempfile.TemporaryDirectory() as empty, \
                    mock.patch.object(art, "ARTWORK_DIR", empty):
                for mode in art.ICON_MODES:
                    self.assertIsNone(art.apply_window_icon(root, mode))
        finally:
            root.destroy()

    @unittest.skipUnless(_icons_present(), "the icon files are held back")
    def test_tk_accepts_the_icon(self):
        root = _tk_root_or_skip(self)
        try:
            root.withdraw()
            for mode in art.ICON_MODES:
                self.assertEqual(art.apply_window_icon(root, mode), mode)
        finally:
            root.destroy()



class LooksTest(unittest.TestCase):

    def test_every_look_is_legible(self):
        for scheme in looks.SCHEMES.values():
            self.assertGreaterEqual(looks.contrast_ratio(scheme.ink, scheme.ground), 4.5, scheme.name)
            self.assertGreaterEqual(looks.contrast_ratio(scheme.field_ink, scheme.field), 4.5, scheme.name)
            self.assertGreaterEqual(looks.contrast_ratio(scheme.accent_ink, scheme.accent), 3.0, scheme.name)
            self.assertGreaterEqual(looks.contrast_ratio(scheme.accent, scheme.ground), 3.0, scheme.name)
            g = scheme.grid
            self.assertGreaterEqual(looks.contrast_ratio(g.cream, g.tile), 4.5, scheme.name)
            self.assertGreaterEqual(looks.contrast_ratio(g.flag_ink, g.flag), 4.5, scheme.name)
            self.assertIn(scheme.icon_mode, art.ICON_MODES)

    def test_unfolding_overrides_dark(self):
        self.assertEqual(looks.scheme_for(False, False).name, "light")
        self.assertEqual(looks.scheme_for(True, False).name, "dark")
        self.assertEqual(looks.scheme_for(False, True).name, "developer")
        self.assertEqual(looks.scheme_for(True, True).name, "developer")

    def test_window_evolves_and_returns(self):
        root = _tk_root_or_skip(self)
        import tempfile
        from unittest import mock
        from fox_squirrel import desk_window
        try:
            with tempfile.TemporaryDirectory() as home, \
                    mock.patch.object(desk_window, "_config_path",
                                      lambda: os.path.join(home, "desk-window.json")):
                window = desk_window.DeskWindow(root)
                root.update_idletasks()
                self.assertEqual(window.scheme.name, "light")
                self.assertFalse(window.options_frame.winfo_ismapped())
                self.assertEqual(window.start_button.cget("text"), "Make it happen")
                window.dark.set(True)
                window._apply_look()
                self.assertEqual(window.scheme.name, "dark")
                if _icons_present():
                    self.assertEqual(
                        root._foxsquirrel_icon_photos[0].cget("file"),
                        art.png_path("dark", 256))
                window._toggle_expanded()
                root.update()
                self.assertEqual(window.scheme.name, "developer")
                self.assertTrue(window.options_frame.winfo_ismapped())
                self.assertEqual(str(window.dark_check.cget("state")), "disabled")
                window._toggle_expanded()
                root.update()
                self.assertEqual(window.scheme.name, "dark")
                self.assertFalse(window.options_frame.winfo_ismapped())
                window._save_memory()
                root.destroy()
                root = _tk_root_or_skip(self)
                again = desk_window.DeskWindow(root)
                self.assertEqual(again.scheme.name, "dark")    # remembered
                self.assertFalse(again.expanded)               # opens simple
        finally:
            try:
                root.destroy()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
