from pathlib import Path

from processor_mmx.config import (
    BUNDLED_MMX_PATH,
    Config,
    DEFAULT_MMX_PATH,
    DEFAULT_WORKSPACE,
)


def test_config_defaults_are_populated():
    cfg = Config()
    assert cfg.mmx_path == DEFAULT_MMX_PATH
    assert cfg.workspace == DEFAULT_WORKSPACE
    assert cfg.pscli_exe.endswith("PSCLI.exe")


def test_bundled_mmx_file_is_shipped_with_package():
    # The default MMX must exist on disk — otherwise /MMX= is passed to
    # PSCLI with a missing path and the tool silently falls back.
    assert Path(BUNDLED_MMX_PATH).is_file(), (
        f"Bundled MMX missing: {BUNDLED_MMX_PATH}. "
        "Expected processor_mmx/resources/PedQuEST_Pennsieve_V3_research.mmx "
        "to ship with the package."
    )
    assert DEFAULT_MMX_PATH == BUNDLED_MMX_PATH


def test_config_load_reads_ini(tmp_path: Path):
    path = tmp_path / "config.ini"
    path.write_text(
        "[default]\n"
        "workspace = D:/mydata\n"
        "mmx_path = D:/mmx/custom.MMX\n"
        "profile_name = prod\n"
    )

    cfg = Config.load(str(path))
    assert cfg.workspace == "D:/mydata"
    assert cfg.mmx_path == "D:/mmx/custom.MMX"
    assert cfg.profile_name == "prod"


def test_config_load_missing_file_keeps_defaults(tmp_path: Path):
    cfg = Config.load(str(tmp_path / "nope.ini"))
    assert cfg.workspace == DEFAULT_WORKSPACE


def test_apply_overrides_skips_none(tmp_path: Path):
    cfg = Config()
    original_mmx = cfg.mmx_path
    cfg.apply_overrides(workspace="D:/new", mmx_path=None)
    assert cfg.workspace == "D:/new"
    assert cfg.mmx_path == original_mmx


def test_apply_overrides_rejects_unknown_field():
    cfg = Config()
    try:
        cfg.apply_overrides(bogus="x")
    except AttributeError:
        return
    raise AssertionError("expected AttributeError for unknown field")
