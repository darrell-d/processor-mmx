from pathlib import Path

from processor_mmx.workflow import _move_files_into


def _touch(p: Path, body: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)
    return p


def test_move_files_into_relocates_each_file(tmp_path: Path):
    src_a = _touch(tmp_path / "a.MG2.AF1", "trend-a")
    src_b = _touch(tmp_path / "b.SD4", "trend-b")
    dest = tmp_path / "derivatives"
    dest.mkdir()

    moved = _move_files_into([src_a, src_b], dest)

    assert {p.name for p in moved} == {"a.MG2.AF1", "b.SD4"}
    assert (dest / "a.MG2.AF1").read_text() == "trend-a"
    assert not src_a.exists()
    assert not src_b.exists()
