# processor-mmx

A small terminal tool that pulls an EEG folder from a mapped Pennsieve
dataset, runs Persyst **PSCLI `/Process`** with an `.MMX` trend file on
each `.lay` / `.dat` pair, and uploads the generated trend outputs back
to Pennsieve under a `derivatives/` subfolder of the original folder.

```
Pennsieve dataset                         local workspace
  4290-102_1ea8092/                         4290-102_1ea8092/
    a.lay  a.dat  metadata.csv  --->        a.lay  a.dat
                                            derivatives/          <-- pushed back
                                              a.mg2  a.MG2.AF1
                                              a.Persyst/  ...
```

Outputs are written **directly into `derivatives/`** during processing
(via a hard-link/copy of the inputs), so the source folder stays clean.
The CSV sidecar is never pulled.

## What needs to be on the box

This is a Windows VM that already has the system deps installed. If
you're on a fresh box, install these first; otherwise skip.

- **Python 3.12** (not 3.13+ — the vendored Pennsieve client pins
  `python = ">=3.9,<3.13"`). Verify: `py -3.12 --version`.
- **Persyst Insight** (provides `PSCLI.exe`).
- **Pennsieve Agent ≥ 1.8.10** (the `Push` RPC was added in 1.8.10).
  Verify: `pennsieve --version`.
- **Pennsieve credentials** configured for whichever profile you'll
  use. Run `pennsieve config wizard` once if you've never set them up
  on this Windows account.

## How to run

### First time per Windows account — make the venv

```cmd
cd C:\processor-mmx
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

PowerShell uses `.\.venv\Scripts\Activate.ps1` instead. If PowerShell
refuses with "running scripts is disabled":
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
```
(per-window only, no global change).

### Every run — two shells

**Window 1 — keep the agent in the foreground:**
```cmd
cd C:\processor-mmx
.venv\Scripts\activate
pennsieve agent
```

Leave it open. Don't redirect to a file — if the agent crashes you
want to see the stack trace.

**Window 2 — run the tool:**
```cmd
cd C:\processor-mmx
.venv\Scripts\activate
processor-mmx --dataset N:dataset:<your-dataset-id> -v
```

The flow: connect → map (first run only) → pick folder from menu →
pull `.lay`/`.dat` → PSCLI `/Process` per pair → push `derivatives/`.

A full run log is appended to `processor-mmx.log` in the current
directory (every PSCLI command + stdout/stderr, every console message,
any unhandled exception).

## Useful flags

```cmd
REM Skip the picker — pass folder name explicitly
processor-mmx --dataset N:dataset:... --folder 4290-19_3b587b3 -v

REM Use a different MMX
processor-mmx --dataset N:dataset:... --mmx "C:\custom.MMX"

REM Skip pull/PSCLI; just push existing derivatives/ (recovery)
processor-mmx --dataset N:dataset:... --folder 4290-19_3b587b3 --push-only -v

REM Process locally, don't upload
processor-mmx --dataset N:dataset:... --no-upload

REM Walk through, skip PSCLI and upload
processor-mmx --dataset N:dataset:... --dry-run -v
```

`processor-mmx --help` for the full list.

## Configuration

To avoid retyping flags, drop a config file at
`%USERPROFILE%\.processor-mmx\config.ini` using `config.example.ini` in
this repo as a template. CLI flags > INI > built-in defaults.

| Field (INI)         | CLI flag              | Default                                                                |
| ------------------- | --------------------- | ---------------------------------------------------------------------- |
| `pscli_dir`         | `--pscli-dir`         | `C:\Program Files (x86)\Persyst\Insight`                               |
| `mmx_path`          | `--mmx`               | (bundled) `processor_mmx/resources/PedQuEST_Pennsieve_V3_research.mmx` |
| `workspace`         | `--workspace`         | `C:\pennsieve_workspace`                                               |
| `derivatives_folder`| `--derivatives-folder`| `derivatives`                                                          |
| `dataset_id`        | `--dataset`           | (no default — required via flag or INI)                                |
| `profile_name`      | `--profile`           | (agent's active profile)                                               |

> **`dataset_id` doesn't auto-inherit.** The agent's gRPC API doesn't
> expose its current dataset back to clients, so `pennsieve dataset
> use <id>` doesn't propagate to `processor-mmx`. Pin it via flag or
> in the INI.

## Recovering from failures

Re-running is always safe.

| Where it failed              | Recovery                                                                            |
| ---------------------------- | ----------------------------------------------------------------------------------- |
| During pull                  | Re-run. Already-pulled files skipped, placeholders retried.                         |
| During PSCLI                 | Re-run. Pull is no-op; PSCLI overwrites its own outputs in `derivatives/`.          |
| Push hangs / agent crashes   | Restart `pennsieve agent` (window 1), then `processor-mmx ... --push-only`.         |
| Bad workspace state          | `rmdir /s /q C:\pennsieve_workspace` and re-run for a clean slate.                  |

## Exit codes

| Code | Meaning                                                              |
| ---- | -------------------------------------------------------------------- |
| 0    | Success.                                                             |
| 1    | No candidate folder / no `.lay`+`.dat` pair / nothing to push.       |
| 2    | Environment problem (PSCLI missing, config load failed, map failed). |
| 3    | At least one PSCLI invocation failed.                                |
| 4    | Upload timed out / agent unreachable mid-push.                       |
| 5    | Unhandled exception — full traceback in `processor-mmx.log`.         |
| 130  | Ctrl-C.                                                              |

## Common errors

| Error                                                                    | Fix                                                                            |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------ |
| `processor-mmx: command not found` / `not recognized as a cmdlet`        | venv not activated — run `.venv\Scripts\activate`.                             |
| `Package 'pennsieve' requires a different Python: 3.13.x not in ...`     | venv built with 3.13/3.14 — rebuild with `py -3.12 -m venv .venv`.             |
| `unknown method Push for service v1.Agent`                               | Agent < 1.8.10. Install the latest .msi.                                       |
| `Could not connect to the Pennsieve agent`                               | Window 1 isn't running.                                                        |
| `No dataset selected`                                                    | Pass `--dataset` or set `dataset_id` in the INI.                               |
| `<workspace> exists but is not a mapped dataset`                         | Delete the folder or point `--workspace` elsewhere.                            |
| Push timed out / connection refused mid-push                             | Agent crashed — check window 1, restart it, recover with `--push-only`.        |
| PSCLI exit `3221225477` (`0xC0000005`)                                   | Windows access violation in PSCLI — almost always a data issue. Check the log. |

## How it works (short version)

- **Pull** issues `Pull` RPCs only for files that are still placeholder
  UUIDs and waits for each file's size on disk to stabilize. Sidesteps
  a state.json race in the agent's pull goroutine.
- **Process** copies the `.lay` and hard-links the `.dat` into
  `derivatives/`, then runs PSCLI on the staged `.lay` — so every
  artifact (including `.Persyst/` working subdirs) lands directly in
  `derivatives/`. Staged inputs are unlinked after.
- **Push** calls `Push` on `derivatives/` and polls `GetMapDiff` for
  the count of `ADDED` files to drop to zero. The vendored
  `wait_for_push` doesn't work for multi-file pushes because the agent
  emits one COMPLETE event per manifest, not per file.

## Project layout

```
processor-mmx/
├── processor_mmx/                 # the package
│   ├── cli.py                     # argparse + main()
│   ├── config.py
│   ├── folder_utils.py
│   ├── mmx.py                     # PSCLI subprocess runner
│   ├── pennsieve_ops.py           # agent map/pull/push wrappers
│   ├── workflow.py                # orchestration
│   └── resources/
│       └── PedQuEST_Pennsieve_V3_research.mmx
├── vendor/
│   └── pennsieve-agent-python/    # vendored Pennsieve client (v7.x)
├── tests/                         # pytest suite (pure-Python pieces)
├── config.example.ini
├── pyproject.toml
├── requirements.txt
└── run.py                         # `python run.py` if you can't use the console script
```

## Development

```cmd
pip install -r requirements-dev.txt
pytest
```

Tests cover folder scanning, `.lay`/`.dat` pairing, placeholder
detection, PSCLI command construction, config loading, the
in-`derivatives/` staging, the diff-based push wait, and ensure-mapped
semantics. Actual gRPC and PSCLI subprocesses are not exercised in CI.

## Known limitations

- One folder per invocation.
- No fine-grained pair-level resume after a PSCLI failure — re-running
  reprocesses every pair in the chosen folder.
- Dataset id can't be inherited from the agent's CLI state.
- The agent has a few known crash paths (panics in pull, state.json
  races). Run it in the foreground so you can capture stack traces.
