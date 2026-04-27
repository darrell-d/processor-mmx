"""Filesystem helpers: candidate folder discovery and .lay/.dat pairing."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger(__name__)

LAY_EXT = ".lay"
DAT_EXT = ".dat"

# The agent's Map RPC writes placeholder files whose entire content is the
# file's Pennsieve UUID (see pennsieve-agent/pkg/server/map.go touchFile).
# Real EEG payloads are KB-GB, so a generous small-file + printable-ASCII
# check distinguishes "not yet pulled" from "already pulled" without
# relying on .pennsieve/state.json staying in sync with disk.
_PLACEHOLDER_MAX_SIZE = 256


class LayDatPair(NamedTuple):
    lay: Path
    dat: Path
    stem: str


def find_candidate_folders(root: Path) -> list[Path]:
    """Return top-level subfolders of `root` that contain at least one .lay file.

    Skips dotfiles and any folder named 'derivatives' so we don't offer an
    output folder back as an input.
    """
    if not root.is_dir():
        return []

    candidates: list[Path] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name.lower() == "derivatives":
            continue
        if _folder_contains_lay(entry):
            candidates.append(entry)
    return candidates


def _folder_contains_lay(folder: Path) -> bool:
    try:
        return any(p.is_file() and p.suffix.lower() == LAY_EXT for p in folder.iterdir())
    except OSError as exc:
        log.warning("Could not scan %s: %s", folder, exc)
        return False


def list_lay_and_dat(folder: Path) -> list[Path]:
    """Return every .lay and .dat file (case-insensitive) in `folder`, top-level only."""
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {LAY_EXT, DAT_EXT}
    )


def find_lay_dat_pairs(folder: Path) -> list[LayDatPair]:
    """Return .lay files that have a matching .dat sibling (case-insensitive stem).

    Unmatched .lay or .dat files are logged and skipped — PSCLI /Process
    needs both halves of the pair.
    """
    files_by_stem: dict[str, dict[str, Path]] = {}
    for path in list_lay_and_dat(folder):
        stem_key = path.stem.lower()
        files_by_stem.setdefault(stem_key, {})[path.suffix.lower()] = path

    pairs: list[LayDatPair] = []
    for stem_key in sorted(files_by_stem):
        by_ext = files_by_stem[stem_key]
        lay = by_ext.get(LAY_EXT)
        dat = by_ext.get(DAT_EXT)
        if lay is None:
            log.warning("Skipping %s: .dat has no matching .lay", by_ext.get(DAT_EXT))
            continue
        if dat is None:
            log.warning("Skipping %s: .lay has no matching .dat", lay)
            continue
        pairs.append(LayDatPair(lay=lay, dat=dat, stem=lay.stem))
    return pairs


def snapshot_files(folder: Path) -> set[Path]:
    """Return the set of regular files currently in `folder` (top-level only)."""
    if not folder.is_dir():
        return set()
    return {p for p in folder.iterdir() if p.is_file()}


def is_placeholder(path: Path) -> bool:
    """Return True if `path` is an agent placeholder (still needs pulling).

    Agent placeholders contain a single short line of printable ASCII (the
    file's Pennsieve UUID). A successfully pulled EEG file is binary and
    orders of magnitude larger, so any file over `_PLACEHOLDER_MAX_SIZE`
    or containing non-printable bytes is treated as already-local.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size == 0 or size > _PLACEHOLDER_MAX_SIZE:
        return False
    try:
        content = path.read_bytes().strip()
    except OSError:
        return False
    if not content:
        return False
    return all(32 <= b < 127 for b in content)
