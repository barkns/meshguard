from __future__ import annotations

import sys
from pathlib import Path

import pytest

from meshguard.models import ConfigError, Severity
from meshguard.presets import (
    PRESET_NAMES,
    _parse_toml_fallback,
    get_preset,
    load_config,
)


def test_all_builtin_presets_load() -> None:
    configs = {name: get_preset(name) for name in PRESET_NAMES}
    assert configs["default"].max_triangles > configs["webgl"].max_triangles
    assert configs["webgl"].max_triangles > configs["mobile"].max_triangles
    assert configs["mobile"].max_joints == 48
    assert configs["strict"].severity_for("MG101", Severity.WARNING) == Severity.ERROR
    assert configs["strict"].severity_for("MG404", Severity.WARNING) == Severity.ERROR


def test_unknown_preset_raises() -> None:
    with pytest.raises(ConfigError, match="Unknown preset"):
        get_preset("cinematic")


def test_meshguard_toml_overrides_and_precedence(tmp_path: Path) -> None:
    cfg = tmp_path / "meshguard.toml"
    cfg.write_text(
        """
# Project asset validation limits
preset = "webgl"

[thresholds]
max_triangles = 12_500
max_mesh_triangles = 8000
require_texcoord_0 = false
scale_tolerance = 1e-3

[rules]
disabled = ["MG404"]

[rules.severity]
MG101 = "error"
MG201 = "info"
""".strip(),
        encoding="utf-8",
    )

    # Auto-discovered from cwd.
    loaded = load_config(cwd=tmp_path)
    assert loaded.preset == "webgl"
    assert loaded.max_triangles == 12_500
    assert loaded.max_mesh_triangles == 8000
    assert loaded.max_joints == 64  # Inherited from webgl preset.
    assert loaded.require_texcoord_0 is False
    assert loaded.scale_tolerance == pytest.approx(1e-3)
    assert not loaded.is_enabled("MG404")
    assert loaded.severity_for("MG101", Severity.WARNING) == Severity.ERROR
    assert loaded.severity_for("MG201", Severity.WARNING) == Severity.INFO

    # Explicit CLI --preset overrides config preset while keeping config overrides.
    with_cli_preset = load_config(preset="mobile", config_path=cfg)
    assert with_cli_preset.preset == "mobile"
    assert with_cli_preset.max_joints == 48  # From mobile preset.
    assert with_cli_preset.max_triangles == 12_500  # Overridden by toml.


def test_config_validation_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Config file not found"):
        load_config(config_path=tmp_path / "missing.toml")

    bad_key = tmp_path / "bad_key.toml"
    bad_key.write_text("[thresholds]\nunknown_limit = 10\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Unknown threshold key"):
        load_config(config_path=bad_key)

    bad_rule = tmp_path / "bad_rule.toml"
    bad_rule.write_text('[rules]\ndisabled = ["MG999"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="Unknown rule ID"):
        load_config(config_path=bad_rule)

    bad_sev = tmp_path / "bad_sev.toml"
    bad_sev.write_text('[rules.severity]\nMG101 = "fatal"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid severity"):
        load_config(config_path=bad_sev)


def test_stdlib_toml_fallback_matches_tomllib() -> None:
    sample = """
# Comment with "quotes" and [brackets]
preset = "strict" # inline comment

[thresholds]
max_triangles = 75_000
scale_tolerance = 1.5e-4
require_normals = true
require_texcoord_0 = false

[rules]
disabled = [
    "MG102", # allow untextured meshes
    'MG404',
]
severity = { MG101 = "error", MG201 = "info" }
"""
    fallback_parsed = _parse_toml_fallback(sample)
    assert fallback_parsed == {
        "preset": "strict",
        "thresholds": {
            "max_triangles": 75000,
            "scale_tolerance": 1.5e-4,
            "require_normals": True,
            "require_texcoord_0": False,
        },
        "rules": {
            "disabled": ["MG102", "MG404"],
            "severity": {"MG101": "error", "MG201": "info"},
        },
    }

    if sys.version_info >= (3, 11):
        import tomllib

        assert fallback_parsed == tomllib.loads(sample)


def test_stdlib_toml_fallback_rejects_invalid_syntax() -> None:
    with pytest.raises(ConfigError):
        _parse_toml_fallback("[unclosed\n")
    with pytest.raises(ConfigError):
        _parse_toml_fallback("not_an_assignment\n")
    with pytest.raises(ConfigError):
        _parse_toml_fallback('a = ["unterminated"\n')
