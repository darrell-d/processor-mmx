"""Subprocess wrapper for Persyst PSCLI /Process."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)


class PSCLINotFoundError(FileNotFoundError):
    pass


@dataclass
class MMXResult:
    lay_path: Path
    returncode: int
    stdout: str
    stderr: str

    @property
    def success(self) -> bool:
        return self.returncode == 0


def verify_pscli(pscli_exe: str) -> None:
    if not Path(pscli_exe).is_file():
        raise PSCLINotFoundError(
            f"PSCLI executable not found at {pscli_exe!r}. "
            "Install Persyst Insight or update --pscli-dir / config."
        )


def build_process_command(
    pscli_exe: str,
    lay_path: Path,
    mmx_path: Optional[str] = None,
    file_type: str = "PersystLayout",
) -> list[str]:
    """Build the PSCLI command list for a /Process invocation."""
    cmd = [
        pscli_exe,
        f"/SourceFile={lay_path}",
        f"/FileType={file_type}",
        "/Process",
    ]
    if mmx_path:
        cmd.append(f"/MMX={mmx_path}")
    return cmd


def run_process(
    pscli_exe: str,
    lay_path: Path,
    mmx_path: Optional[str] = None,
    file_type: str = "PersystLayout",
) -> MMXResult:
    """Run PSCLI /Process on a single .lay file.

    If `mmx_path` is set but the file doesn't exist, warn and fall back to
    PSCLI's own default (the MMX last used in the Persyst GUI).
    """
    effective_mmx: Optional[str] = mmx_path
    if effective_mmx and not Path(effective_mmx).is_file():
        log.warning(
            "MMX file %r not found; using PSCLI's own default instead.", effective_mmx
        )
        effective_mmx = None

    cmd = build_process_command(pscli_exe, lay_path, effective_mmx, file_type)
    log.info("Running PSCLI: %s", _quote_for_log(cmd))

    completed = subprocess.run(cmd, capture_output=True, text=True)
    result = MMXResult(
        lay_path=lay_path,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
    # Always record full stdio in the log file — failures often have no
    # stderr (e.g., Windows access violations exit 0xC0000005), so we want
    # everything PSCLI wrote captured for after-the-fact debugging.
    log.info("PSCLI exit=%d for %s", result.returncode, lay_path.name)
    if result.stdout:
        log.debug("PSCLI stdout for %s:\n%s", lay_path.name, result.stdout)
    if result.stderr:
        log.debug("PSCLI stderr for %s:\n%s", lay_path.name, result.stderr)
    if not result.success:
        log.warning(
            "PSCLI failed (%s): exit=%d (0x%X). stdout=%r stderr=%r",
            lay_path.name,
            result.returncode,
            result.returncode & 0xFFFFFFFF,
            result.stdout.strip()[-2000:],
            result.stderr.strip()[-2000:],
        )
    return result


def _quote_for_log(cmd: list[str]) -> str:
    """Render a command list with spaces quoted — display only, not for exec."""
    parts = []
    for token in cmd:
        parts.append(f'"{token}"' if " " in token else token)
    return " ".join(parts)
