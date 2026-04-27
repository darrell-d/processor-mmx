from pathlib import Path

import pytest

from processor_mmx.folder_utils import (
    find_candidate_folders,
    find_lay_dat_pairs,
    is_placeholder,
    list_lay_and_dat,
    snapshot_files,
)


def _touch(p: Path, body: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)
    return p


def test_find_candidate_folders_returns_only_folders_with_lay(tmp_path: Path):
    _touch(tmp_path / "folder_a" / "x.lay")
    _touch(tmp_path / "folder_a" / "x.dat")
    _touch(tmp_path / "folder_b" / "notes.txt")
    _touch(tmp_path / "folder_c" / "y.LAY")  # case-insensitive match

    folders = find_candidate_folders(tmp_path)
    names = [f.name for f in folders]
    assert names == ["folder_a", "folder_c"]


def test_find_candidate_folders_skips_derivatives_and_dotdirs(tmp_path: Path):
    _touch(tmp_path / "derivatives" / "leftover.lay")
    _touch(tmp_path / ".pennsieve" / "state.lay")
    _touch(tmp_path / "real" / "a.lay")

    folders = find_candidate_folders(tmp_path)
    assert [f.name for f in folders] == ["real"]


def test_find_candidate_folders_empty_for_missing_root(tmp_path: Path):
    assert find_candidate_folders(tmp_path / "nope") == []


def test_list_lay_and_dat_is_case_insensitive(tmp_path: Path):
    _touch(tmp_path / "A.LAY")
    _touch(tmp_path / "A.DAT")
    _touch(tmp_path / "notes.csv")
    _touch(tmp_path / "skip.txt")

    paths = list_lay_and_dat(tmp_path)
    assert {p.name for p in paths} == {"A.LAY", "A.DAT"}


def test_find_lay_dat_pairs_matches_on_stem(tmp_path: Path):
    _touch(tmp_path / "a.lay")
    _touch(tmp_path / "a.dat")
    _touch(tmp_path / "b.Lay")
    _touch(tmp_path / "b.DAT")

    pairs = find_lay_dat_pairs(tmp_path)
    stems = sorted(p.stem.lower() for p in pairs)
    assert stems == ["a", "b"]


def test_find_lay_dat_pairs_skips_unmatched(tmp_path: Path):
    _touch(tmp_path / "a.lay")  # no .dat
    _touch(tmp_path / "orphan.dat")  # no .lay
    _touch(tmp_path / "good.lay")
    _touch(tmp_path / "good.dat")

    pairs = find_lay_dat_pairs(tmp_path)
    assert len(pairs) == 1
    assert pairs[0].stem.lower() == "good"


def test_snapshot_files_returns_only_files(tmp_path: Path):
    _touch(tmp_path / "a.lay")
    (tmp_path / "subfolder").mkdir()
    snap = snapshot_files(tmp_path)
    assert snap == {tmp_path / "a.lay"}


def test_is_placeholder_detects_uuid_line(tmp_path: Path):
    p = tmp_path / "a.lay"
    p.write_text("a117338b-3bb0-45f8-bee0-536a4ac8276c")
    assert is_placeholder(p)


def test_is_placeholder_false_for_large_file(tmp_path: Path):
    p = tmp_path / "a.dat"
    p.write_bytes(b"X" * 1024)  # any payload over the threshold
    assert not is_placeholder(p)


def test_is_placeholder_false_for_binary_small_file(tmp_path: Path):
    p = tmp_path / "a.dat"
    # small but with non-printable bytes — a partially-pulled binary file
    p.write_bytes(b"\x00\x01\x02\x03\x04")
    assert not is_placeholder(p)


def test_is_placeholder_false_for_empty_file(tmp_path: Path):
    p = tmp_path / "a.lay"
    p.write_bytes(b"")
    assert not is_placeholder(p)


def test_is_placeholder_false_for_missing_file(tmp_path: Path):
    assert not is_placeholder(tmp_path / "nope.lay")
