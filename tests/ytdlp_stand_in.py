"""
ytdlp_stand_in
==============

Purpose
-------
A stand-in for the ``yt_dlp`` package, installed into ``sys.modules`` before
Fox Squirrel is imported, so that the tests can fabricate the playlists and
failures a live host would not reliably furnish -- a playlist reporting 932
entries and yielding 120, a long video whose address expires part-way, an
age-gated item -- and run with no network and no yt-dlp installed.

Design
------
``World`` holds the fabricated universe: playlists (by URL) and, per video, a
script of what each successive download attempt does (``"ok"`` or an error
message).  ``YoutubeDL`` consults it.  A successful download writes a small
file named by the real output template, so that the ledger, the archive and
the folder scan all see genuine files.  Progress hooks are called as yt-dlp
calls them, so cancellation from a hook is exercised for real.

Only ``extractor_seam`` imports yt-dlp, so only the names it uses are provided.

Sources
-------
  * yt-dlp's embedding API, as described in its README.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import types


class DownloadError(Exception):
    """Stand-in for ``yt_dlp.utils.DownloadError``."""


class DownloadCancelled(Exception):
    """Stand-in for ``yt_dlp.utils.DownloadCancelled``."""


def sanitize_filename(text: str) -> str:
    """A simplified ``sanitize_filename``."""
    return re.sub(r'[\\/:*?"<>|]', "_", text).strip()


class World:
    """The fabricated universe the stand-in serves."""

    def __init__(self) -> None:
        self.playlists: dict[str, dict] = {}
        self.scripts: dict[str, list[str]] = {}
        self.downloads: list[str] = []
        self.probes: list[str] = []
        self.lock = threading.Lock()
        self.on_download = None   # optional callback(video_id), e.g. to cancel

    def playlist(self, url: str, ids: list[str], reported: int | None = None,
                 remedial: list[str] | None = None, titles: dict | None = None) -> None:
        """Define a playlist; ``remedial`` is what a skip=webpage pass yields."""
        titles = titles or {}
        make = lambda vids: [{"id": v, "title": titles.get(v, f"Song {v}"),
                              "duration": 200.0, "url": f"https://www.youtube.com/watch?v={v}"}
                             for v in vids]
        self.playlists[url] = {"entries": make(ids),
                               "remedial": make(remedial) if remedial else None,
                               "playlist_count": reported if reported is not None else len(ids)}


WORLD = World()


class YoutubeDL:
    """Stand-in for ``yt_dlp.YoutubeDL``."""

    def __init__(self, options: dict) -> None:
        self.options = options

    def __enter__(self) -> "YoutubeDL":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = False) -> dict:
        if self.options.get("extract_flat"):
            listing = WORLD.playlists.get(url)
            if listing is None:
                raise DownloadError(f"ERROR: [youtube:tab] {url}: playlist does not exist")
            remedial = (self.options.get("extractor_args") or {}).get("youtubetab")
            entries = listing["remedial"] if remedial and listing["remedial"] else listing["entries"]
            return {"entries": list(entries), "playlist_count": listing["playlist_count"]}
        vid = url.rsplit("=", 1)[-1]
        if not download:
            with WORLD.lock:
                WORLD.probes.append(vid)
            return {"id": vid, "formats": [{"vcodec": "vp9"}, {"vcodec": "none"}]}
        with WORLD.lock:
            script = WORLD.scripts.setdefault(vid, [])
            step = script.pop(0) if script else "ok"
        for hook in self.options.get("progress_hooks", []):
            hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})
        if WORLD.on_download:
            WORLD.on_download(vid)
        for hook in self.options.get("progress_hooks", []):
            hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
        if step != "ok":
            raise DownloadError(step)
        template = self.options["outtmpl"]
        ext = self.options.get("merge_output_format", "mp4")
        path = (template.replace("%(title).150B", f"Song {vid}").replace("%(id)s", vid)
                .replace("%(ext)s", ext))
        with open(path, "wb") as handle:
            handle.write(b"x" * 4000)
        for hook in self.options.get("progress_hooks", []):
            hook({"status": "finished"})
        with WORLD.lock:
            WORLD.downloads.append(vid)
        return {"id": vid, "requested_downloads": [{"filepath": path}]}


def install() -> None:
    """Place the stand-in in ``sys.modules`` as ``yt_dlp`` and its parts."""
    package = types.ModuleType("yt_dlp")
    utils = types.ModuleType("yt_dlp.utils")
    version = types.ModuleType("yt_dlp.version")
    utils.DownloadError, utils.DownloadCancelled = DownloadError, DownloadCancelled
    utils.sanitize_filename = sanitize_filename
    version.__version__ = "2026.12.12"
    package.YoutubeDL, package.utils, package.version = YoutubeDL, utils, version
    sys.modules.update({"yt_dlp": package, "yt_dlp.utils": utils, "yt_dlp.version": version})


install()
os.environ.setdefault("FOX_SQUIRREL_TESTING", "1")
