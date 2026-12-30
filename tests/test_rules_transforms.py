from __future__ import annotations

import json
import math
from pathlib import Path

from meshguard.loader import load_asset
from meshguard.models import RuleConfig
from meshguard.rules.transforms import _det4x4, check_transforms
from tests.fixtures import write_glb_fixture, write_gltf_fixture


def test_det4x4_known_matrices() -> None:
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    assert math.isclose(_det4x4(identity), 1.0)

    # Column-major reflection on X axis with translation (5, -2, 3) in column 3.
    reflected = [-1, 0, 0, 0, 0, 2, 0, 0, 0, 0, 3, 0, 5, -2, 3, 1]
    assert math.isclose(_det4x4(reflected), -6.0)

    # 90-degree rotation about Z axis (column-major): det = +1.
    rot_z = [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 10, 20, 30, 1]
    assert math.isclose(_det4x4(rot_z), 1.0)


def test_mg201_unapplied_root_scale(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"][0]["scale"] = [0.01, 0.01, 0.01]

    path = write_glb_fixture(tmp_path / "root_scale.glb", mutate=_mutate)
    findings = check_transforms(load_asset(path), RuleConfig())
    ids = [f.rule_id for f in findings]
    assert ids == ["MG201"]


def test_mg202_non_uniform_scale_on_mesh_and_joint_nodes(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [
            {"name": "Root", "children": [1, 2, 3]},
            {"name": "StretchedMesh", "mesh": 0, "scale": [1.0, 2.5, 1.0]},
            {"name": "HelperEmpty", "scale": [1.0, 3.0, 1.0]},
            {
                "name": "StretchedJoint",
                "matrix": [2, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            },
        ]
        gltf["skins"] = [{"joints": [3]}]

    path = write_glb_fixture(tmp_path / "non_uniform.glb", mutate=_mutate)
    findings = check_transforms(load_asset(path), RuleConfig())
    mg202 = [f for f in findings if f.rule_id == "MG202"]
    assert len(mg202) == 2
    paths = {f.path for f in mg202}
    assert "nodes[1] (StretchedMesh)" in paths
    assert "nodes[3] (StretchedJoint)" in paths
    assert "nodes[2] (HelperEmpty)" not in paths


def test_mg203_negative_scale_and_negative_matrix_determinant(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [
            {"name": "Root", "children": [1, 2]},
            {"name": "MirroredTRS", "mesh": 0, "scale": [-1.0, 1.0, 1.0]},
            {
                "name": "MirroredMat",
                "mesh": 0,
                "matrix": [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            },
        ]

    path = write_glb_fixture(tmp_path / "negative.glb", mutate=_mutate)
    findings = check_transforms(load_asset(path), RuleConfig())
    mg203 = [f for f in findings if f.rule_id == "MG203"]
    assert len(mg203) == 2
    assert any("MirroredTRS" in f.path and "inverts normals" in f.message for f in mg203)
    assert any("MirroredMat" in f.path and "determinant (-1)" in f.message for f in mg203)


def test_mg204_nan_and_inf_in_transforms(tmp_path: Path) -> None:
    gltf_path = write_gltf_fixture(tmp_path / "nonfinite.gltf")
    data = json.loads(gltf_path.read_text(encoding="utf-8"))
    data["nodes"] = [
        {
            "name": "Root",
            "translation": [0.0, float("nan"), 0.0],
            "scale": [1.0, float("inf"), 1.0],
        },
        {
            "name": "BadMatrix",
            "matrix": [1, 0, 0, 0, 0, float("-inf"), 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
        },
        {"name": "ShortRot", "rotation": [0.0, 0.0, 1.0]},
    ]
    # Write literal NaN / Infinity tokens (as emitted by unguarded exporters).
    gltf_path.write_text(json.dumps(data, allow_nan=True), encoding="utf-8")

    findings = check_transforms(load_asset(gltf_path), RuleConfig())
    mg204 = [f for f in findings if f.rule_id == "MG204"]
    assert len(mg204) == 4
    # Ensure downstream rules did not emit spurious findings on the NaN/Inf arrays.
    assert all(f.rule_id == "MG204" for f in findings)
