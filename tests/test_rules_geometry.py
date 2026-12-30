from __future__ import annotations

from pathlib import Path

from meshguard.engine import validate_file
from meshguard.loader import load_asset
from meshguard.models import RuleConfig
from meshguard.rules.geometry import (
    MODE_LINES,
    MODE_POINTS,
    MODE_TRIANGLE_FAN,
    MODE_TRIANGLE_STRIP,
    MODE_TRIANGLES,
    check_geometry,
    compute_primitive_triangles,
)
from tests.fixtures import write_glb_fixture


def test_primitive_triangle_formulas() -> None:
    assert compute_primitive_triangles(MODE_TRIANGLES, 9) == 3
    assert compute_primitive_triangles(MODE_TRIANGLES, 2) == 0
    assert compute_primitive_triangles(MODE_TRIANGLE_STRIP, 6) == 4
    assert compute_primitive_triangles(MODE_TRIANGLE_STRIP, 2) == 0
    assert compute_primitive_triangles(MODE_TRIANGLE_FAN, 5) == 3
    assert compute_primitive_triangles(MODE_LINES, 100) == 0
    assert compute_primitive_triangles(MODE_POINTS, 100) == 0


def test_valid_geometry_passes_cleanly(tmp_path: Path) -> None:
    path = write_glb_fixture(tmp_path / "clean.glb", num_triangles=4)
    result = validate_file(path, RuleConfig())
    assert result.findings == []
    assert result.stats["triangles"] == 4
    assert result.stats["vertices"] == 3


def test_mg101_triangle_and_vertex_budget(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        # Non-indexed triangle strip with 20 vertices -> 18 triangles.
        gltf["accessors"][0]["count"] = 20
        del gltf["meshes"][0]["primitives"][0]["indices"]
        gltf["meshes"][0]["primitives"][0]["mode"] = MODE_TRIANGLE_STRIP

    path = write_glb_fixture(tmp_path / "budget.glb", mutate=_mutate)
    config = RuleConfig(max_triangles=10, max_vertices=15, max_mesh_triangles=12)
    findings = check_geometry(load_asset(path), config)
    mg101 = [f for f in findings if f.rule_id == "MG101"]
    assert len(mg101) == 3
    messages = " ".join(f.message for f in mg101)
    assert "18 triangles" in messages
    assert "20 vertices" in messages


def test_mg102_missing_normal_and_texcoord(tmp_path: Path) -> None:
    path = write_glb_fixture(
        tmp_path / "no_attrs.glb",
        include_normals=False,
        include_texcoords=False,
    )
    findings = check_geometry(load_asset(path), RuleConfig())
    mg102 = [f for f in findings if f.rule_id == "MG102"]
    assert len(mg102) == 1
    assert mg102[0].details["missing"] == ["NORMAL", "TEXCOORD_0"]

    relaxed = RuleConfig(require_normals=False, require_texcoord_0=False)
    assert [f for f in check_geometry(load_asset(path), relaxed) if f.rule_id == "MG102"] == []


def test_mg102_skipped_for_line_primitives(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["meshes"][0]["primitives"][0]["mode"] = MODE_LINES

    path = write_glb_fixture(
        tmp_path / "lines.glb",
        include_normals=False,
        include_texcoords=False,
        mutate=_mutate,
    )
    findings = check_geometry(load_asset(path), RuleConfig())
    assert [f for f in findings if f.rule_id == "MG102"] == []


def test_mg103_empty_mesh_and_empty_primitives(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["meshes"].append({"name": "EmptyMesh", "primitives": []})
        gltf["meshes"].append({"name": "NoPosMesh", "primitives": [{"attributes": {"NORMAL": 1}}]})
        # Primitive with valid POSITION but only 2 indices in TRIANGLES mode -> 0 triangles.
        gltf["accessors"].append({"componentType": 5123, "count": 2, "type": "SCALAR"})
        gltf["meshes"].append(
            {
                "name": "DegenerateMesh",
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                        "indices": len(gltf["accessors"]) - 1,
                        "mode": MODE_TRIANGLES,
                    }
                ],
            }
        )

    path = write_glb_fixture(tmp_path / "empty.glb", mutate=_mutate)
    findings = check_geometry(load_asset(path), RuleConfig())
    mg103 = [f for f in findings if f.rule_id == "MG103"]
    assert len(mg103) == 3
    assert any("no primitives" in f.message for f in mg103)
    assert any("missing required POSITION" in f.message for f in mg103)
    assert any("produces 0 triangles" in f.message for f in mg103)


def test_mg104_invalid_accessor_indices(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        prim = gltf["meshes"][0]["primitives"][0]
        prim["attributes"]["POSITION"] = 99
        prim["indices"] = -1
        prim["targets"] = [{"POSITION": True}]
        gltf["animations"] = [{"samplers": [{"input": 42, "output": 0}]}]

    path = write_glb_fixture(tmp_path / "bad_acc.glb", mutate=_mutate)
    findings = check_geometry(load_asset(path), RuleConfig())
    mg104 = [f for f in findings if f.rule_id == "MG104"]
    assert len(mg104) == 4
    paths = {f.path for f in mg104}
    assert any(p.endswith(".attributes.POSITION") for p in paths)
    assert any(p.endswith(".indices") for p in paths)
    assert any(".targets[0].POSITION" in p for p in paths)
    assert "animations[0].samplers[0].input" in paths
