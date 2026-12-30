from __future__ import annotations

from pathlib import Path

from meshguard.loader import load_asset
from meshguard.models import RuleConfig
from meshguard.rules.rigging import check_rigging
from tests.fixtures import write_glb_fixture


def test_valid_skin_passes(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [
            {"name": "Root", "children": [1, 2]},
            {"name": "Body", "mesh": 0, "skin": 0},
            {"name": "Hips", "children": [3]},
            {"name": "Spine"},
        ]
        gltf["accessors"].append({"componentType": 5126, "count": 2, "type": "MAT4"})
        ibm_idx = len(gltf["accessors"]) - 1
        gltf["skins"] = [
            {
                "name": "Armature",
                "skeleton": 2,
                "joints": [2, 3],
                "inverseBindMatrices": ibm_idx,
            }
        ]

    path = write_glb_fixture(tmp_path / "rig_ok.glb", mutate=_mutate)
    assert check_rigging(load_asset(path), RuleConfig()) == []


def test_mg301_joint_limit_exceeded(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [{"name": f"Bone_{i}"} for i in range(70)]
        gltf["scenes"] = [{"nodes": [0]}]
        gltf["skins"] = [{"name": "HeavyRig", "joints": list(range(70))}]

    path = write_glb_fixture(tmp_path / "heavy_rig.glb", mutate=_mutate)
    findings = check_rigging(load_asset(path), RuleConfig(max_joints=64))
    mg301 = [f for f in findings if f.rule_id == "MG301"]
    assert len(mg301) == 1
    assert "70 joints (limit: 64)" in mg301[0].message


def test_mg302_out_of_range_joint_and_skeleton_indices(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["skins"] = [
            {
                "name": "BrokenRig",
                "skeleton": 5,
                "joints": [0, 99, -2],
            }
        ]

    path = write_glb_fixture(tmp_path / "bad_joints.glb", mutate=_mutate)
    findings = check_rigging(load_asset(path), RuleConfig())
    mg302 = [f for f in findings if f.rule_id == "MG302"]
    assert len(mg302) == 3
    paths = {f.path for f in mg302}
    assert "skins[0] (BrokenRig).joints[1]" in paths
    assert "skins[0] (BrokenRig).joints[2]" in paths
    assert "skins[0] (BrokenRig).skeleton" in paths


def test_mg303_inverse_bind_matrices_mismatch_and_wrong_type(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [{"name": "J0"}, {"name": "J1"}, {"name": "J2"}]
        gltf["scenes"] = [{"nodes": [0]}]
        gltf["accessors"].append({"componentType": 5126, "count": 2, "type": "MAT4"})
        wrong_count_idx = len(gltf["accessors"]) - 1
        gltf["accessors"].append({"componentType": 5126, "count": 3, "type": "VEC3"})
        wrong_type_idx = len(gltf["accessors"]) - 1
        gltf["skins"] = [
            {"name": "MismatchCount", "joints": [0, 1, 2], "inverseBindMatrices": wrong_count_idx},
            {"name": "WrongType", "joints": [0, 1, 2], "inverseBindMatrices": wrong_type_idx},
            {"name": "MissingAcc", "joints": [0], "inverseBindMatrices": 999},
        ]

    path = write_glb_fixture(tmp_path / "ibm_mismatch.glb", mutate=_mutate)
    findings = check_rigging(load_asset(path), RuleConfig())
    mg303 = [f for f in findings if f.rule_id == "MG303"]
    assert len(mg303) == 3
    assert any("has 3 joints, but inverseBindMatrices" in f.message for f in mg303)
    assert any("expected 'MAT4'" in f.message for f in mg303)
    assert any("Invalid inverseBindMatrices accessor index 999" in f.message for f in mg303)


def test_mg304_deep_hierarchy_and_cycle_detection(tmp_path: Path) -> None:
    # 1200-node deep chain verifies iterative traversal avoids Python RecursionError.
    def _mutate_deep(gltf: dict, _blob: bytearray) -> None:
        chain_len = 1200
        gltf["nodes"] = [
            {"name": f"N{i}", **({"children": [i + 1]} if i + 1 < chain_len else {})}
            for i in range(chain_len)
        ]
        gltf["scenes"] = [{"nodes": [0]}]

    deep_path = write_glb_fixture(tmp_path / "deep.glb", mutate=_mutate_deep)
    deep_findings = check_rigging(load_asset(deep_path), RuleConfig(max_node_depth=32))
    mg304 = [f for f in deep_findings if f.rule_id == "MG304"]
    assert len(mg304) == 1
    assert mg304[0].details["depth"] == 1200

    # Isolated node cycle (0 -> 1 -> 0).
    def _mutate_cycle(gltf: dict, _blob: bytearray) -> None:
        gltf["nodes"] = [{"name": "A", "children": [1]}, {"name": "B", "children": [0]}]
        gltf["scenes"] = []

    cycle_path = write_glb_fixture(tmp_path / "cycle.glb", mutate=_mutate_cycle)
    cycle_findings = check_rigging(load_asset(cycle_path), RuleConfig())
    assert any(f.rule_id == "MG304" and f.details.get("cycle") is True for f in cycle_findings)
