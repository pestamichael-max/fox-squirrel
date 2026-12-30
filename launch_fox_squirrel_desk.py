"""
launch_fox_squirrel_desk
========================

Purpose
-------
Open the Fox Squirrel desk window.  Run this file (in VS Code: open it, then
press the Run button, or type ``python launch_fox_squirrel_desk.py`` in the
terminal from this folder).

Design
------
A launcher outside the package, so that the operator runs a file rather than
remembering ``python -m fox_squirrel.desk_window``.  It puts its own folder on
the import path, so it works from wherever it is started.

Sources
-------
  * Python ``sys.path`` documentation: the script's directory is searched first.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fox_squirrel.desk_window import main  # noqa: E402 -- path set just above

if __name__ == "__main__":
    main()
