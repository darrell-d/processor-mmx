# processor-mmx

A small terminal tool that pulls an EEG folder from a mapped Pennsieve
dataset, runs Persyst **PSCLI `/Process`** with an `.MMX` trend file on
each `.lay` / `.dat` pair, and uploads the generated trend outputs back
to Pennsieve under a `derivatives/` subfolder of the original folder.

```
Pennsieve dataset                         local workspace
  4290-102_1ea8092/                         4290-102_1ea8092/
    a.lay  a.dat  (.csv is skipped)  --->    a.lay  a.dat
                                             derivatives/          <-- pushed back
                                               a.MG2.AF1 ...
```

## Requirements

- Windows with Persyst Insight installed (provides `PSCLI.exe`).
  Default path: `C:\Program Files (x86)\Persyst\Insight`.
- Python 3.9+.
- The [Pennsieve Agent](https://github.com/Pennsieve/pennsieve-agent)
  installed, configured, running (`pennsieve agent`), and already pointed
  at the dataset you want to process (`pennsieve dataset use <id>`).

The Pennsieve Python client (v7.x, with the `client.map` API) is
**vendored** into this repo under `vendor/pennsieve-agent-python/` and
installed automatically when you run `pip install -r requirements.txt`.
No separate PyPI step is needed.

The MMX file used by default — `PedQuEST_Pennsieve_V3_research.mmx` — is
**bundled** inside the package at
`processor_mmx/resources/PedQuEST_Pennsieve_V3_research.mmx` and shipped
with the install, so `processor-mmx` runs without any extra file path
configuration.

> The tool expects the agent to already be running. Start it in a
> separate terminal with `pennsieve agent` before launching
> `processor-mmx`.

## Install

One command installs both the vendored Pennsieve client and
`processor-mmx` itself (editable):

```bash
cd processor-mmx
pip install -r requirements.txt
```

That installs:

1. `vendor/pennsieve-agent-python/` — the new agent client, giving you
   the `pennsieve.map` module this tool needs.
2. `processor_mmx/` itself (editable mode), putting the `processor-mmx`
   console script on `PATH`.

Or run from source without installing:

```bash
pip install ./vendor/pennsieve-agent-python
python run.py            # equivalent to `python -m processor_mmx`
```

## Configure

Defaults live in `processor_mmx/config.py`. To override them persistently,
copy `config.example.ini` to `~/.processor-mmx/config.ini` and edit the
fields you need. Every flag also has a CLI equivalent (see `--help`); CLI
flags override the INI file, which overrides the built-in defaults.

Most useful fields:

| Field (INI)         | CLI flag              | Default                                                                      |
| ------------------- | --------------------- | ---------------------------------------------------------------------------- |
| `pscli_dir`         | `--pscli-dir`         | `C:\Program Files (x86)\Persyst\Insight`                                     |
| `mmx_path`          | `--mmx`               | (bundled) `processor_mmx/resources/PedQuEST_Pennsieve_V3_research.mmx`       |
| `workspace`         | `--workspace`         | `C:\pennsieve_workspace`                                                     |
| `agent_target`      | `--agent-target`      | `localhost:9000`                                                             |
| `derivatives_folder`| `--derivatives-folder`| `derivatives`                                                                |
| `dataset_id`        | `--dataset`           | (agent's currently-active dataset)                                           |
| `profile_name`      | `--profile`           | (agent's active profile)                                                     |

> The default MMX ships with the package — no setup required. Override
> per-run with `--mmx "C:\path\to\Custom.MMX"` if you need a different
> one. If the override path is missing, PSCLI falls back to whatever MMX
> was last used in the Persyst GUI.

## Usage

The normal, interactive run:

```bash
processor-mmx
```

Flow:

1. Connects to the local Pennsieve agent.
2. Resolves the dataset (CLI `--dataset` wins, otherwise uses whatever
   the agent has active).
3. Maps the dataset into the local workspace if it's not mapped already.
4. Lists the top-level folders in the dataset that contain `.lay` files
   (e.g. `4290-102_1ea8092`) and lets you pick one.
5. Pulls **only the `.lay` and `.dat`** files in that folder (sidecar
   `.csv` is intentionally skipped).
6. Runs `PSCLI /Process /MMX=<mmx>` on each `.lay`/`.dat` pair in
   sequence.
7. Detects the new files PSCLI produced, moves them into a
   `derivatives/` subfolder of the source folder, and pushes that
   subfolder back to Pennsieve.

Non-interactive (pick the folder by name and don't prompt):

```bash
processor-mmx --folder 4290-102_1ea8092 --mmx "C:\path\to\Custom.MMX"
```

Dry run — walks through discovery and folder selection, does not invoke
PSCLI, does not upload:

```bash
processor-mmx --dry-run
```

Process locally but skip the upload:

```bash
processor-mmx --no-upload
```

## Exit codes

| Code | Meaning                                                              |
| ---- | -------------------------------------------------------------------- |
| 0    | Success (or user chose to quit the picker).                          |
| 1    | No candidate folder / no `.lay` + `.dat` pair to process.            |
| 2    | Environment problem — PSCLI missing, config load failed, map failed. |
| 3    | At least one PSCLI invocation failed (partial or total).             |
| 4    | Upload timed out.                                                    |
| 130  | User hit Ctrl-C.                                                     |

## How upload-only-new works

PSCLI's `/Process` writes its trend artifacts (`.MG2.AF1`, `.MG2.AF2`,
`.SD4`, etc.) next to the source `.lay` file. The tool snapshots the
folder contents **before** and **after** running PSCLI, diffs the two,
and moves the new files into `derivatives/`. The Pennsieve map `push`
call then uploads only files it sees as locally added — so the original
`.lay` / `.dat` files are not re-uploaded.

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover the pure-Python pieces (folder scanning, .lay/.dat
pairing, PSCLI command construction, config loading, derivatives move).
The Pennsieve map RPCs and the PSCLI subprocess call are intentionally
not exercised in CI — they need the agent running and a Windows box with
Persyst installed.

## Project layout

```
processor-mmx/
├── processor_mmx/
│   ├── cli.py             # argparse + main()
│   ├── config.py          # defaults + INI loader
│   ├── folder_utils.py    # folder discovery, .lay/.dat pairing
│   ├── mmx.py             # PSCLI subprocess runner
│   ├── pennsieve_ops.py   # agent connect / map / pull / push wrappers
│   ├── ui.py              # terminal helpers (menu + confirm)
│   ├── workflow.py        # end-to-end orchestration
│   └── resources/
│       └── PedQuEST_Pennsieve_V3_research.mmx   # bundled default MMX
├── vendor/
│   └── pennsieve-agent-python/   # vendored new-agent Pennsieve client (v7.x)
├── tests/                 # pytest suite for the pure-Python layer
├── config.example.ini     # drop-in config template
├── pyproject.toml
├── requirements.txt       # installs vendored pennsieve + this package
├── requirements-dev.txt
└── run.py                 # convenience launcher: `python run.py`
```

## Known limitations / TODOs

- Processes one folder per invocation. Batch mode (multi-select +
  per-folder loop) is a small extension on top of `workflow.run`.
- No retry / resume on partial PSCLI failures — rerun the tool; the
  existing `derivatives/` from the prior run is left alone and the map
  push only uploads new files, so partial progress is not lost.
- The bundled `PedQuEST_Pennsieve_V3_research.mmx` is treated as the
  default for all runs. If you want a different one, pass `--mmx` or set
  `mmx_path` in the INI config.
