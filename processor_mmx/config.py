"""Configuration for processor-mmx.

Three layers of config, most-specific wins:
    1. CLI flags (see cli.py)
    2. INI file at --config, or ~/.processor-mmx/config.ini if present
    3. Hard-coded defaults below.
"""

from __future__ import annotations

import configparser
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Optional

# The MMX shipped alongside the package. Works both when running from source
# and when installed via pip (package-data ships the file under the same
# relative path inside the installed processor_mmx/ directory).
_BUNDLED_MMX_FILENAME = "PedQuEST_Pennsieve_V3_research.mmx"
BUNDLED_MMX_PATH = str(Path(__file__).parent / "resources" / _BUNDLED_MMX_FILENAME)

DEFAULT_PSCLI_DIR = r"C:\Program Files (x86)\Persyst\Insight"
DEFAULT_MMX_PATH = BUNDLED_MMX_PATH
DEFAULT_WORKSPACE = r"C:\pennsieve_workspace"
DEFAULT_AGENT_TARGET = "localhost:9000"
DEFAULT_DERIVATIVES_FOLDER = "derivatives"
DEFAULT_FILE_TYPE = "PersystLayout"
DEFAULT_CONFIG_PATH = Path.home() / ".processor-mmx" / "config.ini"


@dataclass
class Config:
    pscli_dir: str = DEFAULT_PSCLI_DIR
    mmx_path: str = DEFAULT_MMX_PATH
    workspace: str = DEFAULT_WORKSPACE
    agent_target: str = DEFAULT_AGENT_TARGET
    derivatives_folder: str = DEFAULT_DERIVATIVES_FOLDER
    file_type: str = DEFAULT_FILE_TYPE
    profile_name: Optional[str] = None
    dataset_id: Optional[str] = None

    @property
    def pscli_exe(self) -> str:
        return str(Path(self.pscli_dir) / "PSCLI.exe")

    @classmethod
    def load(cls, path: Optional[str] = None) -> "Config":
        cfg = cls()
        config_path = Path(path) if path else DEFAULT_CONFIG_PATH
        if not config_path.is_file():
            return cfg

        parser = configparser.ConfigParser()
        parser.read(config_path)
        if not parser.has_section("default"):
            return cfg

        section = parser["default"]
        for f in fields(cls):
            if f.name in section:
                value = section.get(f.name)
                # Treat empty strings as "not set" to preserve dataclass defaults.
                if value == "":
                    continue
                setattr(cfg, f.name, value)
        return cfg

    def apply_overrides(self, **kwargs) -> None:
        """Apply non-None overrides (typically from CLI args)."""
        for key, value in kwargs.items():
            if value is None:
                continue
            if not hasattr(self, key):
                raise AttributeError(f"Unknown config field: {key}")
            setattr(self, key, value)
