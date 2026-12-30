from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from meshguard import __version__
from meshguard.cli import main
from tests.fixtures import write_glb_fixture, write_gltf_fixture


def test_cli_clean_asset_returns_zero(tmp_path: Path, capsys) -> None:
    asset = write_glb_fixture(tmp_path / "ok.glb")
    code = main([str(asset)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Checked 1 file: 0 errors, 0 warnings, 0 info" in out


def test_cli_fail_on_warning_vs_error(tmp_path: Path, capsys) -> None:
    # Missing TEXCOORD_0 is a warning by default.
    asset = write_glb_fixture(tmp_path / "warn.glb", include_texcoords=False)

    assert main([str(asset), "--fail-on", "error"]) == 0
    capsys.readouterr()

    assert main([str(asset), "--fail-on", "warning"]) == 1
    out = capsys.readouterr().out
    assert "MG102" in out


def test_cli_preset_threshold_shift(tmp_path: Path, capsys) -> None:
    # 30,000 triangles passes 'default' (100k) and 'webgl' (50k), fails 'mobile' (25k).
    asset = write_glb_fixture(tmp_path / "mid.glb", num_triangles=30_000)

    assert main([str(asset), "--preset", "default", "--fail-on", "warning"]) == 0
    capsys.readouterr()

    assert main([str(asset), "--preset", "mobile", "--fail-on", "warning"]) == 1
    out = capsys.readouterr().out
    assert "MG101" in out


def test_cli_config_override_and_formats(tmp_path: Path, capsys) -> None:
    asset = write_gltf_fixture(tmp_path / "asset.gltf", include_texcoords=False)
    cfg = tmp_path / "custom.toml"
    cfg.write_text("[thresholds]\nrequire_texcoord_0 = false\n", encoding="utf-8")

    assert main([str(asset), "--config", str(cfg), "--fail-on", "warning"]) == 0
    capsys.readouterr()

    assert main([str(asset), "--format", "json"]) == 0
    parsed_json = json.loads(capsys.readouterr().out)
    assert parsed_json["summary"]["warnings"] == 1

    assert main([str(asset), "--format", "sarif"]) == 0
    parsed_sarif = json.loads(capsys.readouterr().out)
    assert parsed_sarif["version"] == "2.1.0"
    assert len(parsed_sarif["runs"][0]["results"]) == 1


def test_cli_directory_scan_and_exit_code_2_errors(tmp_path: Path, capsys) -> None:
    assets_dir = tmp_path / "assets"
    write_glb_fixture(assets_dir / "a.glb")
    write_gltf_fixture(assets_dir / "sub" / "b.gltf")

    assert main([str(assets_dir)]) == 0
    assert "Checked 2 files" in capsys.readouterr().out

    # Missing file -> exit 2.
    assert main([str(tmp_path / "nope.glb")]) == 2
    assert "error:" in capsys.readouterr().err

    # Corrupt GLB -> exit 2.
    corrupt = tmp_path / "corrupt.glb"
    corrupt.write_bytes(b"NOT_A_GLB_FILE!!")
    assert main([str(corrupt)]) == 2
    assert "Invalid GLB magic" in capsys.readouterr().err

    # Missing explicit config -> exit 2.
    assert main([str(assets_dir / "a.glb"), "--config", str(tmp_path / "missing.toml")]) == 2
    assert "Config file not found" in capsys.readouterr().err


def test_cli_version_and_module_entrypoint(tmp_path: Path, capsys) -> None:
    assert main(["--version"]) == 0
    assert f"meshguard {__version__}" in capsys.readouterr().out

    asset = write_glb_fixture(tmp_path / "subproc.glb")
    proc = subprocess.run(
        [sys.executable, "-m", "meshguard", str(asset), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["summary"]["files_checked"] == 1
