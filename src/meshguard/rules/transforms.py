from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from meshguard.models import AssetDocument, Finding, RuleConfig, Severity

_TRANSFORM_EXPECTED_LENGTHS: dict[str, int] = {
    "translation": 3,
    "rotation": 4,
    "scale": 3,
    "matrix": 16,
}


def _node_label(index: int, node: dict[str, Any]) -> str:
    name = node.get("name")
    if isinstance(name, str) and name:
        return f"nodes[{index}] ({name})"
    return f"nodes[{index}]"


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _det4x4(m: Sequence[float]) -> float:
    """Compute exact 4x4 matrix determinant using 2x2 Laplace expansion.

    glTF stores matrices in column-major order; det(M) == det(M^T), so grouping
    into four 4-element slices yields the exact determinant directly.
    """
    s0 = m[0] * m[5] - m[4] * m[1]
    s1 = m[0] * m[6] - m[4] * m[2]
    s2 = m[0] * m[7] - m[4] * m[3]
    s3 = m[1] * m[6] - m[5] * m[2]
    s4 = m[1] * m[7] - m[5] * m[3]
    s5 = m[2] * m[7] - m[6] * m[3]

    c5 = m[10] * m[15] - m[14] * m[11]
    c4 = m[9] * m[15] - m[13] * m[11]
    c3 = m[9] * m[14] - m[13] * m[10]
    c2 = m[8] * m[15] - m[12] * m[11]
    c1 = m[8] * m[14] - m[12] * m[10]
    c0 = m[8] * m[13] - m[12] * m[9]

    return s0 * c5 - s1 * c4 + s2 * c3 + s3 * c2 - s4 * c1 + s5 * c0


def _matrix_basis_scales(m: Sequence[float]) -> tuple[float, float, float]:
    """Return norms of the upper-left 3x3 column basis vectors."""
    sx = math.sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2])
    sy = math.sqrt(m[4] * m[4] + m[5] * m[5] + m[6] * m[6])
    sz = math.sqrt(m[8] * m[8] + m[9] * m[9] + m[10] * m[10])
    return sx, sy, sz


def _find_root_nodes(data: dict[str, Any], node_count: int) -> set[int]:
    roots: set[int] = set()
    scenes = data.get("scenes")
    if isinstance(scenes, list):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            scene_nodes = scene.get("nodes")
            if not isinstance(scene_nodes, list):
                continue
            for idx in scene_nodes:
                if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < node_count:
                    roots.add(idx)

    if roots:
        return roots

    # Fallback when scenes are omitted: nodes not referenced as a child of another node.
    children_set: set[int] = set()
    nodes = data.get("nodes")
    if isinstance(nodes, list):
        for node in nodes:
            if not isinstance(node, dict):
                continue
            children = node.get("children")
            if not isinstance(children, list):
                continue
            for child in children:
                if (
                    isinstance(child, int)
                    and not isinstance(child, bool)
                    and 0 <= child < node_count
                ):
                    children_set.add(child)

    return {idx for idx in range(node_count) if idx not in children_set}


def _find_skin_joints(data: dict[str, Any]) -> set[int]:
    joint_indices: set[int] = set()
    skins = data.get("skins")
    if not isinstance(skins, list):
        return joint_indices
    for skin in skins:
        if not isinstance(skin, dict):
            continue
        joints = skin.get("joints")
        if not isinstance(joints, list):
            continue
        for idx in joints:
            if isinstance(idx, int) and not isinstance(idx, bool):
                joint_indices.add(idx)
    return joint_indices


def check_transforms(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    data = asset.data
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return findings

    root_nodes = _find_root_nodes(data, len(nodes))
    skin_joints = _find_skin_joints(data)

    for node_idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            continue

        node_path = _node_label(node_idx, node)
        valid_arrays: dict[str, list[float]] = {}

        # MG204: detect NaN/Inf or invalid transform arrays before numeric checks.
        for prop, expected_len in _TRANSFORM_EXPECTED_LENGTHS.items():
            if prop not in node:
                continue
            raw_values = node[prop]
            if not isinstance(raw_values, list) or len(raw_values) != expected_len:
                if config.is_enabled("MG204"):
                    findings.append(
                        Finding(
                            rule_id="MG204",
                            severity=config.severity_for("MG204", Severity.ERROR),
                            path=f"{node_path}.{prop}",
                            message=(
                                f"Transform '{prop}' must be a {expected_len}-element numeric array"
                            ),
                            details={"property": prop, "expected_length": expected_len},
                        )
                    )
                continue

            bad_indices = [i for i, val in enumerate(raw_values) if not _is_finite_number(val)]
            if bad_indices:
                if config.is_enabled("MG204"):
                    bad_repr = [repr(raw_values[i]) for i in bad_indices]
                    findings.append(
                        Finding(
                            rule_id="MG204",
                            severity=config.severity_for("MG204", Severity.ERROR),
                            path=f"{node_path}.{prop}",
                            message=(
                                f"Non-finite or non-numeric value in '{prop}' at index "
                                f"{bad_indices}: {', '.join(bad_repr)}"
                            ),
                            details={"property": prop, "indices": bad_indices},
                        )
                    )
                continue

            valid_arrays[prop] = [float(val) for val in raw_values]

        scale = valid_arrays.get("scale")
        matrix = valid_arrays.get("matrix")
        is_root = node_idx in root_nodes
        is_mesh_or_skinned = (
            "mesh" in node or "skin" in node or node_idx in skin_joints
        )

        # MG203: negative scale or negative 4x4 matrix determinant (winding/normal inversion).
        if config.is_enabled("MG203"):
            if scale is not None and any(s < 0.0 for s in scale):
                product = scale[0] * scale[1] * scale[2]
                effect = (
                    "flips winding and inverts normals"
                    if product < 0.0
                    else "uses negative scale axes"
                )
                findings.append(
                    Finding(
                        rule_id="MG203",
                        severity=config.severity_for("MG203", Severity.ERROR),
                        path=node_path,
                        message=(
                            f"Negative scale [{scale[0]:.4g}, {scale[1]:.4g}, {scale[2]:.4g}] "
                            f"{effect}"
                        ),
                        details={"scale": scale, "determinant_sign": -1 if product < 0.0 else 1},
                    )
                )
            if matrix is not None:
                det = _det4x4(matrix)
                if math.isfinite(det) and det < 0.0:
                    findings.append(
                        Finding(
                            rule_id="MG203",
                            severity=config.severity_for("MG203", Severity.ERROR),
                            path=node_path,
                            message=(
                                f"Negative 4x4 matrix determinant ({det:.6g}) "
                                "flips winding and inverts normals"
                            ),
                            details={"determinant": det},
                        )
                    )

        # Extract effective axis scale magnitudes for MG201 and MG202.
        effective_scale: tuple[float, float, float] | None = None
        if scale is not None:
            effective_scale = (scale[0], scale[1], scale[2])
        elif matrix is not None:
            effective_scale = _matrix_basis_scales(matrix)

        if effective_scale is None:
            continue

        sx, sy, sz = effective_scale

        # MG201: unapplied non-identity root scale.
        if is_root and config.check_root_scale and config.is_enabled("MG201"):
            tol = config.scale_tolerance
            if any(abs(s - 1.0) > tol for s in (sx, sy, sz)):
                findings.append(
                    Finding(
                        rule_id="MG201",
                        severity=config.severity_for("MG201", Severity.WARNING),
                        path=node_path,
                        message=(
                            f"Unapplied non-identity root scale "
                            f"[{sx:.4g}, {sy:.4g}, {sz:.4g}] (expected [1, 1, 1])"
                        ),
                        details={"scale": [sx, sy, sz]},
                    )
                )

        # MG202: non-uniform scale on mesh or skinned nodes.
        if is_mesh_or_skinned and config.is_enabled("MG202"):
            mags = (abs(sx), abs(sy), abs(sz))
            max_mag = max(mags)
            min_mag = min(mags)
            tol = config.non_uniform_scale_tolerance * max(1.0, max_mag)
            if (max_mag - min_mag) > tol:
                findings.append(
                    Finding(
                        rule_id="MG202",
                        severity=config.severity_for("MG202", Severity.WARNING),
                        path=node_path,
                        message=(
                            f"Non-uniform scale [{sx:.4g}, {sy:.4g}, {sz:.4g}] "
                            "on mesh or skinned node"
                        ),
                        details={"scale": [sx, sy, sz]},
                    )
                )

    return findings
