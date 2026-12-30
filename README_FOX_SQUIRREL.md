<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="fox_squirrel/artwork/foxsquirrel-icon-dark-256.png">
    <img src="fox_squirrel/artwork/foxsquirrel-icon-light-256.png" width="160" alt="Fox Squirrel: a squirrel in headphones holding a quarter-inch jack beside a small amplifier">
  </picture>
</p>

# Fox Squirrel

> **Alpha.** Fox Squirrel 1.0.0 passes its automated tests but has not yet been
> run against live YouTube or on Windows by its makers. Expect rough edges, keep
> a backup of any folder you point it at, and please report what breaks.

*Gather many YouTube playlists into one folder of maximum-quality video, and choose
what to keep before a single byte is fetched.*

Fox Squirrel (GH-FOXSQUIRREL-001) is named for the eastern fox squirrel, a
scatter-hoarder that buries each nut in its own cache across a wide territory,
remembers where, and recovers what it chose to keep. The program does the same with
playlists: it gathers from many into one store, and remembers both what it has
gathered and what you declined.

It succeeds, and replaces, the Club Ripper, Magpie and Nutcracker downloaders,
all now deprecated.

---

## What a run does

| Phase | What happens |
|---|---|
| **0. Preflight** | Checks yt-dlp's age, ffmpeg, a JavaScript runtime (node or deno) and yt-dlp-ejs. Without ffmpeg, video drops to about 720p and the log says so loudly. |
| **1. Plan** | Lists each playlist in turn (with polite pauses), checks each one against the total it reports for itself, and folds every distinct video into one plan. A playlist that lists short gets one retry by a second method; if it is still short it is set aside and the others carry on. |
| **1b. Choose** | Opens a grid of thumbnails. Click a tile to switch it off; shift-click for a range; filter by words; all on, all off, invert. What you switch off is remembered for every later run. Private and deleted videos show locked off. |
| **2. Verify** | Estimates the disk space for what you chose (from durations, calibrated against the sizes of files already downloaded) and refuses to start a run that will not fit. Then it fully checks one real video, so a run that YouTube will refuse stops in seconds instead of failing every item for hours. |
| **3. Fetch** | Downloads two at a time: best video plus best audio, merged into `.mkv` (or `.mp4`). Each failure is caught, classified and retried as its cause deserves. Cancel stops mid-file; partial files resume next time. |
| **4. Settle** | Checks each playlist again against what the folder now holds, writes the report, and, if asked, lists probable duplicate recordings. |

### Files Fox Squirrel keeps in your video folder

| File | Purpose |
|---|---|
| `foxsquirrel-ledger.sqlite3` | The record of everything: runs, playlists, videos, what you struck. Back it up with the folder. |
| `foxsquirrel-archive.txt` | Rewritten each run, so plain `yt-dlp --download-archive` also works on this folder. |
| `foxsquirrel-report.txt` | The full account of the last run: every failure, its cause, and what to do about it. |
| `foxsquirrel-duplicate-candidates.txt` | Probable duplicate recordings, if you asked for the survey. Nothing is ever deleted. |

Videos are named `Title [video id].mkv`. Files left by Club Ripper
(`.yt-dlp-archive.txt`, `Title.mp4`, `Title [id].mkv`) and by Magpie are read where
they are and never renamed, so nothing already downloaded is downloaded again.

### When things fail

The report groups failures by cause and says what to do about each one:

| Cause | Meaning | What to do |
|---|---|---|
| unavailable | Gone, private, geo-blocked, members-only | Nothing; it will not be tried again |
| sign-in | Age-restricted | Turn on **Signing in** with a browser (a throwaway Google account is wise) or a `cookies.txt`, then run again |
| bot-check | YouTube wants proof this is not a bot | Wait an hour; signing in helps |
| expired | The stream address timed out part-way (long videos) | Run again; the partial file resumes |
| error | Anything else | Run again; if it persists, press **Update yt-dlp** and restart |

---

## Requirements

* Python 3.10 or later from python.org (it includes Tkinter and a new enough SQLite).
* `pip install -U -r fox-squirrel-requirements.txt` (yt-dlp with its JavaScript
  components, and Pillow for the thumbnails).
* **ffmpeg** on PATH, for full-quality video (Windows: `winget install Gyan.FFmpeg`).
* **node** or **deno** on PATH, for YouTube's signature solving
  (Windows: `winget install OpenJS.NodeJS.LTS`).
* Optional: **fpcalc** (Chromaprint) on PATH, for the duplicate-recording survey.

## Use

```
python launch_fox_squirrel_desk.py
```

Paste playlist URLs (one per line; `Label | URL` is fine), pick a folder, press
**Make it happen**. The thumbnail grid opens once the playlists are listed.

The window opens light and simple. **Dark mode** switches the whole look, and is
remembered. **More options** unfolds everything else (container, audio only,
downloads at once, signing in, the duplicate survey, Update yt-dlp and the log)
and puts on the developer look; folding it puts the simple face back.

Without a window:

```
python launch_fox_squirrel_cli.py -d "D:\Videos\Sets" -u "https://www.youtube.com/playlist?list=..."
python launch_fox_squirrel_cli.py -d "D:\Videos\Sets" -s playlists.txt --sheet choose.txt
python launch_fox_squirrel_cli.py --help
```

With `--sheet`, the first run writes a text sheet and stops; change `[x]` to `[ ]`
for what you do not want, then run the same command again.

Exit status: 0 complete, 1 partial, 2 aborted, 3 cancelled, 4 bad usage.

## Tests

```
python -m unittest discover -s tests -v
```

44 tests; they replace yt-dlp with a stand-in, so they need no network and can
fabricate the failures a live host will not reliably produce.

## Design

The full design, with the reasoning behind each decision, is in
`FOX_SQUIRREL_DESIGN_SPEC.md` and in each module's docstring.

## Licence

The source code and documentation are under the Apache License 2.0; see `LICENSE`
and `NOTICE`.

**The icons are not.** The Fox Squirrel icons in `fox_squirrel/artwork` are
Copyright 2026 Griswold & Hamilton Technologies LLC, all rights reserved. A fork
or modified version must use artwork of its own; see
`fox_squirrel/artwork/FOX_SQUIRREL_ARTWORK_RIGHTS.txt`.
