"""
tests.test_fox_squirrel_lookalikes
==================================

Purpose
-------
Check the look-alike flag the operator asked for on 2 January 2027: which
pairs of planned items it finds by tidied title and running time, which it
must not find (a remix, an extended mix, a track five minutes longer, a dead
item), how the pictures grade a pair, that a corner logo does not count as a
difference, the side-by-side view's order and its effect on the bulk
buttons, and that the grid draws a badge on each paired tile without
switching anything off.

Design
------
The pairing rules and the fingerprint are tested without a display; the
fingerprint tests need Pillow and are skipped without it.  The grid check
needs Tk and a display and is skipped without them.

Sources
-------
  * fox_squirrel.lookalike_tile_pairs and the grid, whose contracts this file
    states; the operator's examples from the first Windows run.
"""

from __future__ import annotations

import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fox_squirrel import lookalike_tile_pairs as la  # noqa: E402
from fox_squirrel.tile_selection import Selection, Tile  # noqa: E402


def _tiles(*rows) -> list[Tile]:
    """Tiles from ``(title, seconds)`` rows, identifiers v0, v1, ..."""
    return [Tile(f"v{i}", title, seconds) for i, (title, seconds) in enumerate(rows)]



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

class TitleKeyTest(unittest.TestCase):

    def test_noise_removed_but_real_brackets_kept(self):
        self.assertEqual(la.title_key("Artist - Song (Official Video) [HD]"), "artist song")
        self.assertEqual(la.title_key("ARTIST – Sóng (Lyrics)"), "artist song")
        self.assertEqual(la.title_key("Artist ft. Guest - Song"), "artist feat guest song")
        self.assertEqual(la.title_key("Artist - Song (Extended Mix)"), "artist song extended mix")
        self.assertEqual(la.title_key("Artist - Song (Official Music Video 4K)"), "artist song")


class FindPairsTest(unittest.TestCase):

    def test_same_track_two_uploaders_a_few_seconds_apart(self):
        tiles = _tiles(("Artist - Song (Official Video)", 212),
                       ("Something else entirely", 240),
                       ("ARTIST - SONG [HD]", 217))
        pairs = la.find_pairs(tiles)
        self.assertEqual([(p.first, p.second) for p in pairs], [(0, 2)])
        self.assertEqual(pairs[0].seconds_apart, 5)

    def test_word_order_does_not_hide_a_pair(self):
        tiles = _tiles(("Artist - Song", 300), ("Song - Artist", 303))
        self.assertEqual(len(la.find_pairs(tiles)), 1)

    def test_long_sets_get_a_proportional_tolerance(self):
        tiles = _tiles(("DJ Name live at Fabric 2019", 3600), ("DJ Name live at Fabric 2019", 3650))
        self.assertEqual(len(la.find_pairs(tiles)), 1)          # 50 s within 2% of an hour
        tiles = _tiles(("Artist - Song", 200), ("Artist - Song", 230))
        self.assertEqual(la.find_pairs(tiles), [])              # 30 s apart on a short track

    def test_a_different_recording_is_not_paired(self):
        tiles = _tiles(("Artist - Song", 212), ("Artist - Song (Extended Mix)", 215),
                       ("Artist - Song (Other Artist Remix)", 214))
        self.assertEqual(la.find_pairs(tiles), [])

    def test_unknown_duration_needs_a_near_identical_title(self):
        tiles = _tiles(("Artist - Song (Official Video)", 212), ("Artist - Song", None),
                       ("Artist - Another Song", None))
        self.assertEqual([(p.first, p.second) for p in la.find_pairs(tiles)], [(0, 1)])

    def test_dead_items_are_never_paired(self):
        tiles = _tiles(("Artist - Song", 212), ("Artist - Song", 212))
        tiles[1].dead = True
        self.assertEqual(la.find_pairs(tiles), [])

    def test_side_by_side_order_groups_partners(self):
        tiles = _tiles(("A - One", 100), ("B - Two", 200), ("C - Three", 300),
                       ("A - One (Lyrics)", 101), ("B - Two [HD]", 203), ("A - One", 99))
        order = la.side_by_side_order(la.find_pairs(tiles))
        self.assertEqual(order, [0, 3, 5, 1, 4])

    def test_the_selection_view_scopes_the_bulk_buttons(self):
        sel = Selection(_tiles(("A", 1), ("B", 2), ("C", 3), ("D", 4)))
        sel.show_only([2, 0])
        self.assertEqual(sel.visible(), [2, 0])
        sel.set_all(False)
        self.assertEqual([t.on for t in sel.tiles], [False, True, False, True])
        sel.set_filter("")
        self.assertEqual(sel.visible(), [0, 1, 2, 3])


class FingerprintTest(unittest.TestCase):

    def setUp(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError as error:
            self.skipTest(f"no Pillow: {error}")
        self.Image, self.ImageDraw = Image, ImageDraw

    def _picture(self, seed: int):
        """A 192x108 picture of coloured bands, different for each seed."""
        image = self.Image.new("RGB", (192, 108), (20, 20, 20))
        draw = self.ImageDraw.Draw(image)
        for n in range(12):
            shade = (seed * 37 + n * 53) % 256
            draw.rectangle((n * 16, (seed * 7 + n * 11) % 60, n * 16 + 15, 107),
                           fill=(shade, 255 - shade, (shade * 3) % 256))
        return image

    def test_a_corner_logo_does_not_count(self):
        plain = self._picture(1)
        logo = plain.copy()
        self.ImageDraw.Draw(logo).rectangle((160, 80, 191, 107), fill=(255, 255, 255))
        self.assertEqual(la.grade(la.picture_fingerprint(plain), la.picture_fingerprint(logo)),
                         la.GRADE_LIKELY)

    def test_grades(self):
        a, b = la.picture_fingerprint(self._picture(1)), la.picture_fingerprint(self._picture(9))
        self.assertEqual(la.grade(a, None), la.GRADE_CHECK)
        self.assertEqual(la.grade(a, a), la.GRADE_LIKELY)
        self.assertEqual(la.grade(0, (1 << 64) - 1), la.GRADE_DIFFER)
        self.assertNotEqual(a, b)


class GridBadgeTest(TkTestCase):

    def test_paired_tiles_wear_a_badge_and_stay_on(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as error:
            self.skipTest(f"no display: {error}")
        from fox_squirrel import curation_grid
        try:
            sel = Selection.from_items([("v0", "Artist - Song (Official Video)", 212.0),
                                        ("v1", "Other - Thing", 100.0),
                                        ("v2", "ARTIST - SONG [HD]", 217.0)], set())
            dialog = curation_grid.CurationDialog(root, sel)
            dialog.geometry("1100x760")
            root.update()
            self.assertEqual(len(dialog.pairs), 1)
            badge = [dialog.canvas.itemcget(i, "text") for i in dialog.canvas.find_withtag("la0")
                     if dialog.canvas.type(i) == "text"]
            self.assertEqual(badge, ["#1 \u2248 #3: check"])
            self.assertEqual(curation_grid.badge_text(12, [214, 230], "likely"),
                             "#12 \u2248 #214 +1: likely")
            self.assertFalse(dialog.canvas.find_withtag("la1"))     # unpaired tile: no badge
            self.assertTrue(all(t.on for t in sel.tiles))            # a flag, never a switch-off
            dialog._toggle_lookalike_view()
            root.update()
            self.assertEqual(dialog._order, [0, 2])
            self.assertEqual(dialog.lookalike_button.cget("text"), "Show all")
            dialog._toggle_lookalike_view()
            root.update()
            self.assertEqual(dialog._order, [0, 1, 2])
            dialog._cancel()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
