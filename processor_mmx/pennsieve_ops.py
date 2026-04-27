"""Wrappers around pennsieve-agent-python that this app needs.

The raw `client.map` API is already small and clean; this module adds
the ergonomic bits we repeat: connect-with-clear-errors, detect existing
mapped workspace, batch-pull several relative paths, and push + wait.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from pennsieve import Pennsieve

from .folder_utils import is_placeholder

log = logging.getLogger(__name__)

MAPPED_MARKER = ".pennsieve/manifest.json"


def connect(agent_target: str, profile_name: Optional[str] = None) -> Pennsieve:
    """Connect to the Pennsieve agent. Raises if the agent isn't reachable."""
    client = Pennsieve(
        connect=True,
        target=agent_target,
        profile_name=profile_name,
    )
    if client.stub is None:
        raise RuntimeError(
            "Could not connect to the Pennsieve agent. "
            "Start it with 'pennsieve agent' and try again."
        )
    return client


def resolve_dataset_id(client: Pennsieve, dataset_id: Optional[str]) -> str:
    """Return a dataset id from the --dataset flag or the agent's current one."""
    if dataset_id:
        client.use_dataset(dataset_id)
    if not client.dataset:
        raise RuntimeError(
            "No dataset selected. Run 'pennsieve dataset use <id>' in the "
            "agent, or pass --dataset on the CLI."
        )
    return client.dataset


def is_mapped(workspace: Path) -> bool:
    return (workspace / MAPPED_MARKER).exists()


def ensure_mapped(client: Pennsieve, dataset_id: str, workspace: Path) -> None:
    """Map the dataset into `workspace` if it isn't already mapped.

    The agent's Map RPC (see pennsieve-agent/pkg/server/map.go) refuses to
    map into a folder that already exists — it returns a "Cannot map into
    folder as folder already exists" status and writes nothing. So:

    1. If the marker is present, we're already mapped — reuse it.
    2. If the folder exists but has no marker, it's a stale/bogus folder
       that would silently block the mapping; refuse with a clear error.
    3. Otherwise, ensure the parent dir exists (so the agent's MkdirAll
       can succeed on a fresh Windows path) and hand off to the agent.
    """
    if is_mapped(workspace):
        log.info("Using existing mapped workspace at %s", workspace)
        return

    if workspace.exists():
        raise RuntimeError(
            f"{workspace} already exists but is not a mapped dataset "
            f"(missing {MAPPED_MARKER}). The agent refuses to map into "
            "a pre-existing folder. Delete or rename it (or pass a "
            "different --workspace) and re-run."
        )

    workspace.parent.mkdir(parents=True, exist_ok=True)
    log.info("Mapping dataset %s -> %s", dataset_id, workspace)
    response = client.map.map(dataset_id=dataset_id, target_folder=str(workspace))
    status = getattr(response, "status", "") or ""
    if status and "already exists" in status.lower():
        raise RuntimeError(f"Agent refused to map: {status}")
    log.info("Map RPC returned: %s", status or "<no status>")


def pull_files_and_wait(
    client: Pennsieve,
    files: Iterable[Path],
    idle_timeout: float = 1800.0,
    poll_interval: float = 2.0,
    stable_seconds: float = 5.0,
) -> None:
    """Issue Pull RPCs for `files` and block until each is fully on disk.

    Avoids the agent's `wait_for_pull` because of two pull.go quirks:

    * Each in-flight Pull spawns a goroutine that reads / mutates / writes
      .pennsieve/state.json. With multiple concurrent pulls the last
      goroutine to flush wins, so state.json can end up with records for
      only one of the files we asked for. wait_for_pull then blocks on
      records that will never appear.
    * The downloader writes in place via O_TRUNC + io.Copy
      (download.go:174), so a file's size goes
      placeholder (~36 B) -> 0 -> growing -> final, which means a naive
      "size > placeholder threshold" check can fire mid-download.

    Strategy: issue all the Pull RPCs, then poll on disk. A file counts as
    done when it's no longer a UUID placeholder AND its size has been
    stable for `stable_seconds`. Idle-timeout resets on any size delta,
    so a multi-hour single-file transfer is fine as long as bytes keep
    arriving.
    """
    file_list: List[Path] = list(files)
    if not file_list:
        return

    for full in file_list:
        log.info("pull: %s", full)
        client.map.pull(str(full))

    last_size: Dict[Path, int] = {f: -1 for f in file_list}
    stable_since: Dict[Path, float] = {f: 0.0 for f in file_list}
    last_progress = time.monotonic()

    while True:
        now = time.monotonic()
        any_growth = False
        done_count = 0

        for f in file_list:
            if not f.exists():
                # Agent hasn't started writing yet; keep waiting.
                continue

            if is_placeholder(f):
                # Still the UUID file the Map step wrote. Reset trackers
                # so a later transition properly re-triggers progress.
                last_size[f] = -1
                stable_since[f] = 0.0
                continue

            try:
                size = f.stat().st_size
            except OSError:
                continue

            if size == 0:
                # The downloader O_TRUNCs before streaming; treat as
                # mid-download and don't count toward "stable".
                continue

            if size != last_size[f]:
                last_size[f] = size
                stable_since[f] = now
                any_growth = True
            elif now - stable_since[f] >= stable_seconds:
                done_count += 1

        if done_count == len(file_list):
            log.info("Pull complete: %d file(s).", done_count)
            return

        if any_growth:
            last_progress = now

        if now - last_progress >= idle_timeout:
            pending = [
                str(f) for f in file_list if last_size[f] in (-1, 0)
            ]
            raise TimeoutError(
                f"Pull stalled: no progress in {idle_timeout:.0f}s. "
                f"{len(file_list) - done_count} file(s) not yet complete; "
                f"first few pending: {pending[:3]}"
            )

        time.sleep(poll_interval)


def push_and_wait(
    client: Pennsieve,
    push_path: Path,
    expected_files: int,
    idle_timeout: float = 300.0,
    subscriber_id: Optional[int] = None,
) -> int:
    """Push any newly-added local files under `push_path` and wait for completes."""
    if subscriber_id is None:
        subscriber_id = os.getpid()
    log.info("push: %s (expecting %d file(s))", push_path, expected_files)
    client.map.push(str(push_path))
    return client.map.wait_for_push(
        expected_files=expected_files,
        subscriber_id=subscriber_id,
        idle_timeout=idle_timeout,
    )
