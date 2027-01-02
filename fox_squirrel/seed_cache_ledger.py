"""
fox_squirrel.seed_cache_ledger
==============================

Purpose
-------
Keep the books.  The ledger is a SQLite database inside the destination folder
(``foxsquirrel-ledger.sqlite3``) recording every run, every playlist, every
item and every appearance of an item in a playlist, together with the
operator's exclusions.  It is the authority on prior work: what was taken,
what proved irretrievable, what the operator struck, and what the finished
files actually weigh per second of media.

A fox squirrel buries each nut in a cache of its own and recovers them through
the winter from memory; this module is that memory.

Design
------
**Why a database and not the archive file.**  yt-dlp's download archive is a
sequence of ``extractor id`` lines: adequate for one question (was this taken?)
and useless for every other.  The ledger buys crash resumption, run history,
provenance (which playlists is this file here on account of?), the calibration
corpus for the capacity preflight, and the exclusions the curation grid
remembers.  The archive file is still written, once, single-threaded, at the
close of every run, so that a bare ``yt-dlp --download-archive`` against the
same folder remains valid.

**Schema.**  Seven ``STRICT`` tables, created together at version 3:

  ``schema_meta``       key/value; holds ``schema_version``.
  ``schema_changelog``  one row per schema change, ISO 8601 UTC timestamps,
                        so that the file can account for its own history
                        without reference to the code that shaped it (the
                        G&H standard for database change logs).
  ``runs``              one row per run: when, which versions, which mode,
                        what verdict, and the full settings as text.
  ``playlists``         one row per playlist URL ever harvested.
  ``items``             one row per video identifier ever planned.
  ``appearances``       one row per (item, playlist): an item shared by four
                        playlists has four rows, and one file.
  ``exclusions``        the operator's strikes, by identifier, not playlist:
                        an item judged unwanted remains unwanted whichever
                        playlist next offers it.

**Status vocabulary** for ``items.status``: ``planned``, ``done``, ``failed``
(transient; retried next run), ``unavailable`` (terminal; never retried),
``excluded`` (struck by the operator).  An item already ``done`` that the
operator later excludes stays ``done``, because the file exists and the
ledger must not claim otherwise.

**Threads.**  The executor's workers report results from their own threads.
One connection is shared under a lock, in WAL mode, which is simpler than a
connection per thread and quite fast enough: the writes are a few per minute.

**Compatibility.**  A ledger stamped with a newer schema than this code knows
is refused, rather than written into and corrupted.  A Magpie 7.0.0 manifest
(``magpie-manifest.sqlite3``) is a different file and is never opened here; its
download history is honoured through its archive file and the folder scan (see
``harvest_planner``), which is all that is needed to avoid re-downloading.

Sources
-------
  * SQLite ``STRICT`` tables require 3.37.0 or later
    (sqlite.org/stricttables.html).
  * WAL mode permits readers concurrent with one writer; ``busy_timeout``
    makes a contending writer wait rather than fail (sqlite.org/wal.html).
  * ISO 8601-1:2019 extended format with a UTC designator; Python's
    ``datetime.isoformat()`` on an aware UTC instant emits ``+00:00``, which
    the standard admits as equivalent to ``Z``.
  * Magpie 7.0.0 ``manifest`` and Nutcracker 7.1.0 ``exclusions`` designs
    (30 July and 25 September 2026), from which this schema descends.
"""

from __future__ import annotations

import sqlite3
import statistics
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from . import APP_VERSION
from .harvest_settings import LEDGER_SCHEMA_VERSION

#: Minimum SQLite for STRICT tables.
MIN_SQLITE = (3, 37, 0)

#: Statuses an item may hold.
STATUSES = ("planned", "done", "failed", "unavailable", "excluded")

#: Statuses that remove an item from future plans.
SETTLED_STATUSES = ("done", "unavailable")

_DDL = (
    """CREATE TABLE IF NOT EXISTS schema_meta (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS schema_changelog (
        change_id     INTEGER PRIMARY KEY AUTOINCREMENT,
        applied_at    TEXT NOT NULL,          -- ISO 8601, UTC
        from_version  INTEGER NOT NULL,
        to_version    INTEGER NOT NULL,
        app_version   TEXT NOT NULL,
        description   TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS runs (
        run_id         INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at     TEXT NOT NULL,         -- ISO 8601, UTC
        finished_at    TEXT,                  -- ISO 8601, UTC
        app_version    TEXT NOT NULL,
        engine_version TEXT NOT NULL,         -- yt-dlp version string
        mode           TEXT NOT NULL,
        verdict        TEXT,
        settings_text  TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS playlists (
        playlist_url      TEXT PRIMARY KEY,
        label             TEXT NOT NULL,
        reported_count    INTEGER,
        enumerated_count  INTEGER NOT NULL,
        verdict           TEXT NOT NULL,      -- 'passed' or 'quarantined'
        last_run          INTEGER NOT NULL REFERENCES runs(run_id)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS items (
        video_id          TEXT PRIMARY KEY,
        title             TEXT,
        duration_s        REAL,               -- as listed at enumeration
        mode              TEXT NOT NULL,
        status            TEXT NOT NULL,
        filename          TEXT,
        bytes             INTEGER,
        last_error        TEXT,
        cause             TEXT,               -- completeness_gate cause
        attempts          INTEGER NOT NULL DEFAULT 0,
        first_seen        TEXT NOT NULL,      -- ISO 8601, UTC
        completed_at      TEXT                -- ISO 8601, UTC
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS appearances (
        video_id        TEXT NOT NULL REFERENCES items(video_id),
        playlist_url    TEXT NOT NULL REFERENCES playlists(playlist_url),
        playlist_index  INTEGER NOT NULL,
        last_run        INTEGER NOT NULL REFERENCES runs(run_id),
        PRIMARY KEY (video_id, playlist_url)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS exclusions (
        video_id     TEXT PRIMARY KEY,
        title        TEXT,                    -- as it stood when struck
        reason       TEXT NOT NULL,           -- 'grid' or 'sheet'
        excluded_at  TEXT NOT NULL            -- ISO 8601, UTC
    ) STRICT""",
)


def utc_now() -> str:
    """The present instant, ISO 8601 extended format, UTC, whole seconds."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LedgerTooNew(RuntimeError):
    """The ledger was written by a newer Fox Squirrel than this one."""


@dataclass(frozen=True)
class ItemRow:
    """One ``items`` row, as the planner and runner read it."""

    video_id: str
    title: str | None
    duration_s: float | None
    status: str
    filename: str | None
    bytes: int | None


class SeedCacheLedger:
    """The ledger database for one destination folder."""

    def __init__(self, path: str) -> None:
        if sqlite3.sqlite_version_info < MIN_SQLITE:
            raise RuntimeError(
                f"SQLite {sqlite3.sqlite_version} is too old; Fox Squirrel needs "
                f"{'.'.join(map(str, MIN_SQLITE))} or later (for STRICT tables). "
                "Install a current Python from python.org.")
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, timeout=10.0, check_same_thread=False,
                                   isolation_level=None)  # explicit transactions
        # Any failure from here to the end of construction must release the
        # connection before it propagates.  The caller never receives a
        # ledger object, so it can never call close(); an open connection
        # would then hold the database file (and its -wal and -shm
        # companions) until the garbage collector happened upon it.  Linux
        # tolerates that; Windows refuses to delete or rename a file another
        # handle holds open, which is how the refusal of a too-new ledger
        # (LedgerTooNew) left test_refuses_newer unable to clean up on the
        # first Windows run, 2 January 2027.  (See the ChangeLog entry of
        # that date.)
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA busy_timeout=10000")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._establish()
        except BaseException:
            # BaseException, not Exception: a KeyboardInterrupt during the
            # pragmas must not leak the handle either.  No checkpoint is
            # attempted; nothing was written that a checkpoint could save.
            self._db.close()
            raise

    # -- lifecycle -----------------------------------------------------------

    def close(self) -> None:
        """Checkpoint the WAL into the main file and release the connection."""
        with self._lock:
            try:
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass  # a failed checkpoint loses nothing; WAL replays on open
            self._db.close()

    def __enter__(self) -> "SeedCacheLedger":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _establish(self) -> None:
        """Create the schema if absent; refuse a ledger newer than this code.

        Creation, stamp and changelog row are one transaction, so that a crash
        midway can leave neither tables without a stamp nor a stamp without
        its changelog entry.
        """
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for statement in _DDL:
                    self._db.execute(statement)
                row = self._db.execute(
                    "SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
                found = int(row["value"]) if row else 0
                if found > LEDGER_SCHEMA_VERSION:
                    raise LedgerTooNew(
                        f"{self.path}: ledger schema v{found} is newer than this "
                        f"Fox Squirrel understands (v{LEDGER_SCHEMA_VERSION}); "
                        "update Fox Squirrel rather than risk the ledger.")
                if found < LEDGER_SCHEMA_VERSION:
                    self._db.execute(
                        "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (str(LEDGER_SCHEMA_VERSION),))
                    self._db.execute(
                        "INSERT INTO schema_changelog(applied_at, from_version, "
                        "to_version, app_version, description) VALUES(?,?,?,?,?)",
                        (utc_now(), found, LEDGER_SCHEMA_VERSION, APP_VERSION,
                         "Create Fox Squirrel ledger: schema_meta, "
                         "schema_changelog, runs, playlists, items, appearances, "
                         "exclusions."))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def _write(self, sql: str, params: Iterable | None = None, many: bool = False) -> int:
        """Execute one write in its own transaction; return rows changed."""
        with self._lock:
            before = self._db.total_changes
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if many:
                    self._db.executemany(sql, params or [])
                else:
                    self._db.execute(sql, tuple(params or ()))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
            return self._db.total_changes - before

    def _read(self, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
        """Execute one read under the lock."""
        with self._lock:
            return self._db.execute(sql, tuple(params)).fetchall()

    # -- runs and playlists -------------------------------------------------

    def begin_run(self, mode: str, engine_version: str, settings_text: str) -> int:
        """Open a run row; return its identifier."""
        with self._lock:
            self._write(
                "INSERT INTO runs(started_at, app_version, engine_version, mode, "
                "settings_text) VALUES(?,?,?,?,?)",
                (utc_now(), APP_VERSION, engine_version, mode, settings_text))
            return int(self._db.execute("SELECT last_insert_rowid()").fetchone()[0])

    def finish_run(self, run_id: int, verdict: str) -> None:
        """Close a run row with its verdict."""
        self._write("UPDATE runs SET finished_at=?, verdict=? WHERE run_id=?",
                    (utc_now(), verdict, run_id))

    def record_playlist(self, url: str, label: str, reported: int | None,
                        enumerated: int, verdict: str, run_id: int) -> None:
        """Upsert one playlist's enumeration outcome."""
        self._write(
            "INSERT INTO playlists(playlist_url, label, reported_count, "
            "enumerated_count, verdict, last_run) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(playlist_url) DO UPDATE SET label=excluded.label, "
            "reported_count=excluded.reported_count, "
            "enumerated_count=excluded.enumerated_count, "
            "verdict=excluded.verdict, last_run=excluded.last_run",
            (url, label, reported, enumerated, verdict, run_id))

    # -- items ----------------------------------------------------------------

    def plan_items(self, rows: Iterable[tuple[str, str | None, float | None]],
                   mode: str) -> None:
        """Upsert ``(video_id, title, duration_s)`` as planned.

        Settled items keep their status; a failed or excluded item returns to
        ``planned``, whereupon curation re-applies the exclusions ledger.
        """
        stamp = utc_now()
        self._write(
            "INSERT INTO items(video_id, title, duration_s, mode, status, first_seen) "
            "VALUES(?,?,?,?, 'planned', ?) "
            "ON CONFLICT(video_id) DO UPDATE SET "
            "title=COALESCE(excluded.title, items.title), "
            "duration_s=COALESCE(excluded.duration_s, items.duration_s), "
            "status=CASE WHEN items.status IN ('done','unavailable') "
            "THEN items.status ELSE 'planned' END",
            [(vid, title, duration, mode, stamp) for vid, title, duration in rows],
            many=True)

    def record_appearances(self, rows: Iterable[tuple[str, str, int]], run_id: int) -> None:
        """Record ``(video_id, playlist_url, playlist_index)`` appearances."""
        self._write(
            "INSERT INTO appearances(video_id, playlist_url, playlist_index, last_run) "
            "VALUES(?,?,?,?) ON CONFLICT(video_id, playlist_url) DO UPDATE SET "
            "playlist_index=excluded.playlist_index, last_run=excluded.last_run",
            [(vid, url, index, run_id) for vid, url, index in rows], many=True)

    def settled_ids(self) -> set[str]:
        """Identifiers taken or proven irretrievable: never planned again."""
        return {r["video_id"] for r in self._read(
            "SELECT video_id FROM items WHERE status IN ('done','unavailable')")}

    def status_of(self, video_id: str) -> str | None:
        """Return one item's status, or None if the ledger has never seen it."""
        rows = self._read("SELECT status FROM items WHERE video_id=?", (video_id,))
        return rows[0]["status"] if rows else None

    def mark_done(self, video_id: str, filename: str | None, size: int | None) -> None:
        """Record a completed item with its finished file's name and size."""
        self._write(
            "UPDATE items SET status='done', filename=?, bytes=?, completed_at=?, "
            "last_error=NULL, cause=NULL, attempts=attempts+1 WHERE video_id=?",
            (filename, size, utc_now(), video_id))

    def mark_failed(self, video_id: str, error: str, cause: str, terminal: bool) -> None:
        """Record a failure; terminal ones are filed as ``unavailable``."""
        self._write(
            "UPDATE items SET status=?, last_error=?, cause=?, attempts=attempts+1 "
            "WHERE video_id=? AND status <> 'done'",
            ("unavailable" if terminal else "failed", error[:2000], cause, video_id))

    def done_ids(self) -> list[str]:
        """Every identifier recorded done, for regenerating the archive file."""
        return [r["video_id"] for r in self._read(
            "SELECT video_id FROM items WHERE status='done' ORDER BY completed_at")]

    def calibration_rates(self, mode: str, limit: int, min_duration_s: float) -> list[float]:
        """Bytes per second of the most recent finished items in ``mode``."""
        rows = self._read(
            "SELECT bytes, duration_s FROM items WHERE status='done' AND mode=? "
            "AND bytes > 0 AND duration_s >= ? ORDER BY completed_at DESC LIMIT ?",
            (mode, min_duration_s, limit))
        return [r["bytes"] / r["duration_s"] for r in rows]

    def median_rate(self, mode: str, limit: int, min_duration_s: float) -> tuple[float | None, int]:
        """Median measured rate and the sample count it rests upon."""
        rates = self.calibration_rates(mode, limit, min_duration_s)
        return (statistics.median(rates) if rates else None), len(rates)

    # -- exclusions --------------------------------------------------------

    def excluded_ids(self) -> set[str]:
        """Every identifier the operator has struck and not reinstated."""
        return {r["video_id"] for r in self._read("SELECT video_id FROM exclusions")}

    def exclude(self, entries: Iterable[tuple[str, str | None]], reason: str) -> int:
        """Strike ``(video_id, title)`` pairs; return how many were new.

        An identifier already struck keeps its original timestamp: the ledger
        records when the operator *first* judged the item.
        """
        stamp = utc_now()
        return self._write(
            "INSERT INTO exclusions(video_id, title, reason, excluded_at) "
            "VALUES(?,?,?,?) ON CONFLICT(video_id) DO NOTHING",
            [(vid, title, reason, stamp) for vid, title in entries], many=True)

    def reinstate(self, video_ids: Iterable[str]) -> int:
        """Remove identifiers from the exclusions; return how many."""
        return self._write("DELETE FROM exclusions WHERE video_id=?",
                           [(vid,) for vid in video_ids], many=True)

    def mark_items_excluded(self, video_ids: Iterable[str]) -> None:
        """Set ``planned`` items to ``excluded``; settled items are untouched."""
        self._write("UPDATE items SET status='excluded' WHERE video_id=? "
                    "AND status IN ('planned','failed')",
                    [(vid,) for vid in video_ids], many=True)

    # -- introspection, for tests and the report ----------------------------

    def schema_version(self) -> int:
        """The schema version stamped in the file."""
        return int(self._read(
            "SELECT value FROM schema_meta WHERE key='schema_version'")[0]["value"])

    def changelog(self) -> list[sqlite3.Row]:
        """Every schema change, oldest first."""
        return self._read("SELECT * FROM schema_changelog ORDER BY change_id")
