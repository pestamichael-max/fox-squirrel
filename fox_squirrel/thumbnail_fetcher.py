"""
fox_squirrel.thumbnail_fetcher
==============================

Purpose
-------
Procure a small cover picture for each planned item, quickly enough that a
grid of several thousand tiles stays responsive, and without a second network
visit for any picture already seen.

Design
------
**No extraction round trip.**  YouTube serves still frames at an address
derived from the identifier alone, so the fetcher builds the address rather
than asking yt-dlp.  ``mqdefault`` (320x180, 16:9, no letterbox) is chosen over
``hqdefault`` (480x360, letterboxed 4:3): it needs no cropping and is about a
third of the bytes.  Identifiers that are not YouTube-shaped yield no address,
and the grid draws a placeholder.

**Visible first.**  The grid re-submits the identifiers in view on every
scroll, and workers always take the *most recently* submitted request -- a
stack, not a queue -- so what is on screen now is served before what was on
screen a moment ago.  Requests that have scrolled far out of view are dropped
(``retain_only``), so a fast scroll to item 2,500 does not leave 2,499 fetches
queued ahead of the operator's eye.

**Threads and Tk.**  Tk objects may be created only on the thread that owns
the interpreter.  Workers stop at a decoded, resized ``PIL.Image``; the grid
converts it to a ``PhotoImage`` on its own thread.

**Cache.**  Resized thumbnails are kept as JPEG in the per-user cache
directory -- ``%LOCALAPPDATA%\\FoxSquirrel\\thumbs`` on Windows,
``$XDG_CACHE_HOME/fox-squirrel/thumbs`` elsewhere -- never in the destination
folder, which is the operator's video library and ought to hold video.
Nutcracker 7.1.0 used the XDG path everywhere, which on Windows would have
put a ``.cache`` folder in the user's home; corrected here.

**Degradation.**  Without Pillow the fetcher reports itself unavailable and
the grid runs with title-only tiles; curation loses only its pictures.

Sources
-------
  * The YouTube still-frame address ``https://i.ytimg.com/vi/<id>/mqdefault.jpg``
    is a widely relied-upon convention, not a documented API; a 404 means
    "no picture", never an error.
  * XDG Base Directory Specification (``$XDG_CACHE_HOME``, default
    ``~/.cache``); Microsoft "Known folders" (``LocalAppData`` for
    per-user, non-roaming caches).
  * Pillow ``ImageTk`` documentation: ``PhotoImage`` must be built on the Tk thread.
"""

from __future__ import annotations

import io
import os
import queue
import re
import threading
import urllib.error
import urllib.request
from typing import Callable, Iterable

from . import APP_NAME, APP_VERSION

try:
    from PIL import Image
    PILLOW_AVAILABLE = True
except ImportError:  # pragma: no cover - only where Pillow is absent
    Image = None  # type: ignore[assignment]
    PILLOW_AVAILABLE = False

_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")

#: Seconds to wait for one picture before giving it up as absent.
FETCH_TIMEOUT_S = 8.0

#: Upper bound on bytes read for one picture; mqdefault is 10-25 KiB.
MAX_THUMB_BYTES = 2 * 1024 * 1024

Fetcher = Callable[[str], "bytes | None"]


def thumbnail_url(video_id: str) -> str | None:
    """The 320x180 still for a YouTube identifier, else None."""
    return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg" if _YOUTUBE_ID.match(video_id) else None


def cache_dir() -> str:
    """Return, creating it if absent, the per-user thumbnail cache directory."""
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        path = os.path.join(os.environ["LOCALAPPDATA"], "FoxSquirrel", "thumbs")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        path = os.path.join(base, "fox-squirrel", "thumbs")
    os.makedirs(path, exist_ok=True)
    return path


def http_fetch(url: str) -> bytes | None:
    """Fetch ``url``; return its body, or None on any failure (a missing
    picture is a cosmetic loss and nothing about it belongs in the log)."""
    request = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_S) as response:
            body = response.read(MAX_THUMB_BYTES + 1)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return None if len(body) > MAX_THUMB_BYTES else body


class ThumbnailFetcher:
    """Background procurement of resized pictures.

    From the Tk thread: ``request(ids)`` with what is now visible, and poll
    ``results`` for ``(video_id, PIL.Image | None)``.  None means "none to be
    had"; the tile keeps its placeholder.
    """

    def __init__(self, size: tuple[int, int], workers: int = 6,
                 fetch: Fetcher = http_fetch, cache: str | None = None) -> None:
        self.size = size
        self.available = PILLOW_AVAILABLE
        self.results: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._fetch = fetch
        self._cache = cache
        self._stack: list[str] = []
        self._delivered: set[str] = set()     # fetched, or being fetched now
        self._cond = threading.Condition()
        self._stopped = False
        if self.available:
            for n in range(max(1, workers)):
                threading.Thread(target=self._work, name=f"thumb-{n}", daemon=True).start()

    # -- Tk-thread interface ----------------------------------------------

    def request(self, video_ids: list[str]) -> None:
        """Ask for ``video_ids`` ahead of anything asked earlier; pushed in
        reverse so the first visible tile is the first taken."""
        if not self.available:
            return
        with self._cond:
            for vid in reversed(video_ids):
                if vid in self._delivered:
                    continue
                if vid in self._stack:
                    self._stack.remove(vid)
                self._stack.append(vid)
            self._cond.notify_all()

    def retain_only(self, wanted: Iterable[str]) -> None:
        """Drop pending requests not in ``wanted`` (they scrolled away)."""
        keep = set(wanted)
        with self._cond:
            self._stack = [v for v in self._stack if v in keep]

    def forget(self, video_id: str) -> None:
        """Allow ``video_id`` to be requested again (its image was evicted)."""
        with self._cond:
            self._delivered.discard(video_id)

    def stop(self) -> None:
        """Release the workers; pending requests are abandoned."""
        with self._cond:
            self._stopped = True
            self._stack.clear()
            self._cond.notify_all()

    # -- worker side ---------------------------------------------------------

    def _work(self) -> None:
        while True:
            with self._cond:
                while not self._stack and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                vid = self._stack.pop()
                self._delivered.add(vid)
            image = self._procure(vid)
            if not self._stopped:
                self.results.put((vid, image))

    def _cache_path(self, video_id: str) -> str:
        """Keyed on identifier and size together, so a change of tile size
        never serves a mis-sized picture."""
        w, h = self.size
        return os.path.join(self._cache or cache_dir(), f"{video_id}-{w}x{h}.jpg")

    def _procure(self, video_id: str) -> object:
        """A resized image for ``video_id`` from the cache or the network."""
        path = self._cache_path(video_id)
        try:
            if os.path.isfile(path):
                with Image.open(path) as cached:
                    return cached.convert("RGB")
        except OSError:
            pass  # a corrupt cache entry is simply refetched
        url = thumbnail_url(video_id)
        body = self._fetch(url) if url else None
        if not body:
            return None
        try:
            with Image.open(io.BytesIO(body)) as raw:
                image = raw.convert("RGB")
        except OSError:
            return None
        image = image.resize(self.size, Image.LANCZOS)   # already 16:9; no crop
        try:
            temporary = f"{path}.{threading.get_ident()}.tmp"
            image.save(temporary, "JPEG", quality=85)
            os.replace(temporary, path)
        except OSError:
            pass  # an unwritable cache costs only a refetch next time
        return image
