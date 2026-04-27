"""Tests for the in-derivatives PSCLI staging logic."""

from pathlib import Path
from unittest.mock import patch

import pytest

from processor_mmx.folder_utils import LayDatPair
from processor_mmx.mmx import MMXResult
from processor_mmx.workflow import _link_or_copy, _run_pscli_in_derivatives, _walk_files


def _touch(p: Path, body: bytes = b"") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    return p


def test_link_or_copy_creates_dst(tmp_path: Path):
    src = _touch(tmp_path / "src.bin", b"hello")
    dst = tmp_path / "dst.bin"
    _link_or_copy(src, dst)
    assert dst.read_bytes() == b"hello"


def test_link_or_copy_is_idempotent(tmp_path: Path):
    src = _touch(tmp_path / "src.bin", b"hello")
    dst = _touch(tmp_path / "dst.bin", b"existing-different-content")
    _link_or_copy(src, dst)  # must not raise
    # Existing dst is left alone.
    assert dst.read_bytes() == b"existing-different-content"


def test_walk_files_recurses(tmp_path: Path):
    _touch(tmp_path / "a.mg2", b"x")
    _touch(tmp_path / "sub" / "b.af1", b"y")
    _touch(tmp_path / "sub" / "deep" / "c.sd4", b"z")
    (tmp_path / "empty_dir").mkdir()

    found = sorted(p.name for p in _walk_files(tmp_path))
    assert found == ["a.mg2", "b.af1", "c.sd4"]


def test_run_pscli_in_derivatives_stages_then_cleans_up(tmp_path: Path):
    folder = tmp_path / "src"
    folder.mkdir()
    lay = _touch(folder / "x.lay", b"LAY-CONTENT")
    dat = _touch(folder / "x.dat", b"DAT-CONTENT" * 100)
    pair = LayDatPair(lay=lay, dat=dat, stem="x")

    derivatives = tmp_path / "src" / "derivatives"
    derivatives.mkdir()

    captured: dict = {}

    def fake_run_process(pscli_exe, lay_path, mmx_path, file_type):
        # PSCLI was invoked on the staged .lay (inside derivatives/).
        captured["lay_path"] = lay_path
        captured["staged_existed"] = (lay_path.exists(), (lay_path.parent / "x.dat").exists())
        # Simulate PSCLI emitting an output file alongside the .lay.
        (lay_path.parent / "x.mg2").write_bytes(b"PSCLI-OUTPUT")
        # And a working subdirectory, like the real PSCLI does.
        (lay_path.parent / "x.Persyst").mkdir(exist_ok=True)
        (lay_path.parent / "x.Persyst" / "scratch.bin").write_bytes(b"SCRATCH")
        return MMXResult(lay_path=lay_path, returncode=0, stdout="", stderr="")

    cfg = type(
        "C",
        (),
        {"pscli_exe": "pscli.exe", "mmx_path": None, "file_type": "PersystLayout"},
    )()

    with patch("processor_mmx.workflow.run_process", side_effect=fake_run_process):
        result = _run_pscli_in_derivatives(cfg, pair, derivatives)

    # The fake PSCLI saw both staged inputs in derivatives/.
    assert captured["lay_path"] == derivatives / "x.lay"
    assert captured["staged_existed"] == (True, True)

    # Inputs were cleaned up; outputs remain.
    assert not (derivatives / "x.lay").exists()
    assert not (derivatives / "x.dat").exists()
    assert (derivatives / "x.mg2").read_bytes() == b"PSCLI-OUTPUT"
    assert (derivatives / "x.Persyst" / "scratch.bin").read_bytes() == b"SCRATCH"

    # Source folder is untouched.
    assert lay.read_bytes() == b"LAY-CONTENT"
    assert dat.exists()
    assert not (folder / "x.mg2").exists()
    assert not (folder / "x.Persyst").exists()

    assert result.success


def test_run_pscli_in_derivatives_cleans_up_on_failure(tmp_path: Path):
    folder = tmp_path / "src"
    folder.mkdir()
    lay = _touch(folder / "x.lay", b"L")
    dat = _touch(folder / "x.dat", b"D")
    pair = LayDatPair(lay=lay, dat=dat, stem="x")

    derivatives = tmp_path / "src" / "derivatives"
    derivatives.mkdir()

    def fake_run_process(pscli_exe, lay_path, mmx_path, file_type):
        # Simulate PSCLI partially writing an output then failing.
        (lay_path.parent / "x.mg2.partial").write_bytes(b"OOPS")
        return MMXResult(lay_path=lay_path, returncode=3221225477, stdout="", stderr="")

    cfg = type(
        "C",
        (),
        {"pscli_exe": "pscli.exe", "mmx_path": None, "file_type": "PersystLayout"},
    )()

    with patch("processor_mmx.workflow.run_process", side_effect=fake_run_process):
        result = _run_pscli_in_derivatives(cfg, pair, derivatives)

    assert not result.success
    # Even on failure, the staged inputs must be cleaned up.
    assert not (derivatives / "x.lay").exists()
    assert not (derivatives / "x.dat").exists()
    # Partial output remains in derivatives so the user can inspect it.
    assert (derivatives / "x.mg2.partial").read_bytes() == b"OOPS"
