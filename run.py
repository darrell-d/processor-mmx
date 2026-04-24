"""Thin wrapper so users can launch the tool with `python run.py`.

Equivalent to `python -m processor_mmx` — provided for Windows users who
prefer double-clicking a .py file or running it from a shortcut.
"""

import sys

from processor_mmx.cli import main

if __name__ == "__main__":
    sys.exit(main())
