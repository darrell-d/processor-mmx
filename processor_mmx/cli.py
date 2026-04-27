"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .config import Config
from .mmx import PSCLINotFoundError
from .workflow import run

DEFAULT_LOG_FILE = "processor-mmx.log"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="processor-mmx",
        description=(
            "Pull a folder from a mapped Pennsieve dataset, run Persyst PSCLI "
            "/Process on each .lay/.dat pair, and upload the output files back "
            "under a 'derivatives' subfolder."
        ),
    )
    parser.add_argument(
        "--config",
        help="Path to an INI config file (default: ~/.processor-mmx/config.ini).",
    )
    parser.add_argument(
        "--dataset",
        dest="dataset_id",
        help="Dataset name or ID. Defaults to the agent's currently-active dataset.",
    )
    parser.add_argument(
        "--workspace",
        help="Local folder where the dataset is (or will be) mapped.",
    )
    parser.add_argument(
        "--mmx",
        dest="mmx_path",
        help="Path to the .MMX file to pass to PSCLI /MMX.",
    )
    parser.add_argument(
        "--pscli-dir",
        dest="pscli_dir",
        help="Directory that contains PSCLI.exe.",
    )
    parser.add_argument(
        "--agent-target",
        dest="agent_target",
        help="gRPC address of the Pennsieve agent (default: localhost:9000).",
    )
    parser.add_argument(
        "--profile",
        dest="profile_name",
        help="Pennsieve profile name to use (agent must already have it configured).",
    )
    parser.add_argument(
        "--folder",
        dest="folder_choice",
        help="Non-interactive: folder name to process (skips the menu).",
    )
    parser.add_argument(
        "--derivatives-folder",
        dest="derivatives_folder",
        help="Name of the local/remote output subfolder (default: 'derivatives').",
    )
    parser.add_argument(
        "--file-type",
        dest="file_type",
        help="PSCLI /FileType value (default: PersystLayout).",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Process locally but do not push results to Pennsieve.",
    )
    parser.add_argument(
        "--push-only",
        action="store_true",
        help=(
            "Skip pull and PSCLI; just push the existing derivatives/ folder "
            "for the chosen folder. Useful for recovering from a previous run "
            "that finished processing but failed during upload (e.g., agent "
            "crashed)."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would happen without invoking PSCLI or uploading.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Increase console verbosity (-v for INFO, -vv for DEBUG). The log file is always DEBUG.",
    )
    parser.add_argument(
        "--log-file",
        default=DEFAULT_LOG_FILE,
        help=(
            "Path to the append-only run log (default: ./processor-mmx.log). "
            "Captures every PSCLI command + full stdout/stderr, every console "
            "message, and any unhandled exception."
        ),
    )
    parser.add_argument(
        "--no-log-file",
        action="store_true",
        help="Disable the run log file entirely.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _apply_logging(verbosity: int, log_file: Optional[str]) -> Optional[Path]:
    """Configure root logger.

    - Console handler at WARNING / INFO / DEBUG depending on -v / -vv.
    - File handler always at DEBUG when log_file is set.
    Returns the resolved log file path (or None if disabled).
    """
    console_level = logging.WARNING
    if verbosity == 1:
        console_level = logging.INFO
    elif verbosity >= 2:
        console_level = logging.DEBUG

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for h in list(root.handlers):
        root.removeHandler(h)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(console)

    if not log_file:
        return None

    log_path = Path(log_file).expanduser().resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    root.addHandler(file_handler)

    # Banner so multiple runs in the same file are easy to tell apart.
    logging.getLogger("processor_mmx").info(
        "=== processor-mmx run start: %s ===", datetime.now().isoformat(timespec="seconds")
    )
    return log_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    log_file = None if args.no_log_file else args.log_file
    log_path = _apply_logging(args.verbose, log_file)
    log = logging.getLogger("processor_mmx.cli")

    if log_path is not None:
        # Tell the user where the log lives so they can find it on failure.
        print(f"Log file: {log_path}")

    try:
        cfg = Config.load(args.config)
    except Exception as exc:
        log.exception("Failed to load config")
        print(f"Failed to load config: {exc}", file=sys.stderr)
        return 2

    cfg.apply_overrides(
        dataset_id=args.dataset_id,
        workspace=args.workspace,
        mmx_path=args.mmx_path,
        pscli_dir=args.pscli_dir,
        agent_target=args.agent_target,
        profile_name=args.profile_name,
        derivatives_folder=args.derivatives_folder,
        file_type=args.file_type,
    )
    log.debug(
        "Resolved config: workspace=%s mmx_path=%s pscli_exe=%s dataset_id=%s",
        cfg.workspace, cfg.mmx_path, cfg.pscli_exe, cfg.dataset_id,
    )

    try:
        return run(
            cfg,
            folder_choice=args.folder_choice,
            upload=not args.no_upload,
            dry_run=args.dry_run,
            push_only=args.push_only,
        )
    except PSCLINotFoundError as exc:
        log.error("PSCLI missing: %s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        log.warning("Interrupted by user (Ctrl-C).")
        print("\nInterrupted by user.", file=sys.stderr)
        return 130
    except Exception as exc:
        log.exception("Unhandled exception in run()")
        print(f"ERROR: {exc}", file=sys.stderr)
        if log_path is not None:
            print(f"Full traceback in {log_path}", file=sys.stderr)
        return 5


if __name__ == "__main__":
    sys.exit(main())
