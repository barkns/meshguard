from __future__ import annotations

import json
from pathlib import Path

from meshguard.engine import validate_paths
from meshguard.models import RuleConfig
from meshguard.reporters import SARIF_SCHEMA, SARIF_VERSION, format_json, format_sarif, format_text
from meshguard.rules import RULE_REGISTRY
from tests.fixtures import write_glb_fixture


def _build_mixed_report(tmp_path: Path):
    write_glb_fixture(tmp_path / "clean.glb")

    def _break(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"][0]["scale"] = [-1.0, 2.0, 1.0]

    write_glb_fixture(
        tmp_path / "nested" / "broken asset.glb",
        include_texcoords=False,
        mutate=_break,
    )
    return validate_paths([tmp_path], RuleConfig(), cwd=tmp_path)


def test_text_reporter_and_quiet_mode(tmp_path: Path) -> None:
    report = _build_mixed_report(tmp_path)
    text = format_text(report, quiet=False)
    assert "nested/broken asset.glb" in text
    assert "MG203" in text
    assert "MG102" in text
    assert "Checked 2 files: 1 error, 3 warnings, 0 info" in text

    quiet_text = format_text(report, quiet=True)
    assert "MG203" in quiet_text
    assert "Checked 2 files" not in quiet_text

    clean_report = validate_paths([tmp_path / "clean.glb"], RuleConfig(), cwd=tmp_path)
    assert format_text(clean_report, quiet=True) == ""
    assert "Checked 1 file: 0 errors, 0 warnings, 0 info" in format_text(clean_report)


def test_json_reporter_structure(tmp_path: Path) -> None:
    report = _build_mixed_report(tmp_path)
    payload = json.loads(format_json(report))
    assert payload["tool"] == "meshguard"
    assert payload["preset"] == "default"
    assert payload["summary"] == {
        "files_checked": 2,
        "files_with_findings": 1,
        "errors": 1,
        "warnings": 3,
        "info": 0,
    }
    assert len(payload["files"]) == 2
    broken = next(f for f in payload["files"] if f["path"].endswith("broken asset.glb"))
    assert broken["format"] == "glb"
    assert broken["stats"]["triangles"] == 2
    assert {item["rule_id"] for item in broken["findings"]} == {"MG102", "MG201", "MG202", "MG203"}


def test_sarif_reporter_structure(tmp_path: Path) -> None:
    report = _build_mixed_report(tmp_path)
    sarif = json.loads(format_sarif(report))
    assert sarif["$schema"] == SARIF_SCHEMA
    assert sarif["version"] == SARIF_VERSION
    assert len(sarif["runs"]) == 1

    run = sarif["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "meshguard"
    assert len(driver["rules"]) == len(RULE_REGISTRY)

    results = run["results"]
    assert len(results) == 4
    first = results[0]
    assert first["ruleId"] == "MG203"
    assert first["level"] == "error"
    uri = first["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "nested/broken%20asset.glb"
    assert "\\" not in uri
    logical_loc = first["locations"][0]["logicalLocations"][0]
    assert logical_loc["fullyQualifiedName"] == "nodes[0] (RootMesh)"
    assert "meshguard/v1" in first["partialFingerprints"]
