"""Wrappers around pennsieve-agent-python that this app needs.

The raw `client.map` API is already small and clean; this module adds
the ergonomic bits we repeat: connect-with-clear-errors, detect existing
mapped workspace, batch-pull several relative paths, and push + wait.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Iterable, Optional

from pennsieve import Pennsieve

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


def pull_relative_paths(
    client: Pennsieve,
    workspace: Path,
    relative_paths: Iterable[str],
    idle_timeout: float = 1800.0,
) -> None:
    """Pull each relative path (forward-slash form) from the mapped dataset.

    Waits for every expected path to show up in state.json as local.
    `idle_timeout` is the idle-window for wait_for_pull — the deadline
    resets whenever a new file is marked local, so TB-scale single-file
    transfers are fine.
    """
    # Normalize to forward slashes because state.json stores paths that way.
    expected = [p.replace("\\", "/").lstrip("/") for p in relative_paths]
    for rel in expected:
        full = workspace / rel
        log.info("pull: %s", rel)
        client.map.pull(str(full))

    client.map.wait_for_pull(
        target_folder=str(workspace),
        expected_relative_paths=expected,
        idle_timeout=idle_timeout,
    )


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
