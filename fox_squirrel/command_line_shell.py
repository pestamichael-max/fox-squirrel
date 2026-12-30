"""
fox_squirrel.command_line_shell
===============================

Purpose
-------
The headless face of Fox Squirrel: for overnight runs, scripts, and a terminal
over SSH.  Every option the desk window offers is available here as a flag.

Design
------
Conventions follow the GNU Coding Standards: ``--help`` and ``--version``,
long options for everything, diagnostics prefixed with the program name, and
an exit status that means something (0 complete, 1 partial, 2 aborted,
3 cancelled, 4 bad invocation).

Choosing without a display is done through a *selection sheet* (``--sheet
PATH``): the first run writes the sheet and stops; the operator edits it,
changing ``[x]`` to ``[ ]`` for what he does not want; the second run applies
it and proceeds.  Without ``--sheet``, earlier strikes from the grid are
still honoured, so an unattended run never fetches what was struck at the desk.

Ctrl-C sets the same cancel flag the window's Cancel button sets, so that an
interrupted run still settles and writes its report.

Sources
-------
  * GNU Coding Standards, sections 4.7 ("Standards for Command Line
    Interfaces"), 4.7.1 (``--version``), 4.7.2 (``--help``), 4.4
    ("Formatting Error Messages").
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading

from . import APP_NAME, APP_VERSION, PROJECT_ID
from .harvest_settings import MODES, HarvestSettings

PROGRAM = "fox-squirrel"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROGRAM,
        description=f"{APP_NAME}: harvest YouTube playlists into one folder of "
                    "maximum-quality video, choosing what to keep first.",
        epilog="Exit status: 0 complete, 1 partial, 2 aborted, 3 cancelled, 4 bad usage.")
    p.add_argument("-d", "--destination", help="folder to fill (created if absent)")
    p.add_argument("-s", "--sources", metavar="FILE", help="playlist roster file")
    p.add_argument("-u", "--url", action="append", default=[],
                   help="a playlist URL (repeatable; alternative to --sources)")
    p.add_argument("--init", action="store_true",
                   help="write a commented example roster to --sources, then stop")
    p.add_argument("--sheet", metavar="PATH",
                   help="choose through a text selection sheet: written on the first "
                        "run, applied on the next")
    p.add_argument("--plan-only", action="store_true",
                   help="list, choose and budget, but fetch nothing")
    p.add_argument("--mode", choices=MODES, default="video-max",
                   help="video-max (default) or audio-mp3")
    p.add_argument("--container", choices=("mkv", "mp4"), default="mkv",
                   help="container for merged video (default mkv)")
    p.add_argument("--workers", type=int, default=2, help="downloads at once (default 2)")
    p.add_argument("--strict", action="store_true",
                   help="abort everything if any playlist fails its completeness check")
    p.add_argument("--tolerance", type=float, default=0.05,
                   help="permitted shortfall per playlist (default 0.05)")
    p.add_argument("--cookies-from-browser", metavar="BROWSER",
                   help="sign in with a browser's cookies: firefox, librewolf, brave, "
                        "chrome or edge (use a throwaway account)")
    p.add_argument("--cookies-profile", metavar="DIR", help="browser profile folder")
    p.add_argument("--cookies-file", metavar="FILE", help="a cookies.txt file")
    p.add_argument("--rate-limit", type=int, metavar="BYTES", help="bytes per second ceiling")
    p.add_argument("--temp-dir", metavar="DIR", help="scratch folder for partial files")
    p.add_argument("--no-enforce-capacity", action="store_true",
                   help="report disk space but do not refuse a run that may not fit")
    p.add_argument("--no-probe", action="store_true",
                   help="skip the test extraction before downloading")
    p.add_argument("--survey", action="store_true",
                   help="afterwards, report probable duplicate recordings (needs fpcalc)")
    p.add_argument("--update-ytdlp", action="store_true",
                   help="update yt-dlp for this Python, then stop")
    p.add_argument("-q", "--quiet", action="store_true", help="log only warnings and errors")
    p.add_argument("--version", action="version",
                   version=f"{PROGRAM} ({APP_NAME}) {APP_VERSION}  {PROJECT_ID}")
    return p


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run, and return the exit status."""
    args = _parser().parse_args(argv)

    def log(line: str) -> None:
        if not args.quiet or line.startswith(("WARNING", "ERROR", "UNEXPECTED")):
            print(line, flush=True)

    # Imported here so that --help and --version work even without yt-dlp.
    from . import environment_preflight, playlist_roster
    if args.update_ytdlp:
        return 0 if environment_preflight.update_engine(log) else 2
    if args.init:
        if not args.sources:
            print(f"{PROGRAM}: --init needs --sources FILE", file=sys.stderr)
            return 4
        try:
            playlist_roster.write_example_roster(args.sources)
        except FileExistsError:
            print(f"{PROGRAM}: {args.sources}: already exists; not overwritten", file=sys.stderr)
            return 4
        print(f"Example roster written to {args.sources}.")
        return 0
    if not args.destination:
        print(f"{PROGRAM}: --destination is required", file=sys.stderr)
        return 4

    entries: list[tuple[str, str]] = []
    if args.sources:
        roster = playlist_roster.read_roster_file(args.sources)
        for complaint in roster.complaints:
            print(f"{PROGRAM}: {complaint}", file=sys.stderr)
        entries += roster.entries
    if args.url:
        extra = playlist_roster.parse_roster("\n".join(args.url), origin="--url")
        for complaint in extra.complaints:
            print(f"{PROGRAM}: {complaint}", file=sys.stderr)
        entries += [e for e in extra.entries if e[1] not in {u for _, u in entries}]
    if not entries:
        print(f"{PROGRAM}: no usable playlists (give --sources or --url)", file=sys.stderr)
        return 4

    settings = HarvestSettings(
        destination=args.destination, sources=tuple(entries), temp_dir=args.temp_dir,
        mode=args.mode, video_container=args.container, workers=max(1, args.workers),
        strict_mode=args.strict, completeness_tolerance=args.tolerance,
        cookies_from_browser=args.cookies_from_browser, cookies_profile=args.cookies_profile,
        cookies_file=args.cookies_file, rate_limit=args.rate_limit,
        capacity_enforce=not args.no_enforce_capacity, probe_before_download=not args.no_probe,
        survey_after_run=args.survey)

    from .curation_bridge import sheet_chooser
    from .harvest_runner import run_harvest
    cancel = threading.Event()

    def interrupt(_signum, _frame) -> None:
        if cancel.is_set():
            raise KeyboardInterrupt   # a second Ctrl-C means "now"
        print(f"\n{PROGRAM}: cancelling after the current fragment (Ctrl-C again to force)",
              file=sys.stderr)
        cancel.set()

    signal.signal(signal.SIGINT, interrupt)
    chooser = sheet_chooser(args.sheet, log) if args.sheet else None
    result = run_harvest(settings, log=log, cancel_flag=cancel, chooser=chooser,
                         plan_only=args.plan_only)
    print(result.headline)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
