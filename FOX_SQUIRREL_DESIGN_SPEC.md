# Fox Squirrel 1.0.0 — minimum design specification

GH-FOXSQUIRREL-001 · Griswold & Hamilton Technologies LLC · 30 December 2026

## 1. Purpose

Harvest one or more YouTube playlists into a single folder of the highest-quality
video the source affords, for use in video DJ sets, letting the operator choose
which videos to keep before anything is downloaded.

## 2. Requirements

Gathered from the operator's own statements across the project's history.

| # | Requirement | First stated |
|---|---|---|
| R1 | Download every item of large playlists (300 to 3,000+), with no cap | 2026-06-28 |
| R2 | Highest-quality **video**, not audio | 2026-06-28, again 2026-12-29 |
| R3 | Skip anything already downloaded, by scanning the folder | 2026-06-28 |
| R4 | Check the listing is complete (within 5 %) before downloading | 2026-06-28 |
| R5 | One failed item never stops the run; report at the end | 2026-07-12 |
| R6 | Many playlists into one folder, each duplicate fetched once | 2026-07-30 |
| R7 | Check the drive has room first | 2026-07-30 |
| R8 | Thumbnail grid with on/off per item, to choose before downloading | 2026-09-25 |
| R9 | Signing in for age-restricted items that fail with 403 | 2026-12-13 |
| R10 | Long videos that 403 part-way recover with a fresh link | 2026-12-13 |
| R11 | Notice a stale yt-dlp before it fails everything | 2026-12-13 |
| R12 | Runs on Windows with Python 3.13 | 2026-07-12 |
| R13 | One merged build: Club Ripper v6 with Nutcracker 7.1.0, everything at once | 2026-12-29 |
| R14 | Distinctive, project-specific file names; no generic names | 2026-12-29 |
| R15 | Public, Apache-2.0, under the name Fox Squirrel | 2026-12-29 |

## 3. Architecture

```
desk_window ─┐                      ┌─ environment_preflight ─ extractor_seam ─ yt-dlp
             ├─ harvest_runner ─────┼─ harvest_planner ─ completeness_gate
command_line_┘   (phases 0–4)       ├─ curation_bridge ─ tile_selection
  shell                             │        └─ curation_grid ─ tile_geometry, thumbnail_fetcher
                                    ├─ disk_capacity_preflight
                                    ├─ harvest_executor ─ extractor_seam
                                    ├─ harvest_report
                                    ├─ acoustic_twin_survey (fpcalc)
                                    └─ seed_cache_ledger (SQLite)   harvest_settings (everything)
```

Every module states its purpose, design and sources in its own docstring.

## 4. Decisions, and the alternatives set aside

| Decision | Chosen | Set aside, and why |
|---|---|---|
| Base of the merge | 7.x package layout, v6's download recipe and checks | v6 single file grown (would not hold 7.x's features cleanly); 7.x as it stood (audio default, never run) |
| Default mode | `video-max`, `.mkv` | Magpie's `audio-mp3`, which contradicted R2 |
| First listing pass | Default extractor path; `skip=webpage` only as a remedy | v6's `skip=webpage` first, which found 202 of 638 on 2026-07-12 |
| Gate scope | Per playlist | Aggregate, which hides one short playlist among healthy ones |
| A short playlist | Quarantine; others proceed (`--strict` aborts) | Abort all, as v6 did |
| Authority on prior work | SQLite ledger; archive file regenerated for interoperability | Archive file alone |
| Old folders | Read Club Ripper and Magpie files in place | Rename them (7.1.0's plan), which the no-retroactive-renaming rule forbids |
| Disk estimate | Duration × median measured rate; peak, not sum | Per-video full extraction (500 round trips, bot checks) |
| Grid at scale | Windowed drawing, 400-picture cache | Draw every tile (7.1.0), which stalls at 3,000 |
| Duplicate recordings | Report only | Delete automatically (false positives on a DJ crate are unacceptable) |
| yt-dlp dependence | One seam module; update on request | Fork (rejected 2026-12-13) |

## 5. Versioning

Fox Squirrel starts at **1.0.0** (operator's choice, 30 December 2026). Versions
take the form **Release.new.Patch** (`R.n.P`), and every change that is pushed gets
its own number.

| Slot | Raised by | Example |
|---|---|---|
| **R**, release | A main-line release | 1.x.x to 2.x.x |
| **n**, new | New functionality, a sub-release, or an emergency patch | 1.23.78 to 1.24.78 |
| **P**, patch | A fix for something broken or an odd inconsistency | 1.23.78 to 1.23.79 |

The middle and last numbers are **two independent counters**: raising one never
resets the other (for example, 1.23.78 becomes 1.26.78
or 1.23.79). Each push raises its counter by one. What happens to
the middle and last numbers when the release number rises is settled with the
operator when the first main-line release after 1.x comes.

### Release procedure and history (binding on whoever pushes)

The repository's history is kept, never wiped and republished. Every change lands
as commits on top of the last, and every release is tagged.

1. Make the change in one or more commits, each doing one thing, with a message
   that says what and why. Add a GNU ChangeLog entry for it in the same commit.
2. Raise the one slot the change calls for (table above), leaving the others as they
   are. Set `APP_VERSION` in `fox_squirrel/__init__.py`, add the dated release line to
   `ChangeLog`, and bring this specification into step, in one commit titled
   `Release R.n.P`.
3. Run the whole test suite; release nothing that fails.
4. Tag that commit with an annotated tag `vR.n.P` (for example `v1.0.0`) whose
   message names what the release contains.
5. Push the commits and the tag together (`git push origin main --follow-tags`).
   Never force-push `main`, never rewrite a published commit, never delete a tag.
6. Build the downloadable zip from the tag (`git archive --format=zip
   --prefix=fox-squirrel/ vR.n.P`), so the zip matches the tag exactly.

The history begins at `v1.0.0`, committed on 30 December 2026 in layers (engine,
planning, fetching, choosing, the window, the looks, the documents); every layer
was written in the same session, so the layers record the structure, not separate
dates of work. Those commits carry a placeholder author address; before the first
push the publisher may set the real author on those unpushed commits (author only,
no content change), after which nothing published is rewritten. The private record
(`fox-squirrel-private-records/`) lives outside this repository and never enters it.

## 5a. Icons

Three renderings of one drawing (a squirrel in headphones holding a quarter-inch
jack beside a small amplifier), supplied by the operator on 30 December 2026 as his
own artwork for the project: **light** (on white), **dark** (white-outlined, on
black) and **developer** (russet squirrel at a valve amplifier, within cream and
orange rings). The 1024-pixel originals are kept untouched in `fox_squirrel/artwork`
as `foxsquirrel-icon-<mode>-original.jpg` (SHA-256 light 5ee84773…, dark 68bc14b9…,
developer 9adc3e54…); PNGs at 256/64/48/32/16 and one `.ico` per rendering are
derived from them by `python -m fox_squirrel.window_icon_artwork`, never edited by
hand.

* The desk window and the grid show the icon in the title bar and on the taskbar.
  On Windows the process claims its own taskbar identity, so the squirrel replaces
  Python's icon.
* **Held back (operator's decision, 30 December 2026):** the icon files are not in
  the public repository or its history yet. The program shows the toolkit's default
  icon without them, and the tests that need the files are skipped.
* **Licence (operator's decision, 30 December 2026):** the icons are *not* under
  Apache-2.0. They are Copyright Griswold & Hamilton Technologies LLC, all rights
  reserved, so forks must use their own; recorded in `NOTICE`, the README and
  `fox_squirrel/artwork/FOX_SQUIRREL_ARTWORK_RIGHTS.txt`. Set aside: Apache-2.0 for
  the icons too, which would let any copy keep the brand. The program runs without
  the icon files, so a fork can drop them.
* **Alpha marking:** the operator agreed that Fox Squirrel may go public before the
  first live run if it is plainly marked alpha; the README opens with that notice,
  to be removed in the first release after the live and stress tests pass.

## 5b. Two faces, three looks

The operator's design of 30 December 2026: a simple first face, which shifts by
itself into the developer look when the options are opened:

| Window state | Look and icon | What shows |
|---|---|---|
| Fresh install, folded | **light** | Playlists, folder, **Make it happen**, Cancel, progress, one status line |
| Dark mode switched on, folded | **dark** (remembered) | The same |
| **More options** unfolded | **developer**, automatically | Adds Load roster file, every option, Update yt-dlp, the log |
| Folded again | back to light or dark | The simple face |

* Each look is a whole colour scheme taken from its icon (`desk_colour_schemes`),
  applied on ttk's `clam` theme because Windows' native theme ignores colours.
  The thumbnail grid wears the same look as the window that opened it.
* The window always opens folded. While unfolded, the dark switch is greyed, since
  the developer look overrides it; its setting returns on folding.
* Every look passes WCAG contrast: 4.5:1 for text, 3:1 for the accent (tested).
* Set aside: following the Windows taskbar theme (the first draft), replaced by the
  operator's light-by-default rule; remembering the unfolded state, set aside so the
  simple face is always the one first met.

## 6. Data

The ledger (`foxsquirrel-ledger.sqlite3`, STRICT tables, WAL): `schema_meta`,
`schema_changelog` (ISO 8601 UTC), `runs`, `playlists`, `items`, `appearances`,
`exclusions`. Item statuses: planned, done, failed, unavailable, excluded.

## 7. Failure handling

Five causes (`completeness_gate.CAUSES`): unavailable (terminal), sign-in (retried
only with cookies), bot-check (30 s back-off), expired (fresh extraction resumes the
partial file), error (retried). The report groups failures by cause with the remedy
for each, and is written on every exit path.

## 8. Verification

* 44 automated tests (`tests/`), against a stand-in yt-dlp: gate arithmetic,
  roster, ledger and change log, capacity, selection and sheet, geometry, cookie
  options, folder scan, acoustic matching, and whole runs (shared items, second run,
  quarantine, strict, remedial pass, Club Ripper folder, remembered strikes, cancel
  at the grid, long-video 403, classified failures, cancel mid-run, plan-only,
  disk refusal, unlistable playlist).
* The desk window and grid were driven under a virtual display on Linux: a
  3,001-tile grid held 270 canvas items; a full run through the window with one
  tile struck downloaded the other five. The three looks were captured from the
  same virtual display, and a test unfolds, folds and reopens the window.
* Not yet verified: a live run against YouTube (the build machine cannot reach it),
  thumbnails loading (same reason), and the window on Windows. The first run on
  Windows is the live test.

## 9. Open items

* The pinned last-known-good yt-dlp fallback (the other half of the 2026-12-13
  adapter-seam option) is not built; it needs a decision on where the second copy lives.
* Windows installer: the operator's standing rule (30 December 2026) is a bundled
  one-click installer beside the repository for nearly every app. He chose a setup
  wizard, then decided it should be one shared G&H wizard, consistent across the
  brand, that can offer his other projects as optional extras. Fox Squirrel's
  installer will come from that shared wizard, built later as its own work; no
  Fox Squirrel-only installer is planned.
* GitHub publication goes through a privacy scan of files and history.
