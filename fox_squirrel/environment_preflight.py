"""
fox_squirrel.environment_preflight
==================================

Purpose
-------
Inspect the machine before any network work, adapt the run to what is found,
and, at the operator's request, bring yt-dlp up to date.  Then, once a plan
exists, probe one real item end to end so that a run doomed by a YouTube change
stops in seconds with a plain diagnosis, instead of failing every item for
hours.

Design
------
**Checks, from Club Ripper v6, none of them fatal:**

  * yt-dlp's version, with a warning if it predates the 2026-06-13 pagination
    fix, and (new in Fox Squirrel) a warning if it is merely *stale*, older than
    ``YTDLP_STALE_AFTER_DAYS``.  On 12 December 2026 a five-month-old build
    failed 41 of 41 downloads; the only cure was an update.
  * ffmpeg on PATH.  Without it, the separate best-video and best-audio
    streams cannot be merged, so ``video-max`` is quietly demoted to
    ``video-single`` (best pre-merged file, about 720p) and the log says so
    loudly.  Audio mode without ffmpeg cannot work at all and is refused.
  * A JavaScript runtime (deno or node).  Current yt-dlp delegates YouTube's
    signature and ``n``-parameter solving to external JavaScript; without a
    runtime, formats silently go missing.
  * The ``yt-dlp-ejs`` package, which ships those JavaScript components for
    pip installations.

**The update.**  ``update_engine`` runs ``python -m pip install -U
"yt-dlp[default]"`` with the *same* interpreter that is running Fox Squirrel,
which is the only way to be sure the update lands where it is used (the
lesson of 12 July 2026, when an editor ran Python 3.14 against a yt-dlp in
3.13).  A module already imported cannot be safely replaced in a running
process, so the caller is told to restart.  The update is never automatic: it
changes the operator's machine, and runs only when he asks for it.

**The probe.**  ``probe_first_item`` performs a *full* extraction (not flat) of
one planned item and checks that at least one video format came back.  This
is the "test one video before each run" idea of 13 December 2026, done
without spending a download.  A refusal is classified by
``completeness_gate.classify_failure`` so that the operator learns whether to
update, sign in, or wait.

**Signing in.**  ``cookie_options`` turns the settings into yt-dlp's cookie
options.  LibreWolf is a Firefox derivative that yt-dlp does not name; it is
passed as ``firefox`` with an explicit profile directory, discovered here when
the operator gives none.

Sources
-------
  * yt-dlp README (2026), "EJS": signature solving uses yt-dlp-ejs components
    run by a JS runtime; ``pip install -U "yt-dlp[default]"`` installs them.
  * yt-dlp README, ``--cookies-from-browser BROWSER[:PROFILE]``; supported
    names include firefox, brave, chrome, chromium, edge, opera, vivaldi.
    The API form is a tuple ``(browser, profile, keyring, container)``.
  * LibreWolf profile locations: ``%APPDATA%\\librewolf\\Profiles`` on Windows,
    ``~/.librewolf`` on Linux (LibreWolf documentation, "Profiles").
  * yt-dlp's own guidance that heavy use of a signed-in account can lead to
    the account being flagged; hence the advice to use a throwaway account.
"""

from __future__ import annotations

import glob
import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from . import extractor_seam as seam
from .completeness_gate import classify_failure
from .harvest_settings import (FORMAT_VIDEO_MAX, PAGINATION_FIX_DATE,
                               YTDLP_STALE_AFTER_DAYS, HarvestSettings)

Log = Callable[[str], None]


@dataclass
class EnvironmentFindings:
    """What the preflight found, and the mode the run will actually use."""

    engine_version: str = "unknown"
    engine_age_days: int | None = None
    ffmpeg: str | None = None
    js_runtime: str | None = None
    ejs_present: bool = False
    effective_mode: str = "video-max"
    fatal: str | None = None            # set only when the run cannot proceed
    warnings: list[str] = field(default_factory=list)


def _age_in_days(version_date: tuple[int, int, int] | None,
                 today: date | None = None) -> int | None:
    """Days between a yt-dlp release date and today; None if undated."""
    if version_date is None:
        return None
    try:
        released = date(*version_date)
    except ValueError:
        return None
    return ((today or date.today()) - released).days


def check_environment(settings: HarvestSettings, log: Log,
                      today: date | None = None) -> EnvironmentFindings:
    """Run every check, log the findings, and decide the effective mode."""
    found = EnvironmentFindings()
    found.engine_version = seam.engine_version()
    version_date = seam.engine_version_date(found.engine_version)
    found.engine_age_days = _age_in_days(version_date, today)
    log(f"yt-dlp version: {found.engine_version}"
        + (f" ({found.engine_age_days} days old)" if found.engine_age_days is not None else ""))
    if version_date and version_date < PAGINATION_FIX_DATE:
        found.warnings.append("yt-dlp predates the 2026-06-13 pagination fix")
        log("WARNING: this yt-dlp predates the 2026-06-13 playlist-pagination fix; "
            "long playlists may list short.")
    if found.engine_age_days is not None and found.engine_age_days > YTDLP_STALE_AFTER_DAYS:
        found.warnings.append(f"yt-dlp is {found.engine_age_days} days old")
        log(f"WARNING: yt-dlp is {found.engine_age_days} days old.  YouTube changes "
            "often; if items fail, use 'Update yt-dlp' and restart Fox Squirrel.")

    found.ffmpeg = shutil.which("ffmpeg")
    if settings.mode == "audio-mp3":
        found.effective_mode = "audio-mp3"
        if not found.ffmpeg:
            found.fatal = ("Audio mode needs ffmpeg, which is not on PATH.  "
                           "Install it (winget install Gyan.FFmpeg) and reopen "
                           "the terminal, or choose video mode.")
            log("ERROR: " + found.fatal)
    elif found.ffmpeg:
        found.effective_mode = "video-max"
        log("ffmpeg found: downloading MAX-QUALITY video (best video + best audio, "
            f"merged into .{settings.video_container}).")
    else:
        found.effective_mode = "video-single"
        found.warnings.append("ffmpeg absent; video capped near 720p")
        log("WARNING: ffmpeg NOT found: downloading the best single-file video, "
            "about 720p at most.  This will not fail, but for 1080p and 4K install "
            "ffmpeg (winget install Gyan.FFmpeg), reopen the terminal, and run again.")

    runtime = shutil.which("deno") or shutil.which("node")
    found.js_runtime = os.path.basename(runtime) if runtime else None
    if found.js_runtime:
        log(f"JavaScript runtime found: {found.js_runtime}")
    else:
        found.warnings.append("no JavaScript runtime")
        log("WARNING: no JavaScript runtime (node or deno) on PATH.  YouTube "
            "signature solving needs one; formats may go missing.  "
            "Install: winget install OpenJS.NodeJS.LTS")
    try:
        found.ejs_present = importlib.util.find_spec("yt_dlp_ejs") is not None
    except (ImportError, ValueError):
        found.ejs_present = False
    if not found.ejs_present:
        log('NOTE: yt-dlp-ejs not detected.  If YouTube downloads misbehave, '
            'reinstall with the [default] extra (Update yt-dlp does this).')
    return found


def engine_update_command() -> list[str]:
    """The command that updates yt-dlp for *this* interpreter."""
    return [sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"]


def update_engine(log: Log, runner: Callable = subprocess.run) -> bool:
    """Update yt-dlp in place; return True on success.

    ``runner`` is injectable for tests.  Output is relayed to the log line by
    line so that the operator sees pip's own account of what it did.
    """
    command = engine_update_command()
    log("Updating yt-dlp: " + " ".join(f'"{c}"' if " " in c else c for c in command))
    try:
        result = runner(command, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"ERROR: could not run pip: {exc}")
        return False
    for line in (result.stdout or "").splitlines()[-15:]:
        log("  pip: " + line)
    if result.returncode != 0:
        for line in (result.stderr or "").splitlines()[-10:]:
            log("  pip: " + line)
        log("ERROR: the yt-dlp update failed (see the pip lines above).")
        return False
    log("yt-dlp updated.  Close and reopen Fox Squirrel so the new version is used.")
    return True


def find_librewolf_profile() -> str | None:
    """Return the most recently used LibreWolf profile directory, or None.

    A Firefox-family profile directory is recognised by its ``cookies.sqlite``;
    the newest one by modification time is taken to be the profile in use.
    """
    candidates: list[str] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates += glob.glob(os.path.join(appdata, "librewolf", "Profiles", "*"))
    home = os.path.expanduser("~")
    candidates += glob.glob(os.path.join(home, ".librewolf", "*"))
    candidates += glob.glob(os.path.join(home, ".var", "app", "io.gitlab.librewolf-community",
                                         ".librewolf", "*"))
    profiles = [p for p in candidates if os.path.isfile(os.path.join(p, "cookies.sqlite"))]
    if not profiles:
        return None
    return max(profiles, key=lambda p: os.path.getmtime(os.path.join(p, "cookies.sqlite")))


def cookie_options(settings: HarvestSettings, log: Log | None = None) -> dict:
    """Translate the sign-in settings into yt-dlp options.

    A cookies file takes precedence over a browser, being the more explicit.
    """
    if settings.cookies_file:
        return {"cookiefile": settings.cookies_file}
    browser = (settings.cookies_from_browser or "").strip().lower()
    if not browser:
        return {}
    profile = settings.cookies_profile
    if browser == "librewolf":
        profile = profile or find_librewolf_profile()
        if not profile and log:
            log("WARNING: no LibreWolf profile found; set its folder in the "
                "sign-in settings.  Continuing without cookies.")
            return {}
        browser = "firefox"
    return {"cookiesfrombrowser": (browser, profile, None, None)}


def probe_first_item(url: str, base_options: dict) -> tuple[str | None, str | None]:
    """Fully extract one item; return ``(cause, diagnosis)``.

    ``(None, None)`` means healthy.  Otherwise ``cause`` is a
    ``completeness_gate`` cause, so that the caller can tell an item-specific
    refusal (``sign-in``, ``unavailable``: try another item) from one that
    condemns the whole run (``error``, ``bot-check``: stop and say why).

    ``base_options`` should carry the run's cookie and politeness options so
    that the probe sees YouTube exactly as the downloads will.
    """
    options = dict(base_options)
    options.update({"quiet": True, "no_warnings": True, "skip_download": True,
                    "format": FORMAT_VIDEO_MAX, "ignore_no_formats_error": True})
    try:
        with seam.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except seam.DownloadError as exc:
        return classify_failure(str(exc)), _diagnose(str(exc))
    except Exception as exc:  # noqa: BLE001 -- any refusal is worth reporting
        text = f"{type(exc).__name__}: {exc}"
        return classify_failure(text), _diagnose(text)
    formats = (info or {}).get("formats") or []
    if not any(f.get("vcodec") not in (None, "none") for f in formats):
        return "error", ("YouTube offered no video formats for a test item.  The "
                         "usual cause is a stale yt-dlp or a missing JavaScript "
                         "runtime: use 'Update yt-dlp', restart Fox Squirrel, and "
                         "check that node is installed.")
    return None, None


def _diagnose(message: str) -> str:
    """Turn a probe failure into advice the operator can act on."""
    cause = classify_failure(message)
    advice = {
        "bot-check": "YouTube wants proof this is not a bot.  Wait a while, or "
                     "turn on signing in with a browser, then run again.",
        "sign-in": "The test item is age-restricted; it says nothing about the "
                   "rest.  Turn on signing in to fetch such items.",
        "unavailable": "The test item is gone or private; it says nothing about the rest.",
    }.get(cause, "This usually means yt-dlp is out of date.  Use 'Update yt-dlp', "
                 "restart Fox Squirrel, and run again.")
    return f"{advice}  (yt-dlp said: {message.strip()[:300]})"
