"""
launch_fox_squirrel_cli
=======================

Purpose
-------
Run Fox Squirrel without a window, for overnight runs and scripts.  Try
``python launch_fox_squirrel_cli.py --help``.

Design
------
A launcher outside the package, like its desk-window sibling; it passes its
arguments to ``fox_squirrel.command_line_shell.main`` and exits with that
function's status (0 complete, 1 partial, 2 aborted, 3 cancelled, 4 bad usage).

Sources
-------
  * GNU Coding Standards, section 4.7, on exit status and options.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fox_squirrel.command_line_shell import main  # noqa: E402 -- path set just above

if __name__ == "__main__":
    sys.exit(main())
