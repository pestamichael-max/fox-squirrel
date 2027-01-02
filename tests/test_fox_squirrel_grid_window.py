"""
tests.test_fox_squirrel_grid_window
===================================

Purpose
-------
Check the changes the operator asked for after the first Windows run of
2 January 2027: the thumbnail grid may be resized, maximised and put full
screen, with the tiles reflowing; each tile's running time stands on its own
line below the title, outside the picture; and every scroll bar, in the grid
and in the desk window, is a quarter larger than the theme's own.

Design
------
The arithmetic (where the time line and the switch sit, how large a scroll
bar is, what size the grid opens at, what the time line says) is tested
without a display.  The window checks open real Tk windows and are skipped
when no display can be opened; on the build machine they run under a
virtual display (Xvfb).  Whether Windows draws a maximise box cannot be seen
from Linux; what can be checked is the cause of its absence, a transient
window, and that the grid is no longer one.

Sources
-------
  * fox_squirrel.tile_geometry, fox_squirrel.curation_grid and
    fox_squirrel.desk_colour_schemes, whose contracts this file states.
  * Tk 8.6 ``wm`` manual: ``wm transient`` with one argument returns the
    master, or an empty string for a window that is not transient.
"""

from __future__ import annotations

import gc
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fox_squirrel import tile_geometry as geometry  # noqa: E402
from fox_squirrel.tile_selection import Selection  # noqa: E402


def _tk_root_or_skip(case: unittest.TestCase):
    """A Tk root, or skip the test when Tk or a display is missing."""
    try:
        import tkinter as tk
        return tk.Tk()
    except Exception as error:   # no Tk, or no display to show a window on
        case.skipTest(f"no display: {error}")



class TkTestCase(unittest.TestCase):
    """Base for tests that open Tk windows.

    After each test the garbage collector is run here, on the main thread.
    A destroyed Tk root that is left for the collector may otherwise be
    finalised later on whatever thread happens to trigger a collection (in
    this suite, the download workers of the harvest tests), and Tcl aborts
    the process when an interpreter is deleted from a thread other than its
    own ("async handler deleted by the wrong thread").  The application has
    one root for its whole life, so only the test suite meets this.
    """

    def tearDown(self):
        gc.collect()

class TileLayoutTest(unittest.TestCase):
    """Where the running time and the switch now sit on a tile."""

    def test_time_line_is_below_the_picture_and_inside_the_tile(self):
        m = geometry.Metrics()
        for position in (0, 1, 7, 23):
            x, y = geometry.tile_origin(position, 5, m)
            tx, ty = geometry.time_anchor(position, 5, m)
            self.assertGreater(ty, y + m.thumb_h)          # outside the picture
            self.assertLess(ty, y + m.tile_h)              # inside the tile
            self.assertGreaterEqual(tx, x)
            x0, y0, x1, y1 = geometry.switch_box(position, 5, m)
            self.assertLessEqual(y0 - 1, ty)               # switch on the same line
            self.assertGreaterEqual(y1 + 1, ty)
            self.assertLessEqual(x1, x + m.tile_w)
            self.assertLess(tx, x0)                        # time left of the switch
            # The time line starts below the two title lines.
            self.assertGreaterEqual(geometry.time_line_top(position, 5, m),
                                    y + m.thumb_h + 40)

    def test_a_click_on_the_time_line_toggles_that_tile(self):
        m = geometry.Metrics()
        tx, ty = geometry.time_anchor(6, 4, m)
        self.assertEqual(geometry.hit(tx + 2, ty, 20, 4, m), 6)


class GridArithmeticTest(unittest.TestCase):
    """Running-time text, opening size and scroll-bar size."""

    def setUp(self):
        # The grid and scheme modules import tkinter; a Python built without
        # it (some Linux packagings) can run everything else in the suite.
        try:
            import tkinter  # noqa: F401
        except ImportError as error:
            self.skipTest(f"no tkinter: {error}")

    def test_running_time_label(self):
        from fox_squirrel.curation_grid import running_time_label
        self.assertEqual(running_time_label(305), "5:05")
        self.assertEqual(running_time_label(3725), "1:02:05")
        self.assertEqual(running_time_label(None), "length unknown")

    def test_opening_size(self):
        from fox_squirrel.curation_grid import opening_size
        self.assertEqual(opening_size(1920, 1080), (1632, 918))
        self.assertEqual(opening_size(1280, 800), (1100, 760))   # the floor
        self.assertEqual(opening_size(1000, 700), (1000, 700))   # never past the screen

    def test_scroll_bars_a_quarter_larger(self):
        from fox_squirrel.desk_colour_schemes import CLAM_ARROWSIZE, scrollbar_thickness
        self.assertEqual(scrollbar_thickness(96 / 72), 18)            # 14 x 1.25 -> 17.5 -> 18
        self.assertEqual(scrollbar_thickness(1.0), 18)                # low density keeps full size
        self.assertEqual(scrollbar_thickness(2 * 96 / 72), 35)        # a 192-dot screen
        self.assertGreaterEqual(scrollbar_thickness(96 / 72) / CLAM_ARROWSIZE, 1.25)


class GridWindowTest(TkTestCase):
    """The real grid window, under a display."""

    def _selection(self) -> Selection:
        items = [(f"v{i:03d}", f"Track number {i}", 60.0 * i + 5) for i in range(1, 60)]
        items.append(("vnone", "A listing with no duration", None))
        return Selection.from_items(items, set())

    def test_resizable_not_transient_full_screen_and_escape(self):
        root = _tk_root_or_skip(self)
        from fox_squirrel import curation_grid
        try:
            root.geometry("400x300")
            dialog = curation_grid.CurationDialog(root, self._selection())
            root.update()
            self.assertEqual(dialog.resizable(), (True, True))
            self.assertEqual(str(dialog.wm_transient()), "")       # Windows: maximise box
            # Reflow: a wider canvas holds more columns.
            dialog.geometry("700x600")
            root.update()
            narrow = dialog._cols
            dialog.geometry("1500x600")
            root.update()
            self.assertGreater(dialog._cols, narrow)
            # Full screen and back; Escape leaves full screen, not the run.
            dialog._toggle_full_screen()
            root.update()
            self.assertTrue(dialog.full_screen)
            self.assertIn("Leave", dialog.full_screen_button.cget("text"))
            dialog._on_escape()
            root.update()
            self.assertFalse(dialog.full_screen)
            self.assertTrue(dialog.winfo_exists())
            self.assertFalse(dialog.confirmed)
            # Scroll bar: a quarter larger than clam's 14 pixels.
            from tkinter import ttk
            size = int(ttk.Style(dialog).lookup("Vertical.TScrollbar", "arrowsize"))
            self.assertGreaterEqual(size, 18)
            # Escape outside full screen still cancels, as before.
            dialog._on_escape()
            root.update()
            self.assertFalse(dialog.confirmed)
        finally:
            root.destroy()

    def test_running_time_is_drawn_below_the_picture(self):
        root = _tk_root_or_skip(self)
        from fox_squirrel import curation_grid
        try:
            dialog = curation_grid.CurationDialog(root, self._selection())
            dialog.geometry("1100x760")
            root.update()
            self.assertTrue(dialog._items)
            for position, ids in dialog._items.items():
                tile = dialog.selection.tiles[dialog._order[position]]
                text = dialog.canvas.itemcget(ids["dur"], "text")
                self.assertEqual(text, curation_grid.running_time_label(tile.duration_s))
                _, y0, _, _ = dialog.canvas.bbox(ids["dur"])
                _, tile_y = geometry.tile_origin(position, dialog._cols, dialog.m)
                self.assertGreaterEqual(y0, tile_y + dialog.m.thumb_h)   # not on the picture
            dialog._cancel()
        finally:
            root.destroy()


class DeskScrollBarTest(TkTestCase):
    """The desk window's two text boxes wear the larger, themed scroll bar."""

    def test_text_boxes_use_themed_scroll_bars(self):
        root = _tk_root_or_skip(self)
        from unittest import mock
        from tkinter import ttk
        from fox_squirrel import desk_window
        try:
            with tempfile.TemporaryDirectory() as home, \
                    mock.patch.object(desk_window, "_config_path",
                                      lambda: os.path.join(home, "desk-window.json")):
                window = desk_window.DeskWindow(root)
                root.update_idletasks()
                for box in (window.urls, window.log_box):
                    self.assertIsInstance(box.vbar, ttk.Scrollbar)
                size = int(ttk.Style(root).lookup("Vertical.TScrollbar", "arrowsize"))
                self.assertGreaterEqual(size, 18)
                # Applying a look again does not compound the growth.
                window._apply_look()
                again = int(ttk.Style(root).lookup("Vertical.TScrollbar", "arrowsize"))
                self.assertEqual(again, size)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
