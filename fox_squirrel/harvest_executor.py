"""
fox_squirrel.harvest_executor
=============================

Purpose
-------
Phase 3 of a run: fetch every item of the curated plan, at the highest quality
the settings and the machine allow, isolating each failure so that one bad item
never stops the rest, and classifying every failure so that the report can say
what to do about it.

Design
------
**A bounded pool, one ``YoutubeDL`` per attempt.**  ``workers`` threads (two by
default) each take items from the plan.  Every *attempt* constructs a fresh
``YoutubeDL``: the class holds mutable per-download state and is unsuited to
sharing, and a fresh instance re-extracts the item, which is precisely what
rescues a long video whose stream address expired part-way (below).  The
interpreter lock is immaterial: the work waits on the network, and ffmpeg runs
as a subprocess.

**The format recipe is v6's**, proven in use:
``bestvideo*+bestaudio/best`` merged into the chosen container when ffmpeg is
present; ``best[ext=mp4]/best`` (about 720p) when it is not; audio extraction
only in the explicit, non-default audio mode.  Metadata is embedded when ffmpeg
allows.  Files are named ``Title [id].ext`` with the title cut at 150 bytes.

**Failure is stratified.**  yt-dlp's own retries come first (``retries``,
``fragment_retries``).  Above them, each item has ``per_item_attempts`` whole
attempts, and between attempts the cause decides the course:

  ``unavailable``  terminal at once; filed so no later run tries it again.
  ``sign-in``      retried only if cookies are configured, since without them
                   a retry is certain to fail the same way.
  ``bot-check``    a pause of ``_BOT_CHECK_BACKOFF_S`` before the next attempt.
  ``expired``      the long-video case recorded on 13 December 2026: an HTTP
                   403 part-way through a transfer, because the address
                   YouTube issued has timed out.  The next attempt, with a
                   fresh ``YoutubeDL``, extracts a fresh address and resumes
                   the ``.part`` file (``continuedl``), so the hour already
                   fetched is not fetched again.  ``http_chunk_size`` keeps each
                   request short, which makes the expiry less likely at all.
  ``error``        retried after a short pause.

**Cancellation is consulted inside the progress hook**, where raising
``DownloadCancelled`` stops a transfer mid-file; yt-dlp treats that as a
control instruction, not a fault.  A run of hour-long sets that could be
cancelled only between items would ignore the operator for an hour.

**No archive file in the workers.**  Several ``YoutubeDL`` instances appending
to one text file at once is a race no standard obliges us to win.  The ledger
is the authority; the archive file is regenerated once, at the close of the
run, by the runner.

Sources
-------
  * yt-dlp README, "Format Selection" (``bestvideo*+bestaudio/best``;
    ``merge_output_format``), "Post-Processing Options" (``FFmpegMetadata``,
    ``FFmpegExtractAudio``), ``--http-chunk-size``, ``--continue``.
  * yt-dlp ``DownloadCancelled``: raising it in a progress hook aborts the
    download (yt_dlp/utils, ``DownloadCancelled`` docstring).
  * Club Ripper v6 ``download_track`` (12 July 2026), from which the option
    set is carried over.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from . import extractor_seam as seam
from .completeness_gate import TERMINAL_CAUSES, classify_failure
from .harvest_planner import PlannedItem
from .harvest_settings import (FORMAT_AUDIO, FORMAT_VIDEO_MAX, FORMAT_VIDEO_SINGLE,
                               OUTPUT_TEMPLATE, HarvestSettings)

Log = Callable[[str], None]

#: Pause after a bot check before the next attempt at that item.
_BOT_CHECK_BACKOFF_S = 30.0

#: Pause after any other non-terminal failure.
_RETRY_PAUSE_S = 5.0

#: Minimum interval between status-line updates from one worker.
_STATUS_INTERVAL_S = 0.25


@dataclass
class ItemOutcome:
    """How one item ended."""

    item: PlannedItem
    ok: bool
    cause: str | None = None          # a completeness_gate cause, when not ok
    message: str = ""
    filepath: str | None = None
    size: int | None = None
    attempts: int = 0
    cancelled: bool = False


def build_item_options(settings: HarvestSettings, effective_mode: str,
                       cookie_opts: dict) -> dict:
    """The yt-dlp options shared by every attempt at every item."""
    options: dict = {
        "outtmpl": os.path.join(settings.destination, OUTPUT_TEMPLATE),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "ignoreerrors": False,                 # failures are caught explicitly
        "overwrites": False,
        "continuedl": True,                    # resume .part files
        "retries": settings.network_retries,
        "fragment_retries": settings.fragment_retries,
        "socket_timeout": settings.socket_timeout,
        "concurrent_fragment_downloads": settings.concurrent_fragments,
        "http_chunk_size": settings.http_chunk_size,
        "sleep_interval_requests": settings.sleep_interval_requests,
        "windowsfilenames": True,              # safe names on every platform
    }
    if settings.temp_dir:
        options["paths"] = {"home": settings.destination, "temp": settings.temp_dir}
    if settings.sleep_between_items:
        low, high = settings.sleep_between_items
        options["sleep_interval"], options["max_sleep_interval"] = low, high
    if settings.rate_limit:
        options["ratelimit"] = settings.rate_limit
    options.update(cookie_opts)

    if effective_mode == "audio-mp3":
        options["format"] = FORMAT_AUDIO
        options["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                      "preferredcodec": settings.audio_codec,
                                      "preferredquality": "0"}]
    elif effective_mode == "video-max":
        options["format"] = FORMAT_VIDEO_MAX
        options["merge_output_format"] = settings.video_container
        if settings.embed_metadata:
            options["postprocessors"] = [{"key": "FFmpegMetadata"}]
    else:  # video-single: no ffmpeg, so no merge and no metadata
        options["format"] = FORMAT_VIDEO_SINGLE
    return options


def _final_path(info: dict | None) -> str | None:
    """The finished file's path from an ``extract_info(download=True)`` result."""
    if not info:
        return None
    for download in info.get("requested_downloads") or []:
        path = download.get("filepath") or download.get("_filename")
        if path:
            return path
    return info.get("filepath") or info.get("_filename")


class HarvestExecutor:
    """Fetches a plan's items on a bounded pool of worker threads.

    ``on_outcome`` is called once per item, from a worker thread, as soon as
    that item has ended; ``status`` receives throttled live progress lines.
    """

    def __init__(self, settings: HarvestSettings, effective_mode: str,
                 cookie_opts: dict, log: Log, status: Log,
                 on_outcome: Callable[[ItemOutcome], None],
                 cancel_flag: threading.Event,
                 sleeper: Callable[[float], None] = time.sleep) -> None:
        self.settings = settings
        self.options = build_item_options(settings, effective_mode, cookie_opts)
        self.have_cookies = bool(cookie_opts)
        self.log = log
        self.status = status
        self.on_outcome = on_outcome
        self.cancel_flag = cancel_flag
        self.sleep = sleeper
        self._counter_lock = threading.Lock()
        self._started = 0
        self._total = 0

    # -- the pool ----------------------------------------------------------

    def run(self, items: list[PlannedItem]) -> list[ItemOutcome]:
        """Fetch ``items``; return every outcome, in completion order."""
        self._total = len(items)
        outcomes: list[ItemOutcome] = []
        lock = threading.Lock()

        def work(item: PlannedItem) -> None:
            if self.cancel_flag.is_set():
                outcome = ItemOutcome(item, ok=False, cancelled=True, message="cancelled")
            else:
                outcome = self.fetch(item)
            with lock:
                outcomes.append(outcome)
            if not outcome.cancelled:
                self.on_outcome(outcome)

        with ThreadPoolExecutor(max_workers=max(1, self.settings.workers),
                                thread_name_prefix="harvest") as pool:
            futures = [pool.submit(work, item) for item in items]
            for future in futures:
                future.result()  # re-raise any bug in work() rather than hide it
        return outcomes

    # -- one item ------------------------------------------------------------

    def _ordinal(self) -> int:
        with self._counter_lock:
            self._started += 1
            return self._started

    def _hook(self, ordinal: int, title: str) -> Callable[[dict], None]:
        """A progress hook bound to one item: cancel check, throttled status."""
        last = [0.0]

        def hook(d: dict) -> None:
            if self.cancel_flag.is_set():
                raise seam.DownloadCancelled("cancelled by operator")
            state = d.get("status")
            now = time.monotonic()
            if state == "downloading" and now - last[0] >= _STATUS_INTERVAL_S:
                last[0] = now
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                done = d.get("downloaded_bytes") or 0
                share = f"{done / total * 100:4.1f}%" if total else f"{done // 1048576} MiB"
                self.status(f"[{ordinal}/{self._total}] {share}  {title}")
            elif state == "finished":
                self.status(f"[{ordinal}/{self._total}] merging...  {title}")
        return hook

    def fetch(self, item: PlannedItem) -> ItemOutcome:
        """Fetch one item with stratified retries; never raises."""
        ordinal = self._ordinal()
        title = item.title or item.video_id
        outcome = ItemOutcome(item, ok=False)
        for attempt in range(1, self.settings.per_item_attempts + 1):
            outcome.attempts = attempt
            options = dict(self.options)
            options["progress_hooks"] = [self._hook(ordinal, title)]
            try:
                with seam.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(item.url, download=True)
                path = _final_path(info)
                outcome.ok, outcome.filepath = True, path
                outcome.size = os.path.getsize(path) if path and os.path.isfile(path) else None
                outcome.cause, outcome.message = None, ""
                self.log(f"[{ordinal}/{self._total}] done: {title}")
                return outcome
            except seam.DownloadCancelled:
                outcome.cancelled, outcome.message = True, "cancelled"
                return outcome
            except seam.DownloadError as exc:
                outcome.message = str(exc)
            except Exception as exc:  # noqa: BLE001 -- isolate every failure
                outcome.message = f"{type(exc).__name__}: {exc}"
            if self.cancel_flag.is_set():
                outcome.cancelled = True
                return outcome
            outcome.cause = classify_failure(outcome.message)
            self.log(f"[{ordinal}/{self._total}] attempt {attempt} failed "
                     f"({outcome.cause}): {title}")
            if outcome.cause in TERMINAL_CAUSES:
                break
            if outcome.cause == "sign-in" and not self.have_cookies:
                break
            if attempt < self.settings.per_item_attempts:
                self.sleep(_BOT_CHECK_BACKOFF_S if outcome.cause == "bot-check"
                           else _RETRY_PAUSE_S)
        self.log(f"[{ordinal}/{self._total}] FAILED ({outcome.cause}): {title}")
        return outcome
