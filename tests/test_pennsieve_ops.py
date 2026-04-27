"""Tests for the pennsieve-ops wrappers that don't require a live agent."""

import json
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from processor_mmx.pennsieve_ops import (
    MAPPED_MARKER,
    _count_added_under,
    _rel_to_workspace_with_slash,
    ensure_mapped,
    is_mapped,
    pull_files_and_wait,
    push_and_wait,
)


def _write_marker(root: Path) -> None:
    (root / ".pennsieve").mkdir(parents=True, exist_ok=True)
    (root / MAPPED_MARKER).write_text(json.dumps({"files": []}))


def test_is_mapped_true_when_marker_present(tmp_path: Path):
    _write_marker(tmp_path)
    assert is_mapped(tmp_path)


def test_is_mapped_false_when_marker_missing(tmp_path: Path):
    assert not is_mapped(tmp_path)


def test_ensure_mapped_skips_when_already_mapped(tmp_path: Path):
    workspace = tmp_path / "ws"
    _write_marker(workspace)

    client = MagicMock()
    ensure_mapped(client, "N:dataset:abc", workspace)

    client.map.map.assert_not_called()


def test_ensure_mapped_refuses_when_workspace_is_bogus_existing_dir(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()  # exists, but no .pennsieve marker

    client = MagicMock()
    with pytest.raises(RuntimeError) as exc:
        ensure_mapped(client, "N:dataset:abc", workspace)
    assert "not a mapped dataset" in str(exc.value)
    client.map.map.assert_not_called()


def test_ensure_mapped_calls_agent_when_workspace_missing(tmp_path: Path):
    workspace = tmp_path / "ws"

    client = MagicMock()
    client.map.map.return_value.status = "Success"
    ensure_mapped(client, "N:dataset:abc", workspace)

    client.map.map.assert_called_once_with(
        dataset_id="N:dataset:abc",
        target_folder=str(workspace),
    )


def test_ensure_mapped_raises_when_agent_reports_folder_exists(tmp_path: Path):
    workspace = tmp_path / "ws"

    client = MagicMock()
    client.map.map.return_value.status = "Cannot map into folder as folder already exists."

    with pytest.raises(RuntimeError) as exc:
        ensure_mapped(client, "N:dataset:abc", workspace)
    assert "already exists" in str(exc.value).lower()


def _placeholder_file(path: Path, uuid_text: str = "abcdefab-1234-5678-90ab-cdefabcdefab") -> Path:
    path.write_text(uuid_text)
    return path


def test_pull_files_and_wait_returns_when_files_grow_past_placeholder(tmp_path: Path):
    a = _placeholder_file(tmp_path / "a.dat")
    b = _placeholder_file(tmp_path / "b.dat")

    def fake_download(target: Path):
        # Mimic the agent: O_TRUNC then stream chunks in.
        time.sleep(0.05)
        with open(target, "wb") as f:
            for chunk in (b"X" * 4096, b"X" * 4096):
                f.write(chunk)
                f.flush()
                time.sleep(0.05)

    client = MagicMock()

    def kick_off_pull(path):
        target = Path(path)
        threading.Thread(target=fake_download, args=(target,), daemon=True).start()

    client.map.pull.side_effect = lambda p: kick_off_pull(p)

    pull_files_and_wait(
        client,
        [a, b],
        idle_timeout=10.0,
        poll_interval=0.05,
        stable_seconds=0.2,
    )

    assert a.stat().st_size == 8192
    assert b.stat().st_size == 8192


def test_pull_files_and_wait_times_out_when_no_progress(tmp_path: Path):
    a = _placeholder_file(tmp_path / "a.dat")
    client = MagicMock()  # pull is a no-op; file stays a placeholder

    with pytest.raises(TimeoutError):
        pull_files_and_wait(
            client,
            [a],
            idle_timeout=0.3,
            poll_interval=0.05,
            stable_seconds=0.1,
        )


def test_pull_files_and_wait_skips_when_no_files(tmp_path: Path):
    client = MagicMock()
    pull_files_and_wait(client, [], idle_timeout=1.0, poll_interval=0.05)
    client.map.pull.assert_not_called()


# ---------- push_and_wait (diff-based) ----------


def _diff_resp(records):
    """Build a fake MapDiffResponse-shaped object from (changeType, dir, name) tuples."""
    files = []
    for change_type, dir_, name in records:
        content = MagicMock()
        content.path = dir_
        content.name = name
        status = MagicMock()
        status.changeType = change_type
        status.content = content
        files.append(status)
    resp = MagicMock()
    resp.files = files
    return resp


def test_rel_to_workspace_with_slash_uses_forward_slashes(tmp_path: Path):
    workspace = tmp_path / "ws"
    push = workspace / "4290-19" / "derivatives"
    workspace.mkdir(parents=True)
    push.mkdir(parents=True)

    out = _rel_to_workspace_with_slash(push, workspace)
    assert out == "4290-19/derivatives/"


def test_count_added_under_filters_by_path_and_change_type():
    diff = _diff_resp([
        (0, "4290-19/derivatives", "a.mg2"),    # ADDED, in target
        (0, "4290-19/derivatives", "b.mg2"),    # ADDED, in target
        (0, "4290-19", "side.lay"),             # ADDED, but NOT in target
        (1, "4290-19/derivatives", "c.mg2"),    # not ADDED (RENAMED) — skip
        (0, "", "root.txt"),                    # ADDED at root — skip
    ])
    assert _count_added_under(diff, "4290-19/derivatives/") == 2


def test_push_and_wait_returns_when_no_files_added(tmp_path: Path):
    workspace = tmp_path / "ws"
    push_path = workspace / "f" / "derivatives"
    workspace.mkdir()
    push_path.mkdir(parents=True)

    client = MagicMock()
    client.map.push.return_value.status = "Push initiated for 3 file(s)."
    client.map.diff.return_value = _diff_resp([])  # no ADDED entries at all

    result = push_and_wait(
        client,
        push_path=push_path,
        workspace=workspace,
        expected_files=3,
        idle_timeout=2.0,
        poll_interval=0.05,
    )
    assert result == 3


def test_push_and_wait_short_circuits_when_agent_reports_no_new_files(tmp_path: Path):
    workspace = tmp_path / "ws"
    push_path = workspace / "f" / "derivatives"
    workspace.mkdir()
    push_path.mkdir(parents=True)

    client = MagicMock()
    client.map.push.return_value.status = "No new files to push."

    result = push_and_wait(
        client,
        push_path=push_path,
        workspace=workspace,
        expected_files=0,
        idle_timeout=1.0,
        poll_interval=0.05,
    )
    assert result == 0
    client.map.diff.assert_not_called()  # no need to poll if nothing to push


def test_push_and_wait_polls_until_added_drops_to_zero(tmp_path: Path):
    workspace = tmp_path / "ws"
    push_path = workspace / "f" / "derivatives"
    workspace.mkdir()
    push_path.mkdir(parents=True)

    client = MagicMock()
    client.map.push.return_value.status = "Push initiated for 3 file(s)."
    # Simulate the agent gradually moving files out of ADDED.
    diffs = [
        _diff_resp([
            (0, "f/derivatives", "a.mg2"),
            (0, "f/derivatives", "b.mg2"),
            (0, "f/derivatives", "c.mg2"),
        ]),
        _diff_resp([
            (0, "f/derivatives", "b.mg2"),
            (0, "f/derivatives", "c.mg2"),
        ]),
        _diff_resp([
            (0, "f/derivatives", "c.mg2"),
        ]),
        _diff_resp([]),  # all done
    ]
    client.map.diff.side_effect = diffs

    result = push_and_wait(
        client,
        push_path=push_path,
        workspace=workspace,
        expected_files=3,
        idle_timeout=5.0,
        poll_interval=0.01,
    )
    assert result == 3


def test_push_and_wait_times_out_when_no_progress(tmp_path: Path):
    workspace = tmp_path / "ws"
    push_path = workspace / "f" / "derivatives"
    workspace.mkdir()
    push_path.mkdir(parents=True)

    client = MagicMock()
    client.map.push.return_value.status = "Push initiated for 1 file(s)."
    # Stuck at one ADDED file forever.
    client.map.diff.return_value = _diff_resp([(0, "f/derivatives", "stuck.mg2")])

    with pytest.raises(TimeoutError):
        push_and_wait(
            client,
            push_path=push_path,
            workspace=workspace,
            expected_files=1,
            idle_timeout=0.3,
            poll_interval=0.05,
        )
