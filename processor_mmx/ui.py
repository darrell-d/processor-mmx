"""Minimal terminal UI helpers.

Kept to stdlib so the tool runs under Windows `cmd` with zero extra deps.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional, Sequence


def pick_folder(folders: Sequence[Path], preselected: Optional[str] = None) -> Optional[Path]:
    """Return the folder selected by the user, or None if they cancelled.

    If `preselected` matches a folder name (case-insensitive), skip the
    interactive menu — useful for scripted invocations.
    """
    if not folders:
        return None

    if preselected:
        match = _match_by_name(folders, preselected)
        if match is not None:
            print(f"Selected folder: {match.name}")
            return match
        print(f"Folder {preselected!r} not found in mapped workspace.")
        return None

    print()
    print("Available folders:")
    for idx, folder in enumerate(folders, start=1):
        print(f"  [{idx}] {folder.name}")
    print("  [q] Quit")
    print()

    while True:
        raw = input(f"Select folder [1-{len(folders)}]: ").strip().lower()
        if raw in {"q", "quit", "exit"}:
            return None
        try:
            idx = int(raw)
        except ValueError:
            print("Please enter a number or 'q'.")
            continue
        if 1 <= idx <= len(folders):
            return folders[idx - 1]
        print(f"Out of range. Pick 1-{len(folders)} or 'q'.")


def confirm(prompt: str, default_yes: bool = False) -> bool:
    """Prompt y/n; return True/False."""
    suffix = " [Y/n]: " if default_yes else " [y/N]: "
    while True:
        raw = input(prompt + suffix).strip().lower()
        if raw == "":
            return default_yes
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please answer y or n.")


def _match_by_name(folders: Sequence[Path], name: str) -> Optional[Path]:
    target = name.strip().lower()
    for folder in folders:
        if folder.name.lower() == target:
            return folder
    return None


def print_header(text: str) -> None:
    """Print a visually-distinct section header to stdout."""
    bar = "=" * max(len(text), 40)
    print()
    print(bar)
    print(text)
    print(bar)
    sys.stdout.flush()
