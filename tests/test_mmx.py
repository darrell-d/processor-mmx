from pathlib import Path
from unittest.mock import patch

import pytest

from processor_mmx.mmx import (
    PSCLINotFoundError,
    build_process_command,
    run_process,
    verify_pscli,
)


def test_build_process_command_includes_required_flags(tmp_path: Path):
    lay = tmp_path / "sample.lay"
    cmd = build_process_command("pscli.exe", lay, mmx_path=None, file_type="PersystLayout")
    assert cmd[0] == "pscli.exe"
    assert f"/SourceFile={lay}" in cmd
    assert "/FileType=PersystLayout" in cmd
    assert "/Process" in cmd
    assert not any(token.startswith("/MMX=") for token in cmd)


def test_build_process_command_adds_mmx_when_provided(tmp_path: Path):
    lay = tmp_path / "sample.lay"
    mmx = r"C:\mmx\x.MMX"
    cmd = build_process_command("pscli.exe", lay, mmx_path=mmx)
    assert f"/MMX={mmx}" in cmd


def test_verify_pscli_raises_when_missing(tmp_path: Path):
    missing = tmp_path / "nope.exe"
    with pytest.raises(PSCLINotFoundError):
        verify_pscli(str(missing))


def test_verify_pscli_passes_when_present(tmp_path: Path):
    exe = tmp_path / "PSCLI.exe"
    exe.write_text("")
    verify_pscli(str(exe))  # must not raise


def test_run_process_drops_mmx_when_file_missing(tmp_path: Path, caplog):
    exe = tmp_path / "PSCLI.exe"
    exe.write_text("")
    lay = tmp_path / "sample.lay"
    lay.write_text("")

    captured_cmd: list[str] = []

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, capture_output, text):
        captured_cmd[:] = cmd
        return FakeCompleted()

    with caplog.at_level("WARNING"), patch("processor_mmx.mmx.subprocess.run", side_effect=fake_run):
        result = run_process(str(exe), lay, mmx_path=str(tmp_path / "missing.MMX"))

    assert result.success
    assert not any(token.startswith("/MMX=") for token in captured_cmd)
    assert any("MMX file" in record.message for record in caplog.records)
