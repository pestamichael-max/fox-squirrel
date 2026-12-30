"""
test_fox_squirrel_harvest_run
=============================

Purpose
-------
Drive whole runs end to end through ``harvest_runner.run_harvest`` against the
stand-in yt-dlp: several playlists into one folder, the completeness gate and
its remedial pass, quarantine, deduplication across playlists and against
files left by Club Ripper, choosing in a (scripted) grid, the long-video 403
recovery, terminal and sign-in failures, cancellation, plan-only, and a
second run that fetches nothing and remembers what was struck.

Design
------
Every test builds a fresh ``World`` and a temporary destination, and injects
a sleeper that does not sleep, so the suite runs in about a second.

Sources
-------
  * Python ``unittest`` documentation.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import ytdlp_stand_in  # noqa: E402
from fox_squirrel.harvest_runner import (EXIT_ABORTED, EXIT_CANCELLED, EXIT_COMPLETE,  # noqa: E402
                                         EXIT_PARTIAL, run_harvest)
from fox_squirrel.harvest_settings import HarvestSettings  # noqa: E402
from fox_squirrel.seed_cache_ledger import SeedCacheLedger  # noqa: E402

A = "https://www.youtube.com/playlist?list=A"
B = "https://www.youtube.com/playlist?list=B"
C = "https://www.youtube.com/playlist?list=C"


def ids(prefix: str, n: int) -> list[str]:
    """``n`` 11-character identifiers beginning with ``prefix``."""
    return [f"{prefix}{i:010d}"[:11] for i in range(n)]


class HarvestRunTest(unittest.TestCase):
    def setUp(self):
        ytdlp_stand_in.WORLD = ytdlp_stand_in.World()
        self.world = ytdlp_stand_in.WORLD
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = self.tmp.name
        self.lines: list[str] = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_once(self, sources, chooser=None, **overrides):
        options = {"capacity_floor_bytes": 0, "sleep_between_items": None}
        options.update(overrides)
        settings = HarvestSettings(destination=self.dest, sources=tuple(sources), **options)
        return run_harvest(settings, log=self.lines.append, chooser=chooser,
                           sleeper=lambda s: None)

    def report(self):
        with open(os.path.join(self.dest, "foxsquirrel-report.txt"), encoding="utf-8") as h:
            return h.read()

    def files(self):
        return sorted(n for n in os.listdir(self.dest) if n.endswith(".mkv"))

    def test_two_playlists_one_folder_shared_items_once(self):
        a, b = ids("a", 5), ids("b", 3)
        self.world.playlist(A, a)
        self.world.playlist(B, b + a[:2])               # shares two items with A
        result = self.run_once([("Crates", A), ("Ref", B)])
        self.assertEqual(result.exit_code, EXIT_COMPLETE, result.headline)
        self.assertEqual(len(self.files()), 8)
        self.assertEqual(sorted(self.world.downloads), sorted(a + b))
        with open(os.path.join(self.dest, "foxsquirrel-archive.txt")) as h:
            self.assertEqual(len(h.read().split("\n")) - 1, 8)
        report = self.report()
        self.assertIn("RESULT: DONE", report)
        with SeedCacheLedger(os.path.join(self.dest, "foxsquirrel-ledger.sqlite3")) as ledger:
            rows = ledger._read("SELECT COUNT(*) AS n FROM appearances")
            self.assertEqual(rows[0]["n"], 10)          # provenance kept for shared items

    def test_second_run_fetches_nothing(self):
        self.world.playlist(A, ids("a", 4))
        self.run_once([("A", A)])
        self.world.downloads.clear()
        result = self.run_once([("A", A)])
        self.assertEqual(result.exit_code, EXIT_COMPLETE)
        self.assertEqual(self.world.downloads, [])

    def test_short_playlist_quarantined_others_proceed(self):
        self.world.playlist(A, ids("a", 120), reported=932)
        self.world.playlist(B, ids("b", 3))
        result = self.run_once([("Big", A), ("Small", B)])
        self.assertEqual(result.exit_code, EXIT_PARTIAL, result.headline)
        self.assertEqual(sorted(self.world.downloads), ids("b", 3))

    def test_strict_mode_aborts(self):
        self.world.playlist(A, ids("a", 120), reported=932)
        result = self.run_once([("Big", A)], strict_mode=True)
        self.assertEqual(result.exit_code, EXIT_ABORTED)
        self.assertEqual(self.world.downloads, [])

    def test_remedial_pass_adopted(self):
        full = ids("a", 100)
        self.world.playlist(A, full[:60], reported=100, remedial=full[:98])
        result = self.run_once([("A", A)])
        self.assertEqual(result.exit_code, EXIT_COMPLETE, result.headline)
        self.assertEqual(len(self.world.downloads), 98)

    def test_club_ripper_folder_respected(self):
        a = ids("a", 4)
        self.world.playlist(A, a)
        with open(os.path.join(self.dest, ".yt-dlp-archive.txt"), "w") as h:
            h.write(f"youtube {a[0]}\n")
        open(os.path.join(self.dest, f"Song {a[1]}.mp4"), "w").close()       # v1-era name
        result = self.run_once([("A", A)])
        self.assertEqual(result.exit_code, EXIT_COMPLETE)
        self.assertEqual(sorted(self.world.downloads), a[2:])
        self.assertTrue(os.path.exists(os.path.join(self.dest, ".yt-dlp-archive.txt")))

    def test_grid_strikes_are_remembered(self):
        a = ids("a", 5)
        self.world.playlist(A, a)

        def strike_two(selection, rate):
            for vid in a[:2]:
                selection.toggle(selection.position(vid))
            return True

        result = self.run_once([("A", A)], chooser=strike_two)
        self.assertEqual(result.exit_code, EXIT_COMPLETE, result.headline)
        self.assertEqual(sorted(self.world.downloads), a[2:])
        self.world.playlist(A, a + ids("n", 1))           # the playlist grows
        self.world.downloads.clear()
        result = self.run_once([("A", A)])                # unattended: no chooser
        self.assertEqual(self.world.downloads, ids("n", 1))

    def test_grid_cancel_downloads_nothing(self):
        self.world.playlist(A, ids("a", 3))
        result = self.run_once([("A", A)], chooser=lambda s, r: False)
        self.assertEqual(result.exit_code, EXIT_CANCELLED)
        self.assertEqual(self.world.downloads, [])

    def test_expired_long_video_recovers(self):
        a = ids("a", 2)
        self.world.playlist(A, a)
        self.world.scripts[a[0]] = ["ERROR: unable to download video data: HTTP Error 403: Forbidden"]
        result = self.run_once([("A", A)])
        self.assertEqual(result.exit_code, EXIT_COMPLETE, result.headline)
        self.assertEqual(sorted(self.world.downloads), a)

    def test_failures_classified_and_reported(self):
        a = ids("a", 10)
        self.world.playlist(A, a, titles={a[9]: "[Private video]"})
        self.world.scripts[a[0]] = ["ERROR: Sign in to confirm your age"] * 3
        self.world.scripts[a[1]] = ["ERROR: Video unavailable"] * 3
        result = self.run_once([("A", A)], completeness_tolerance=0.1)
        self.assertEqual(result.exit_code, EXIT_PARTIAL, result.headline)
        report = self.report()
        self.assertIn("SIGN-IN (1)", report)
        self.assertIn("UNAVAILABLE (2)", report)
        self.assertEqual(self.world.downloads.count(a[0]), 0)
        # without cookies the age-gated item is tried once, not three times
        self.assertEqual(len(self.world.scripts[a[0]]), 2)
        with SeedCacheLedger(os.path.join(self.dest, "foxsquirrel-ledger.sqlite3")) as ledger:
            self.assertEqual(ledger.status_of(a[1]), "unavailable")
            self.assertEqual(ledger.status_of(a[9]), "unavailable")
            self.assertEqual(ledger.status_of(a[0]), "failed")

    def test_cancel_mid_run(self):
        self.world.playlist(A, ids("a", 6))
        cancel = threading.Event()
        self.world.on_download = lambda vid: cancel.set() if vid == ids("a", 6)[1] else None
        settings = HarvestSettings(destination=self.dest, sources=(("A", A),), workers=1,
                                   capacity_floor_bytes=0, sleep_between_items=None)
        result = run_harvest(settings, log=self.lines.append, cancel_flag=cancel,
                             sleeper=lambda s: None)
        self.assertEqual(result.exit_code, EXIT_CANCELLED, result.headline)
        self.assertEqual(self.world.downloads, ids("a", 6)[:1])
        self.assertTrue(os.path.exists(os.path.join(self.dest, "foxsquirrel-report.txt")))

    def test_plan_only_and_capacity_refusal(self):
        self.world.playlist(A, ids("a", 3))
        result = self.run_once([("A", A)], capacity_floor_bytes=10 ** 18)
        self.assertEqual(result.exit_code, EXIT_ABORTED)
        self.assertIn("disk space", result.headline)
        settings = HarvestSettings(destination=self.dest, sources=(("A", A),), capacity_floor_bytes=0)
        result = run_harvest(settings, log=self.lines.append, plan_only=True, sleeper=lambda s: None)
        self.assertEqual(result.exit_code, EXIT_COMPLETE)
        self.assertEqual(self.world.downloads, [])

    def test_unlistable_playlist(self):
        result = self.run_once([("Gone", C)])
        self.assertEqual(result.exit_code, EXIT_ABORTED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
