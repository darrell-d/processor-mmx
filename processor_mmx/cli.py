"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Optional, Sequence

from . import __version__
from .config import Config
from .mmx import PSCLINotFoundError
from .workflow import run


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
        "--dry-run",
        action="store_true",
        help="Print what would happen without invoking PSCLI or uploading.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Increase log verbosity (-v for INFO, -vv for DEBUG).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _apply_logging(verbosity: int) -> None:
    level = logging.WARNING
    if verbosity == 1:
        level = logging.INFO
    elif verbosity >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _apply_logging(args.verbose)

    try:
        cfg = Config.load(args.config)
    except Exception as exc:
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

    try:
        return run(
            cfg,
            folder_choice=args.folder_choice,
            upload=not args.no_upload,
            dry_run=args.dry_run,
        )
    except PSCLINotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
