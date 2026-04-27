"""End-to-end orchestration: map -> pick folder -> pull -> PSCLI -> push."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Iterable, Iterator, Optional

import grpc

from .config import Config
from .folder_utils import (
    LayDatPair,
    find_candidate_folders,
    find_lay_dat_pairs,
    is_placeholder,
    list_lay_and_dat,
)
from .mmx import MMXResult, run_process, verify_pscli
from .pennsieve_ops import (
    connect,
    ensure_mapped,
    is_mapped,
    pull_files_and_wait,
    push_and_wait,
    resolve_dataset_id,
)
from .ui import pick_folder, print_header

log = logging.getLogger(__name__)


def _say(msg: str) -> None:
    """Print to console AND record in the log at INFO level.

    User-facing messages should use this so the log file mirrors what the
    user sees, plus the extra detail logged at DEBUG by the modules below.
    """
    print(msg)
    log.info(msg)


def run(
    cfg: Config,
    folder_choice: Optional[str] = None,
    upload: bool = True,
    dry_run: bool = False,
    push_only: bool = False,
) -> int:
    """Run the full workflow. Returns an exit code (0 success, non-zero failure)."""
    if not push_only:
        verify_pscli(cfg.pscli_exe)

    workspace = Path(cfg.workspace).expanduser().resolve()

    print_header("Connecting to Pennsieve agent")
    client = connect(cfg.agent_target, cfg.profile_name)
    dataset_id = resolve_dataset_id(client, cfg.dataset_id)
    _say(f"Dataset: {dataset_id}")
    _say(f"Workspace: {workspace}")

    print_header("Mapping dataset")
    ensure_mapped(client, dataset_id, workspace)
    if not is_mapped(workspace):
        _say("ERROR: map marker not found after ensure_mapped; aborting.")
        return 2

    print_header("Available folders")
    folders = find_candidate_folders(workspace)
    if not folders:
        _say(f"No folders with .lay files found under {workspace}.")
        _say("If the dataset just finished mapping, give it a moment and re-run.")
        return 1

    folder = pick_folder(folders, preselected=folder_choice)
    if folder is None:
        _say("No folder selected. Exiting.")
        return 0

    rel_folder = folder.relative_to(workspace).as_posix()
    log.info("Selected folder: %s", folder)

    derivatives_dir = folder / cfg.derivatives_folder
    failed: list[MMXResult] = []

    if push_only:
        if not derivatives_dir.exists():
            _say(
                f"--push-only: {derivatives_dir.relative_to(workspace)} not found. "
                "Run without --push-only first to produce outputs."
            )
            return 1
    else:
        print_header(f"Pulling .lay/.dat files from {rel_folder}")
        pulled_pairs = _pull_lay_dat(client, workspace, folder)
        if not pulled_pairs:
            _say("No .lay/.dat pairs present in this folder. Nothing to process.")
            return 1

        derivatives_dir.mkdir(exist_ok=True)
        log.info("Outputs will land directly in %s", derivatives_dir)

        print_header("Running PSCLI /Process")
        results = _process_pairs_into(cfg, pulled_pairs, derivatives_dir, dry_run=dry_run)
        failed = [r for r in results if not r.success]
        _report_results(results)
        if failed and not any(r.success for r in results):
            _say("All PSCLI runs failed. Aborting before upload.")
            return 3

    output_files = sorted(_walk_files(derivatives_dir))
    if not output_files:
        _say("PSCLI produced no output files. Nothing to upload.")
        return 0 if not failed else 3

    print_header("derivatives/ contents")
    for path in output_files:
        _say(f"  -> {path.relative_to(folder)}")
    _say(f"{len(output_files)} file(s) in {derivatives_dir.relative_to(workspace)}")

    if not upload or dry_run:
        reason = "dry run" if dry_run else "--no-upload"
        _say(f"Skipping upload ({reason}).")
        return 0 if not failed else 3

    print_header("Pushing derivatives/ to Pennsieve")
    try:
        completed = push_and_wait(
            client,
            push_path=derivatives_dir,
            workspace=workspace,
            expected_files=len(output_files),
        )
    except TimeoutError as exc:
        log.exception("Upload timed out")
        _say(f"Upload timed out: {exc}")
        return 4
    except grpc.RpcError as exc:
        return _handle_push_rpc_error(exc, cfg, folder, derivatives_dir.relative_to(workspace))
    _say(f"Upload complete: {completed}/{len(output_files)} file(s).")
    return 0 if not failed else 3


def _handle_push_rpc_error(
    exc: "grpc.RpcError", cfg: Config, folder: Path, derivatives_rel: Path
) -> int:
    log.exception("Push RPC failed")
    code = exc.code() if hasattr(exc, "code") else None
    if code == grpc.StatusCode.UNAVAILABLE:
        rerun = (
            f"  processor-mmx --dataset {cfg.dataset_id or '<id>'} "
            f"--folder {folder.name} --push-only"
        )
        _say(
            "Upload failed: cannot reach the Pennsieve agent. The agent process "
            "appears to have crashed or been stopped.\n"
            "  1. Check the window where you ran 'pennsieve agent' for a "
            "Go panic / stack trace.\n"
            "  2. Restart it: pennsieve agent\n"
            f"  3. Re-run, skipping pull/process:\n{rerun}\n"
            f"     (uploads {derivatives_rel} as-is.)"
        )
    else:
        _say(f"Upload RPC failed ({code}): {exc.details() if hasattr(exc, 'details') else exc}")
    return 4


def _pull_lay_dat(client, workspace: Path, folder: Path) -> list[LayDatPair]:
    """Pull only the .lay/.dat files that are still placeholders.

    A placeholder is the small UUID-only file the agent writes during Map;
    anything larger / non-ASCII is assumed to already be pulled. Sidecar
    CSV is never pulled.
    """
    rel_folder = folder.relative_to(workspace).as_posix()
    all_lay_dat = list_lay_and_dat(folder)
    if not all_lay_dat:
        _say(f"No .lay/.dat files in {rel_folder}.")
        return []

    to_pull = [p for p in all_lay_dat if is_placeholder(p)]
    already_local = len(all_lay_dat) - len(to_pull)
    if already_local:
        _say(f"{already_local} file(s) already local — skipping.")

    if to_pull:
        _say(f"Pulling {len(to_pull)} missing file(s)...")
        pull_files_and_wait(client, to_pull)
    else:
        _say("All .lay/.dat files already present. Nothing to pull.")

    pairs = find_lay_dat_pairs(folder)
    if not pairs:
        _say(f"No matched .lay/.dat pairs in {folder}.")
    else:
        _say(f"Got {len(pairs)} .lay/.dat pair(s) locally.")
    return pairs


def _process_pairs_into(
    cfg: Config,
    pairs: Iterable[LayDatPair],
    derivatives_dir: Path,
    dry_run: bool,
) -> list[MMXResult]:
    """Run PSCLI on each pair, with outputs landing inside `derivatives_dir`.

    PSCLI /Process always writes alongside the source .lay file, so we
    place a working copy of the .lay (and a hard-linked clone of the .dat,
    so we don't double the disk usage) inside derivatives/. PSCLI then
    creates every artifact — including any .Persyst/ working subdir —
    inside derivatives/. After processing we delete the input copy/link
    so derivatives/ ends up containing only outputs.
    """
    results: list[MMXResult] = []
    for pair in pairs:
        _say(f"Processing {pair.lay.name}...")
        if dry_run:
            _say(f"  (dry run) would run PSCLI /Process inside {derivatives_dir}")
            continue
        result = _run_pscli_in_derivatives(cfg, pair, derivatives_dir)
        results.append(result)
        if result.success:
            _say(f"  OK ({pair.lay.name})")
        else:
            _say(
                f"  FAILED ({pair.lay.name}) exit={result.returncode} "
                f"(0x{result.returncode & 0xFFFFFFFF:08X})"
            )
            if result.stderr.strip():
                _say(f"  stderr: {result.stderr.strip()}")
            if result.stdout.strip():
                # When stderr is empty (common with Windows access
                # violations), PSCLI sometimes reports the failure on stdout.
                _say(f"  stdout (last 500 chars): {result.stdout.strip()[-500:]}")
            _say("  (full PSCLI output recorded in the log file.)")
    return results


def _run_pscli_in_derivatives(cfg: Config, pair: LayDatPair, derivatives_dir: Path) -> MMXResult:
    """Stage inputs in derivatives_dir, invoke PSCLI, then unstage the inputs."""
    staged_lay = derivatives_dir / pair.lay.name
    staged_dat = derivatives_dir / pair.dat.name

    # .lay is small text; copy outright in case PSCLI ever rewrites it.
    # .dat is large binary; hard-link to avoid duplicate disk usage. Falls
    # back to copy if the FS doesn't allow hard links (e.g., across volumes).
    shutil.copy2(pair.lay, staged_lay)
    _link_or_copy(pair.dat, staged_dat)

    try:
        return run_process(
            pscli_exe=cfg.pscli_exe,
            lay_path=staged_lay,
            mmx_path=cfg.mmx_path,
            file_type=cfg.file_type,
        )
    finally:
        # Remove the input copies/links so derivatives/ contains only outputs.
        for path in (staged_lay, staged_dat):
            try:
                if path.exists():
                    path.unlink()
            except OSError as exc:
                log.warning("Could not clean up staged input %s: %s", path, exc)


def _link_or_copy(src: Path, dst: Path) -> None:
    """Hard-link `src` to `dst` if possible, otherwise copy.

    Hard links share the same inode/data on disk — instant, no extra
    space. Falls back to shutil.copy2 if the OS or filesystem refuses
    (cross-device, permission, exFAT, etc.).
    """
    if dst.exists():
        return
    try:
        os.link(src, dst)
        log.debug("Hard-linked %s -> %s", src, dst)
    except OSError as exc:
        log.info("Hard link unavailable for %s -> %s (%s); copying.", src, dst, exc)
        shutil.copy2(src, dst)


def _walk_files(folder: Path) -> Iterator[Path]:
    """Yield every regular file under `folder`, recursively."""
    if not folder.is_dir():
        return
    for path in folder.rglob("*"):
        if path.is_file():
            yield path


def _report_results(results: list[MMXResult]) -> None:
    ok = sum(1 for r in results if r.success)
    fail = len(results) - ok
    _say(f"PSCLI results: {ok} succeeded, {fail} failed.")
