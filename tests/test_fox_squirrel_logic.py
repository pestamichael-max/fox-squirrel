"""
test_fox_squirrel_logic
=======================

Purpose
-------
Exercise every decision Fox Squirrel makes that needs neither a network nor a
display: the completeness gate and its causes, the roster parser, the ledger
and its change log, the capacity arithmetic, the selection algebra and sheet,
the grid geometry, the cookie options, the folder scan, and the acoustic
survey's comparison and clustering.

Design
------
Plain ``unittest``, standard library only, so that the suite runs on any
machine with nothing installed beyond the program's own needs.
yt-dlp is not required: a stand-in module is placed in ``sys.modules`` before
the package is imported, which is exactly what ``extractor_seam`` exists to
allow.

Sources
-------
  * Python ``unittest`` documentation.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import types
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import ytdlp_stand_in  # noqa: E402  -- installs the stand-in yt_dlp module
from fox_squirrel import (acoustic_twin_survey, completeness_gate as gate,  # noqa: E402
                          disk_capacity_preflight as capacity, environment_preflight,
                          harvest_planner, playlist_roster, tile_geometry as geometry)
from fox_squirrel.harvest_settings import HarvestSettings  # noqa: E402
from fox_squirrel.seed_cache_ledger import LedgerTooNew, SeedCacheLedger  # noqa: E402
from fox_squirrel.tile_selection import Selection, apply_sheet, is_dead, write_sheet  # noqa: E402


class GateTest(unittest.TestCase):
    cfg = gate.GateConfig(tolerance=0.05)

    def test_causes(self):
        self.assertEqual(gate.classify_failure("ERROR: Private video. Sign in"), "unavailable")
        self.assertEqual(gate.classify_failure("Sign in to confirm your age"), "sign-in")
        self.assertEqual(gate.classify_failure("Sign in to confirm you’re not a bot"), "bot-check")
        self.assertEqual(gate.classify_failure("HTTP Error 403: Forbidden"), "expired")
        self.assertEqual(gate.classify_failure("timed out"), "error")
        self.assertEqual(gate.classify_failure(None), "error")

    def test_boundary_is_inclusive(self):
        self.assertTrue(gate.judge_enumeration("p", 475, 500, self.cfg).passed)
        self.assertFalse(gate.judge_enumeration("p", 474, 500, self.cfg).passed)

    def test_per_playlist_not_aggregate(self):
        # The trap the gate exists for: 120 of 932 hidden among healthy lists.
        healthy = [gate.judge_enumeration(f"h{i}", 1000, 1000, self.cfg) for i in range(17)]
        bad = gate.judge_enumeration("bad", 120, 932, self.cfg)
        aggregate = (sum(v.enumerated for v in healthy) + 120) / (17000 + 932)
        self.assertGreater(aggregate, 0.95)          # would pass if summed
        self.assertFalse(bad.passed)                 # caught when judged alone

    def test_unverifiable(self):
        self.assertTrue(gate.judge_enumeration("p", 3, None, self.cfg).passed)
        strict = gate.GateConfig(proceed_when_unverifiable=False)
        self.assertFalse(gate.judge_enumeration("p", 3, None, strict).passed)

    def test_stage_two_counts_excluded_as_covered(self):
        tally = gate.PlaylistTally("p", reported=100, enumerated=100, present=50,
                                   downloaded=30, excluded=17)
        tally.mark_failed("gone", "Video unavailable")
        tally.mark_failed("x", "Video unavailable")
        self.assertTrue(gate.judge_download(tally, self.cfg).ok)

    def test_stage_two_sign_in_diagnosis(self):
        tally = gate.PlaylistTally("p", reported=10, enumerated=10, downloaded=7)
        for n in range(3):
            tally.mark_failed(f"t{n}", "Sign in to confirm your age")
        verdict = gate.judge_download(tally, self.cfg)
        self.assertFalse(verdict.ok)
        self.assertIn("age-restricted", verdict.summary)


class RosterTest(unittest.TestCase):
    def test_parse(self):
        text = ("# comment\n\nCrates | https://www.youtube.com/playlist?list=A  # note\n"
                "https://www.youtube.com/playlist?list=B\nnot a url\n"
                "https://www.youtube.com/playlist?list=B\n"
                "https://example.com/x#frag\n")
        roster = playlist_roster.parse_roster(text, "r.txt")
        self.assertEqual(roster.entries[0], ("Crates", "https://www.youtube.com/playlist?list=A"))
        self.assertEqual(roster.entries[1][0], "playlist 2")
        self.assertEqual(roster.entries[2][1], "https://example.com/x#frag")
        self.assertEqual(len(roster.complaints), 2)
        self.assertTrue(roster.complaints[0].startswith("r.txt:5:"))

    def test_missing_file(self):
        roster = playlist_roster.read_roster_file("/nonexistent/roster.txt")
        self.assertEqual(roster.entries, [])
        self.assertEqual(len(roster.complaints), 1)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "ledger.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_changelog_iso8601_and_idempotent(self):
        SeedCacheLedger(self.path).close()
        with SeedCacheLedger(self.path) as ledger:
            rows = ledger.changelog()
            self.assertEqual(len(rows), 1)
            self.assertRegex(rows[0]["applied_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
            self.assertEqual(ledger.schema_version(), 1)

    def test_refuses_newer(self):
        SeedCacheLedger(self.path).close()
        db = sqlite3.connect(self.path)
        db.execute("UPDATE schema_meta SET value='99' WHERE key='schema_version'")
        db.commit()
        db.close()
        with self.assertRaises(LedgerTooNew):
            SeedCacheLedger(self.path)

    def test_refusal_releases_the_file(self):
        """A refused ledger must close its connection before raising.

        Windows will not delete a file that any handle holds open, so the
        Windows run of 2 January 2027 failed to clean up after
        test_refuses_newer.  Linux permits the deletion, so this test does
        not rely on it: it counts connections opened and closed instead.
        """
        from fox_squirrel import seed_cache_ledger as module
        opened: list = []

        class TrackingConnection(sqlite3.Connection):
            """A connection that records whether close() was called."""

            def close(self):
                self.was_closed = True
                super().close()

        real_connect = module.sqlite3.connect

        def tracking_connect(*args, **kwargs):
            connection = real_connect(*args, factory=TrackingConnection, **kwargs)
            connection.was_closed = False
            opened.append(connection)
            return connection

        SeedCacheLedger(self.path).close()
        db = sqlite3.connect(self.path)
        db.execute("UPDATE schema_meta SET value='99' WHERE key='schema_version'")
        db.commit()
        db.close()
        module.sqlite3.connect = tracking_connect
        try:
            with self.assertRaises(LedgerTooNew):
                SeedCacheLedger(self.path)
        finally:
            module.sqlite3.connect = real_connect
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].was_closed)
        # With the handle released the file can be renamed, which Windows
        # forbids while any handle remains open.
        os.replace(self.path, self.path + ".moved")

    def test_status_flow_and_calibration(self):
        with SeedCacheLedger(self.path) as ledger:
            ledger.plan_items([("a", "A", 100.0), ("b", "B", 200.0), ("c", "C", 10.0)], "video-max")
            ledger.mark_done("a", "A [a].mkv", 100_000)
            ledger.mark_failed("b", "Video unavailable", "unavailable", terminal=True)
            ledger.mark_done("c", "C [c].mkv", 99_999_999)      # too short to calibrate
            self.assertEqual(ledger.settled_ids(), {"a", "b", "c"})
            ledger.plan_items([("a", "A", 100.0)], "video-max")  # done stays done
            self.assertEqual(ledger.status_of("a"), "done")
            rate, samples = ledger.median_rate("video-max", 60, 30.0)
            self.assertEqual((rate, samples), (1000.0, 1))

    def test_exclusions(self):
        with SeedCacheLedger(self.path) as ledger:
            ledger.plan_items([("a", "A", 1.0)], "video-max")
            self.assertEqual(ledger.exclude([("a", "A"), ("b", "B")], "grid"), 2)
            self.assertEqual(ledger.exclude([("a", "A")], "grid"), 0)
            self.assertEqual(ledger.reinstate(["b"]), 1)
            ledger.mark_items_excluded(["a"])
            self.assertEqual(ledger.excluded_ids(), {"a"})
            self.assertEqual(ledger.status_of("a"), "excluded")


class CapacityTest(unittest.TestCase):
    def test_peak_formula_and_refusal(self):
        s = HarvestSettings(destination=".", workers=1, capacity_floor_bytes=0,
                            capacity_headroom=1.0, capacity_transient_multiple=2.0)
        rate = capacity.CalibratedRate(10.0, 0, "seed")
        found = capacity.assess([100.0, 200.0, None], s, rate, free_bytes=10_000)
        # unknown -> median 150: estimates 1000, 2000, 1500 = 4500; + 2*2000
        self.assertEqual(found.estimated_bytes, 4500.0)
        self.assertEqual(found.required_bytes, 8500.0)
        self.assertTrue(found.ok)
        self.assertFalse(capacity.assess([1000.0], s, rate, free_bytes=100).ok)

    def test_blend(self):
        tmp = tempfile.TemporaryDirectory()
        with SeedCacheLedger(os.path.join(tmp.name, "l.sqlite3")) as ledger:
            ledger.plan_items([(f"v{i}", "t", 100.0) for i in range(4)], "video-max")
            for i in range(4):
                ledger.mark_done(f"v{i}", None, 100 * 2000)
            s = HarvestSettings(destination=".")
            rate = capacity.calibrated_rate(ledger, s)
            self.assertEqual(rate.source, "blend")
            self.assertAlmostEqual(rate.value, 0.5 * 2000 + 0.5 * s.rate_seed())
        tmp.cleanup()


class SelectionTest(unittest.TestCase):
    def test_dead_last_and_locked(self):
        sel = Selection.from_items([("a", "[Private video]", None), ("b", "B", 1.0)], set())
        self.assertEqual([t.video_id for t in sel.tiles], ["b", "a"])
        self.assertFalse(sel.toggle(1))
        self.assertTrue(is_dead(" [deleted video] ", 3.0))
        self.assertFalse(is_dead("Live set", None))

    def test_range_under_filter(self):
        sel = Selection.from_items([("a", "live one", 1), ("b", "studio", 1), ("c", "live two", 1)], set())
        sel.set_filter("live")
        sel.toggle(0)
        sel.extend_to(2)
        self.assertEqual(sel.retained_ids(), ["b"])

    def test_sheet_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sheet.txt")
            sel = Selection.from_items([("a", "A\tx", 1), ("b", "B", 2)], set())
            write_sheet(path, sel)
            with open(path, encoding="utf-8") as h:
                text = h.read().replace("[x]\tb", "[ ]\tb") + "[ ]\tgone\t-\tvanished\n"
            with open(path, "w", encoding="utf-8") as h:
                h.write(text)
            fresh = Selection.from_items([("a", "A", 1), ("b", "B", 2)], set())
            complaints = apply_sheet(path, fresh)
            self.assertEqual(fresh.retained_ids(), ["a"])
            self.assertEqual(len(complaints), 1)


class GeometryTest(unittest.TestCase):
    m = geometry.Metrics()

    def test_hit_and_gutter(self):
        x, y = geometry.tile_origin(5, 4, self.m)
        self.assertEqual(geometry.hit(x + 1, y + 1, 10, 4, self.m), 5)
        self.assertIsNone(geometry.hit(x + self.m.tile_w + 1, y + 1, 10, 4, self.m))

    def test_window_is_half_open(self):
        top = self.m.margin + 10 * self.m.pitch_y
        r = geometry.visible_positions(top, self.m.pitch_y * 2, 1000, 4, self.m, overscan_rows=0)
        self.assertEqual((r.start, r.stop), (40, 48))

    def test_window_bounded_for_huge_lists(self):
        r = geometry.visible_positions(5_000_000, 800, 3000, 5, self.m, overscan_rows=2)
        self.assertLessEqual(len(r), 60)


class EnvironmentTest(unittest.TestCase):
    def test_cookie_options(self):
        s = HarvestSettings(destination=".", cookies_from_browser="brave")
        self.assertEqual(environment_preflight.cookie_options(s),
                         {"cookiesfrombrowser": ("brave", None, None, None)})
        s = HarvestSettings(destination=".", cookies_file="c.txt", cookies_from_browser="brave")
        self.assertEqual(environment_preflight.cookie_options(s), {"cookiefile": "c.txt"})
        s = HarvestSettings(destination=".", cookies_from_browser="librewolf", cookies_profile="/p")
        self.assertEqual(environment_preflight.cookie_options(s)["cookiesfrombrowser"][:2],
                         ("firefox", "/p"))

    def test_staleness(self):
        self.assertEqual(environment_preflight._age_in_days((2026, 7, 4), date(2026, 12, 12)), 161)

    def test_update_reports_failure(self):
        log = []
        fail = lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
        self.assertFalse(environment_preflight.update_engine(log.append, runner=fail))
        self.assertTrue(any("boom" in line for line in log))


class FolderScanTest(unittest.TestCase):
    def test_ids_stems_and_legacy_archives(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("Song [AAAAAAAAAAA].mkv", "Old Song.mp4", "Part [BBBBBBBBBBB].mp4.part"):
                open(os.path.join(d, name), "w").close()
            with open(os.path.join(d, ".yt-dlp-archive.txt"), "w") as h:
                h.write("youtube CCCCCCCCCCC\n")
            index = harvest_planner.scan_folder(d)
            self.assertEqual(index.ids, {"AAAAAAAAAAA", "CCCCCCCCCCC"})
            self.assertIn("Old Song", index.legacy_stems)


class SurveyTest(unittest.TestCase):
    def test_identical_and_shifted_match_unrelated_does_not(self):
        import random
        rng = random.Random(7)
        base = [rng.getrandbits(32) for _ in range(900)]
        shifted = base[12:] + [rng.getrandbits(32) for _ in range(12)]
        noisy = [c ^ (1 << rng.randrange(32)) for c in base]          # 1 bit of 32 flipped
        other = [rng.getrandbits(32) for _ in range(900)]
        self.assertGreater(acoustic_twin_survey.similarity(base, shifted), 0.99)
        self.assertGreater(acoustic_twin_survey.similarity(base, noisy), 0.95)
        self.assertLess(acoustic_twin_survey.similarity(base, other), 0.6)
        P = acoustic_twin_survey.Print
        groups = acoustic_twin_survey.cluster([P("a", 200.0, base), P("b", 201.0, noisy),
                                               P("c", 200.5, other), P("d", 400.0, base)])
        self.assertEqual([sorted(p.path for p in g) for g in groups], [["a", "b"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
