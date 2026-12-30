"""
fox_squirrel.extractor_seam
===========================

Purpose
-------
The one module that imports yt-dlp.  Every other module reaches the extractor
through the names re-exported here, so that the dependency the whole program
rests upon, and does not control, is confined to a single seam.

Design
------
On 13 December 2026, after a stale yt-dlp failed 41 of 41 downloads, three
remedies were weighed: an update preflight, an adapter seam with a pinned
fallback version, and a fork.  The fork was rejected outright.  This module is
the *seam* half of the second remedy, which costs nothing and is built now:
should the operator later choose a pinned fallback, or a different engine
altogether, the change is confined to this file.  The *pinned fallback* half
requires a second installation of yt-dlp and a decision about where it lives;
it is deliberately not built until the operator has made that decision.

The seam also makes the program testable without a network: the tests replace
``YoutubeDL`` here with a stub, and nothing else need know.

If yt-dlp is absent, importing this module raises ``SystemExit`` with the exact
installation command, rather than a bare ``ModuleNotFoundError``, because the
commonest cause on a Windows machine with two Pythons is that yt-dlp was
installed into the other one (as happened on 12 July 2026, 3.13 against 3.14).

Sources
-------
  * yt-dlp README, "Embedding yt-dlp": ``yt_dlp.YoutubeDL`` with an options
    dictionary; ``extract_info(url, download=False)``; ``download([url])``.
  * ``yt_dlp.utils.DownloadError``, ``DownloadCancelled`` (a control exception
    which, raised inside a progress hook, stops the transfer mid-file), and
    ``sanitize_filename``.
"""

from __future__ import annotations

import re
import sys

try:
    import yt_dlp  # noqa: F401  -- the dependency this seam exists to confine
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadCancelled, DownloadError, sanitize_filename
except ImportError:  # pragma: no cover - exercised only where yt-dlp is absent
    raise SystemExit(
        "fox-squirrel: yt-dlp is not installed for this Python "
        f"({sys.executable}).\n"
        'Install it with:  "' + sys.executable + '" -m pip install -U "yt-dlp[default]"'
    )

__all__ = [
    "YoutubeDL", "DownloadCancelled", "DownloadError", "sanitize_filename",
    "engine_version", "engine_version_date",
]


def engine_version() -> str:
    """Return the installed yt-dlp version string, or ``"unknown"``."""
    return getattr(getattr(yt_dlp, "version", None), "__version__", None) or "unknown"


def engine_version_date(version: str | None = None) -> tuple[int, int, int] | None:
    """Parse a yt-dlp version (``2026.12.12``, nightly ``2026.12.11.235628``)
    into a comparable ``(year, month, day)`` tuple, or None if it leads with
    no date."""
    match = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", version or engine_version())
    if not match:
        return None
    return tuple(int(g) for g in match.groups())  # type: ignore[return-value]
