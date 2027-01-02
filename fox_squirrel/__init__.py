"""
fox_squirrel
============

Purpose
-------
Fox Squirrel (GH-FOXSQUIRREL-001): a harvester of YouTube playlists into a
single folder of video files at the highest quality the source affords, with a
curation phase in which the operator surveys every candidate as a thumbnail and
strikes out what is not wanted before a single byte is fetched.

The name is the animal's.  The eastern fox squirrel is a scatter-hoarder: it
buries each nut in its own cache across a wide territory, remembers where, and
recovers what it chose to keep.  The program gathers from many playlists into
one store, and keeps the memory of what it has gathered and what it declined.

Lineage
-------
Fox Squirrel is the confluence of two lines of descent that had diverged, and
succeeds all of them.  Each predecessor keeps its own name, for the record, and
is deprecated:

  * Playlist Downloader (13 June 2026) and Club Ripper v2 to v6 (June to July
    2026) -- a single-file Tkinter tool, proven in use on
    Windows, whose v6 contributed the maximum-quality video recipe, the
    enumeration completeness gate, the environment preflight, and the
    classified end-of-run report.
  * Magpie 7.0.0 (30 July 2026) and Nutcracker 7.1.0 (25 September 2026) --
    a modular package contributing many playlists into one folder, a SQLite
    ledger as the authority on prior work, a disk-capacity preflight, a
    bounded worker pool, a report-only acoustic duplicate survey, and the
    thumbnail curation grid.  Neither had been run on the operator's machine,
    and the curation modules had never been wired in.

Every module name in this package is distinctive to its office, in keeping
with the house rule of 29 December 2026 that no G&H file bear a generic name.
The one exception is this file, whose name Python itself prescribes.

Sources
-------
  * Python Language Reference, section 5.2.1 ("Regular packages"): a directory
    becomes an importable package by the presence of ``__init__.py``.
  * Steele, M. A., and Koprowski, J. L., *North American Tree Squirrels*
    (Smithsonian, 2001): scatter-hoarding and cache recovery in *Sciurus niger*.
"""

#: Human-facing name, used in window titles and report headers.
APP_NAME = "Fox Squirrel"

#: Version of this release, in the G&H form Release.new.Patch (chosen on
#: 30 December 2026).  New functionality, sub-releases and emergency patches
#: raise the middle number; fixes for breakage raise the last; the two count
#: independently and never reset each other.  See the design spec, section 5.
#: 1.5.2 (2 January 2027): one breakage fix and five new features over 1.0.1,
#: numbered by the operator's choice for that release, the middle number
#: raised once per feature.
APP_VERSION = "1.5.2"

#: The G&H project identifier.
PROJECT_ID = "GH-FOXSQUIRREL-001"

#: Prefix of every file the program keeps in a destination folder.
FILE_PREFIX = "foxsquirrel"
