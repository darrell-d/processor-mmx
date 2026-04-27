"""End-to-end orchestration: map -> pick folder -> pull -> PSCLI -> push."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Iterable, Optional

from .config import Config
from .folder_utils import (
    LayDatPair,
    find_candidate_folders,
    find_lay_dat_pairs,
    is_placeholder,
    list_lay_and_dat,
    snapshot_files,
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


def run(
    cfg: Config,
    folder_choice: Optional[str] = None,
    upload: bool = True,
    dry_run: bool = False,
) -> int:
    """Run the full workflow. Returns an exit code (0 success, non-zero failure)."""
    verify_pscli(cfg.pscli_exe)

    workspace = Path(cfg.workspace).expanduser().resolve()

    print_header("Connecting to Pennsieve agent")
    client = connect(cfg.agent_target, cfg.profile_name)
    dataset_id = resolve_dataset_id(client, cfg.dataset_id)
    print(f"Dataset: {dataset_id}")
    print(f"Workspace: {workspace}")

    print_header("Mapping dataset")
    ensure_mapped(client, dataset_id, workspace)
    if not is_mapped(workspace):
        print("ERROR: map marker not found after ensure_mapped; aborting.")
        return 2

    print_header("Available folders")
    folders = find_candidate_folders(workspace)
    if not folders:
        print(f"No folders with .lay files found under {workspace}.")
        print("If the dataset just finished mapping, give it a moment and re-run.")
        return 1

    folder = pick_folder(folders, preselected=folder_choice)
    if folder is None:
        print("No folder selected. Exiting.")
        return 0

    rel_folder = folder.relative_to(workspace).as_posix()

    print_header(f"Pulling .lay/.dat files from {rel_folder}")
    pulled_pairs = _pull_lay_dat(client, workspace, folder)
    if not pulled_pairs:
        print("No .lay/.dat pairs present in this folder. Nothing to process.")
        return 1

    print_header("Running PSCLI /Process")
    before = snapshot_files(folder)
    results = _process_pairs(cfg, pulled_pairs, dry_run=dry_run)
    failed = [r for r in results if not r.success]
    _report_results(results)
    if failed and not any(r.success for r in results):
        print("All PSCLI runs failed. Aborting before upload.")
        return 3

    after = snapshot_files(folder)
    new_files = sorted(after - before)
    if not new_files:
        print("PSCLI produced no new output files. Nothing to upload.")
        return 0 if not failed else 3

    print_header("Collecting outputs into derivatives/")
    derivatives_dir = folder / cfg.derivatives_folder
    derivatives_dir.mkdir(exist_ok=True)
    moved = _move_files_into(new_files, derivatives_dir)
    for path in moved:
        print(f"  -> {path.relative_to(folder)}")
    print(f"Moved {len(moved)} file(s) into {derivatives_dir.relative_to(workspace)}")

    if not upload or dry_run:
        reason = "dry run" if dry_run else "--no-upload"
        print(f"Skipping upload ({reason}).")
        return 0 if not failed else 3

    print_header("Pushing derivatives/ to Pennsieve")
    try:
        completed = push_and_wait(
            client,
            push_path=derivatives_dir,
            expected_files=len(moved),
        )
    except TimeoutError as exc:
        print(f"Upload timed out: {exc}")
        return 4
    print(f"Upload complete: {completed}/{len(moved)} file(s).")
    return 0 if not failed else 3


def _pull_lay_dat(client, workspace: Path, folder: Path) -> list[LayDatPair]:
    """Pull only the .lay/.dat files that are still placeholders.

    A placeholder is the small UUID-only file the agent writes during Map;
    anything larger / non-ASCII is assumed to already be pulled. Sidecar
    CSV is never pulled.
    """
    rel_folder = folder.relative_to(workspace).as_posix()
    all_lay_dat = list_lay_and_dat(folder)
    if not all_lay_dat:
        print(f"No .lay/.dat files in {rel_folder}.")
        return []

    to_pull = [p for p in all_lay_dat if is_placeholder(p)]
    already_local = len(all_lay_dat) - len(to_pull)
    if already_local:
        print(f"{already_local} file(s) already local — skipping.")

    if to_pull:
        print(f"Pulling {len(to_pull)} missing file(s)...")
        pull_files_and_wait(client, to_pull)
    else:
        print("All .lay/.dat files already present. Nothing to pull.")

    pairs = find_lay_dat_pairs(folder)
    if not pairs:
        print(f"No matched .lay/.dat pairs in {folder}.")
    else:
        print(f"Got {len(pairs)} .lay/.dat pair(s) locally.")
    return pairs


def _process_pairs(cfg: Config, pairs: Iterable[LayDatPair], dry_run: bool) -> list[MMXResult]:
    results: list[MMXResult] = []
    for pair in pairs:
        print(f"Processing {pair.lay.name}...")
        if dry_run:
            print(f"  (dry run) would run PSCLI /Process on {pair.lay}")
            continue
        result = run_process(
            pscli_exe=cfg.pscli_exe,
            lay_path=pair.lay,
            mmx_path=cfg.mmx_path,
            file_type=cfg.file_type,
        )
        results.append(result)
        if result.success:
            print(f"  OK ({pair.lay.name})")
        else:
            print(f"  FAILED ({pair.lay.name}) exit={result.returncode}")
            if result.stderr.strip():
                print(f"  stderr: {result.stderr.strip()}")
    return results


def _report_results(results: list[MMXResult]) -> None:
    ok = sum(1 for r in results if r.success)
    fail = len(results) - ok
    print(f"PSCLI results: {ok} succeeded, {fail} failed.")


def _move_files_into(files: list[Path], dest: Path) -> list[Path]:
    moved: list[Path] = []
    for src in files:
        target = dest / src.name
        shutil.move(str(src), str(target))
        moved.append(target)
    return moved
