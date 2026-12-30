"""
fox_squirrel.playlist_roster
============================

Purpose
-------
Read the roster of playlists a run is to harvest, whether from a file on disk
(the command-line shell and overnight runs) or from the text box of the desk
window (one URL per line, pasted).

Design
------
The format is Magpie 7.0.0's, unchanged, so that a roster written for 7.0.0
serves Fox Squirrel without amendment::

    # Lines beginning with '#' are comments.  Blank lines are ignored.
    Crates     | https://www.youtube.com/playlist?list=PL...
    https://www.youtube.com/playlist?list=PL...     # a bare URL is fine too

A file rather than a panel of fields, because it admits an unbounded number of
entries, is amenable to version control, and can be appended to from a
telephone at midnight.  The desk window accepts exactly the same text,
so that one convention serves both faces of the program.

Malformed lines are reported, never fatal: a roster of twelve playlists with
one typing error should yield eleven harvested playlists and one complaint,
not none.  Complaints follow the GNU form ``file:line: message`` so that an
editor can jump to them.  A URL appearing twice is kept once, at its first
appearance, with a complaint naming the repeat.

Sources
-------
  * GNU Coding Standards, section 4.4, "Formatting Error Messages".
  * ``urllib.parse.urlparse`` (Python standard library) for URL validation;
    the same test v1 through v6 applied to the single URL field.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

#: Separator between an optional label and its URL.
_SEPARATOR = "|"

#: An example roster, written by ``--init`` and shown as the window's hint.
EXAMPLE_ROSTER = """\
# Fox Squirrel playlist roster.
# One playlist per line.  Optionally give it a label, then a bar, then the URL.
# Lines beginning with '#' are comments; blank lines are ignored.
#
# Crates     | https://www.youtube.com/playlist?list=PLxxxxxxxxxxxxxxxx
# https://www.youtube.com/playlist?list=PLyyyyyyyyyyyyyyyy
"""


@dataclass
class Roster:
    """The parsed roster: ``(label, url)`` entries and any complaints."""

    entries: list[tuple[str, str]] = field(default_factory=list)
    complaints: list[str] = field(default_factory=list)


def is_plausible_url(text: str) -> bool:
    """Return True for a syntactically valid http or https URL with a host."""
    try:
        parsed = urlparse(text)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _strip_inline_comment(line: str) -> str:
    """Remove a trailing ``  # comment``.

    Only a ``#`` preceded by whitespace begins a comment, because ``#`` may
    legitimately occur inside a URL as its fragment.
    """
    for index, char in enumerate(line):
        if char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index].rstrip()
    return line.rstrip()


def parse_roster(text: str, origin: str = "roster") -> Roster:
    """Parse roster ``text``; ``origin`` names it in complaints.

    Labels default to ``playlist N`` in order of appearance, so that every
    entry can be named in the report even where the operator gave none.
    """
    roster = Roster()
    seen: dict[str, int] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = _strip_inline_comment(raw.strip())
        if not line:
            continue
        if _SEPARATOR in line:
            label, _, url = line.partition(_SEPARATOR)
            label, url = label.strip(), url.strip()
        else:
            label, url = "", line.strip()
        if not is_plausible_url(url):
            roster.complaints.append(f"{origin}:{number}: not a URL: {url!r}")
            continue
        if url in seen:
            roster.complaints.append(
                f"{origin}:{number}: repeats line {seen[url]}; kept once")
            continue
        seen[url] = number
        roster.entries.append((label or f"playlist {len(roster.entries) + 1}", url))
    return roster


def read_roster_file(path: str) -> Roster:
    """Read and parse the roster file at ``path``.

    A missing or unreadable file yields an empty roster with one complaint,
    never an exception, so that the caller's error path is uniform.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:  # -sig: Notepad's BOM
            text = handle.read()
    except OSError as exc:
        return Roster(complaints=[f"{path}: cannot read roster: {exc.strerror}"])
    return parse_roster(text, origin=path)


def write_example_roster(path: str) -> None:
    """Write the commented example roster to ``path``, never overwriting."""
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(EXAMPLE_ROSTER)
