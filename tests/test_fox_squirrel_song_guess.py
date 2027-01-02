"""
tests.test_fox_squirrel_song_guess
==================================

Purpose
-------
Check the experimental "Guess songs" button the operator asked for on
2 January 2027, judged by title and running time only: which titles it takes
for music, which for talk, which it leaves unsure; that a talk word outweighs
a music word; that the grid's button switches only what it is sure of, acts
only on the tiles shown, never on a locked tile, and says what it did.

Design
------
The guessing rules are tested without a display.  The grid check needs Tk
and a display and is skipped without them; it collects garbage after itself
on the main thread (see ``TkTestCase`` in test_fox_squirrel_grid_window).

Sources
-------
  * fox_squirrel.song_likeness_guess and the grid, whose contracts this file
    states.
"""

from __future__ import annotations

import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fox_squirrel import song_likeness_guess as sg  # noqa: E402
from fox_squirrel.tile_selection import Selection  # noqa: E402


class GuessRulesTest(unittest.TestCase):

    def test_music(self):
        self.assertEqual(sg.guess("Artist - Song (Official Video)", 212), sg.SONG)
        self.assertEqual(sg.guess("Artist - Song", 212), sg.SONG)           # shape and length
        self.assertEqual(sg.guess("Song ft. Guest (Extended Mix)", 420), sg.SONG)
        self.assertEqual(sg.guess("DJ Name | Boiler Room London DJ Set", 3600), sg.SONG)

    def test_talk(self):
        self.assertEqual(sg.guess("Album Review: Artist - Song (Official Video)", 900), sg.NOT_SONG)
        self.assertEqual(sg.guess("The Weekly Podcast Episode 112", 4200), sg.NOT_SONG)
        self.assertEqual(sg.guess("Producer reacts to my track", 600), sg.NOT_SONG)
        self.assertEqual(sg.guess("Morning news roundup", 300), sg.NOT_SONG)
        self.assertEqual(sg.guess("Let's play: chapter one", 1800), sg.NOT_SONG)

    def test_unsure_is_left_alone(self):
        self.assertEqual(sg.guess("Sunrise", 3600), sg.UNSURE)              # a long plain title
        self.assertEqual(sg.guess("Sunrise", None), sg.UNSURE)

    def test_whole_words_only(self):
        self.assertEqual(sg.score("Left behind", None), 0)                  # "ft" inside "left"
        self.assertEqual(sg.score("Reviewing the house", None), 2)          # "house", not "review"

    def test_set_each_respects_view_and_lock(self):
        sel = Selection.from_items([("a", "A", 1.0), ("b", "B", 1.0), ("c", "[Private video]", None)],
                                   set())
        sel.show_only([1, 2])
        changed = sel.set_each({0: False, 1: False, 2: True})
        self.assertEqual(changed, 1)
        self.assertEqual([t.on for t in sel.tiles], [True, False, False])


class GuessButtonTest(unittest.TestCase):

    def tearDown(self):
        gc.collect()   # on the main thread; see TkTestCase in the grid tests

    def test_button_switches_what_it_is_sure_of(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as error:
            self.skipTest(f"no display: {error}")
        from fox_squirrel import curation_grid
        try:
            sel = Selection.from_items([("v0", "Artist - Song (Official Video)", 212.0),
                                        ("v1", "Weekly Podcast Episode 3", 3600.0),
                                        ("v2", "Sunrise", 3600.0)], set())
            sel.tiles[0].on = False            # the guess should switch this on
            sel.tiles[2].on = False            # unsure: must stay off
            dialog = curation_grid.CurationDialog(root, sel)
            root.update()
            self.assertIn("experimental", dialog.guess_button.cget("text"))
            dialog._guess_songs()
            root.update()
            self.assertEqual([t.on for t in sel.tiles], [True, False, False])
            note = dialog.guess_note.cget("text")
            self.assertIn("1 songs on, 1 not songs off, 1 unsure", note)
            self.assertIn("Please check", note)
            dialog._cancel()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
