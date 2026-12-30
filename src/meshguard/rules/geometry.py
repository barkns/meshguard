from __future__ import annotations

from typing import Any

from meshguard.models import AssetDocument, Finding, RuleConfig, Severity

# glTF 2.0 primitive rendering modes (default is 4 = TRIANGLES).
MODE_POINTS = 0
MODE_LINES = 1
MODE_LINE_LOOP = 2
MODE_LINE_STRIP = 3
MODE_TRIANGLES = 4
MODE_TRIANGLE_STRIP = 5
MODE_TRIANGLE_FAN = 6

SURFACE_MODES = frozenset({MODE_TRIANGLES, MODE_TRIANGLE_STRIP, MODE_TRIANGLE_FAN})


def _is_valid_index(value: Any, length: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < length


def _is_valid_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _mesh_label(index: int, mesh: dict[str, Any]) -> str:
    name = mesh.get("name")
    if isinstance(name, str) and name:
        return f"meshes[{index}] ({name})"
    return f"meshes[{index}]"


def compute_primitive_triangles(mode: int, element_count: int) -> int:
    """Return triangle count for a glTF 2.0 primitive mode and index/vertex count."""
    if element_count <= 0:
        return 0
    if mode == MODE_TRIANGLES:
        return element_count // 3
    # Triangle strips and fans form one triangle for every vertex after the first two.
    if mode in (MODE_TRIANGLE_STRIP, MODE_TRIANGLE_FAN):
        return max(0, element_count - 2)
    return 0


def compute_geometry_stats(data: dict[str, Any]) -> dict[str, int]:
    """Compute basic geometry and scene counts for a parsed glTF document."""
    accessors = data.get("accessors")
    accessor_list = accessors if isinstance(accessors, list) else []
    meshes = data.get("meshes")
    mesh_list = meshes if isinstance(meshes, list) else []

    total_triangles = 0
    total_vertices = 0

    for mesh in mesh_list:
        if not isinstance(mesh, dict):
            continue
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list):
            continue
        for primitive in primitives:
            if not isinstance(primitive, dict):
                continue
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict):
                continue
            pos_idx = attributes.get("POSITION")
            pos_count = 0
            if _is_valid_index(pos_idx, len(accessor_list)):
                pos_acc = accessor_list[pos_idx]
                if isinstance(pos_acc, dict) and _is_valid_count(pos_acc.get("count")):
                    pos_count = pos_acc["count"]
                    total_vertices += pos_count

            mode = primitive.get("mode", MODE_TRIANGLES)
            if not isinstance(mode, int) or isinstance(mode, bool):
                continue

            if "indices" in primitive and primitive["indices"] is not None:
                idx_acc_idx = primitive["indices"]
                if not _is_valid_index(idx_acc_idx, len(accessor_list)):
                    continue
                idx_acc = accessor_list[idx_acc_idx]
                if not isinstance(idx_acc, dict) or not _is_valid_count(idx_acc.get("count")):
                    continue
                element_count = idx_acc["count"]
            else:
                element_count = pos_count

            total_triangles += compute_primitive_triangles(mode, element_count)

    def _safe_len(key: str) -> int:
        value = data.get(key)
        return len(value) if isinstance(value, list) else 0

    return {
        "triangles": total_triangles,
        "vertices": total_vertices,
        "meshes": len(mesh_list),
        "nodes": _safe_len("nodes"),
        "skins": _safe_len("skins"),
        "images": _safe_len("images"),
        "buffers": _safe_len("buffers"),
    }


def check_geometry(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    data = asset.data
    meshes = data.get("meshes")
    accessors = data.get("accessors")
    accessor_list = accessors if isinstance(accessors, list) else []
    accessor_count = len(accessor_list)

    if isinstance(meshes, list):
        total_triangles = 0
        total_vertices = 0

        for mesh_idx, mesh in enumerate(meshes):
            if not isinstance(mesh, dict):
                if config.is_enabled("MG103"):
                    findings.append(
                        Finding(
                            rule_id="MG103",
                            severity=config.severity_for("MG103", Severity.ERROR),
                            path=f"meshes[{mesh_idx}]",
                            message="Mesh entry is not a valid object",
                        )
                    )
                continue

            mesh_path = _mesh_label(mesh_idx, mesh)
            primitives = mesh.get("primitives")
            if not isinstance(primitives, list) or len(primitives) == 0:
                if config.is_enabled("MG103"):
                    findings.append(
                        Finding(
                            rule_id="MG103",
                            severity=config.severity_for("MG103", Severity.ERROR),
                            path=mesh_path,
                            message="Mesh has no primitives",
                        )
                    )
                continue

            mesh_triangles = 0

            for prim_idx, primitive in enumerate(primitives):
                prim_path = f"{mesh_path}.primitives[{prim_idx}]"
                if not isinstance(primitive, dict):
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message="Primitive entry is not a valid object",
                            )
                        )
                    continue

                attributes = primitive.get("attributes")
                if not isinstance(attributes, dict) or len(attributes) == 0:
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message="Primitive has no vertex attributes",
                            )
                        )
                    continue

                # MG104: validate accessor indices in attributes, indices, and morph targets.
                invalid_pos = False
                for attr_name, acc_idx in attributes.items():
                    if not _is_valid_index(acc_idx, accessor_count):
                        if attr_name == "POSITION":
                            invalid_pos = True
                        if config.is_enabled("MG104"):
                            findings.append(
                                Finding(
                                    rule_id="MG104",
                                    severity=config.severity_for("MG104", Severity.ERROR),
                                    path=f"{prim_path}.attributes.{attr_name}",
                                    message=(
                                        f"Invalid accessor index {acc_idx!r} "
                                        f"(accessors count: {accessor_count})"
                                    ),
                                    details={"accessor_index": acc_idx, "count": accessor_count},
                                )
                            )
                    else:
                        acc = accessor_list[acc_idx]
                        if not isinstance(acc, dict) or not _is_valid_count(acc.get("count")):
                            if attr_name == "POSITION":
                                invalid_pos = True
                            if config.is_enabled("MG104"):
                                findings.append(
                                    Finding(
                                        rule_id="MG104",
                                        severity=config.severity_for("MG104", Severity.ERROR),
                                        path=f"{prim_path}.attributes.{attr_name}",
                                        message=f"Accessor {acc_idx} has an invalid count value",
                                        details={"accessor_index": acc_idx},
                                    )
                                )

                targets = primitive.get("targets")
                if isinstance(targets, list):
                    for target_idx, target in enumerate(targets):
                        if not isinstance(target, dict):
                            continue
                        for attr_name, acc_idx in target.items():
                            if not _is_valid_index(acc_idx, accessor_count) and config.is_enabled(
                                "MG104"
                            ):
                                findings.append(
                                    Finding(
                                        rule_id="MG104",
                                        severity=config.severity_for("MG104", Severity.ERROR),
                                        path=f"{prim_path}.targets[{target_idx}].{attr_name}",
                                        message=(
                                            f"Invalid morph target accessor index {acc_idx!r} "
                                            f"(accessors count: {accessor_count})"
                                        ),
                                        details={
                                            "accessor_index": acc_idx,
                                            "count": accessor_count,
                                        },
                                    )
                                )

                has_indices = "indices" in primitive and primitive["indices"] is not None
                indices_count: int | None = None
                invalid_indices = False
                if has_indices:
                    idx_acc_idx = primitive["indices"]
                    if not _is_valid_index(idx_acc_idx, accessor_count):
                        invalid_indices = True
                        if config.is_enabled("MG104"):
                            findings.append(
                                Finding(
                                    rule_id="MG104",
                                    severity=config.severity_for("MG104", Severity.ERROR),
                                    path=f"{prim_path}.indices",
                                    message=(
                                        f"Invalid indices accessor index {idx_acc_idx!r} "
                                        f"(accessors count: {accessor_count})"
                                    ),
                                    details={
                                        "accessor_index": idx_acc_idx,
                                        "count": accessor_count,
                                    },
                                )
                            )
                    else:
                        idx_acc = accessor_list[idx_acc_idx]
                        if not isinstance(idx_acc, dict) or not _is_valid_count(
                            idx_acc.get("count")
                        ):
                            invalid_indices = True
                            if config.is_enabled("MG104"):
                                findings.append(
                                    Finding(
                                        rule_id="MG104",
                                        severity=config.severity_for("MG104", Severity.ERROR),
                                        path=f"{prim_path}.indices",
                                        message=(
                                            f"Indices accessor {idx_acc_idx} has an invalid count"
                                        ),
                                        details={"accessor_index": idx_acc_idx},
                                    )
                                )
                        else:
                            indices_count = idx_acc["count"]

                if "POSITION" not in attributes:
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message="Primitive is missing required POSITION attribute",
                            )
                        )
                    continue

                mode = primitive.get("mode", MODE_TRIANGLES)
                if not isinstance(mode, int) or isinstance(mode, bool):
                    mode = MODE_TRIANGLES

                # MG102: missing NORMAL / TEXCOORD_0 on surface primitives.
                if mode in SURFACE_MODES and config.is_enabled("MG102"):
                    missing_attrs: list[str] = []
                    if config.require_normals and "NORMAL" not in attributes:
                        missing_attrs.append("NORMAL")
                    if config.require_texcoord_0 and "TEXCOORD_0" not in attributes:
                        missing_attrs.append("TEXCOORD_0")
                    if missing_attrs:
                        joined = ", ".join(missing_attrs)
                        findings.append(
                            Finding(
                                rule_id="MG102",
                                severity=config.severity_for("MG102", Severity.WARNING),
                                path=prim_path,
                                message=f"Primitive is missing {joined} attribute",
                                details={"missing": missing_attrs},
                            )
                        )

                if invalid_pos:
                    continue

                pos_count = accessor_list[attributes["POSITION"]]["count"]
                total_vertices += pos_count

                if pos_count == 0:
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message="Primitive POSITION accessor has 0 vertices",
                            )
                        )
                    continue

                if invalid_indices:
                    continue

                element_count = indices_count if indices_count is not None else pos_count
                if indices_count == 0:
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message="Primitive indices accessor has 0 elements",
                            )
                        )
                    continue

                triangles = compute_primitive_triangles(mode, element_count)
                if mode in SURFACE_MODES and triangles == 0:
                    if config.is_enabled("MG103"):
                        findings.append(
                            Finding(
                                rule_id="MG103",
                                severity=config.severity_for("MG103", Severity.ERROR),
                                path=prim_path,
                                message=(
                                    f"Primitive produces 0 triangles "
                                    f"(mode={mode}, elements={element_count})"
                                ),
                                details={"mode": mode, "elements": element_count},
                            )
                        )
                    continue

                mesh_triangles += triangles
                total_triangles += triangles

            if (
                config.is_enabled("MG101")
                and config.max_mesh_triangles is not None
                and mesh_triangles > config.max_mesh_triangles
            ):
                findings.append(
                    Finding(
                        rule_id="MG101",
                        severity=config.severity_for("MG101", Severity.WARNING),
                        path=mesh_path,
                        message=(
                            f"Mesh has {mesh_triangles:,} triangles "
                            f"(limit: {config.max_mesh_triangles:,})"
                        ),
                        details={
                            "triangles": mesh_triangles,
                            "limit": config.max_mesh_triangles,
                        },
                    )
                )

        if config.is_enabled("MG101"):
            if total_triangles > config.max_triangles:
                findings.append(
                    Finding(
                        rule_id="MG101",
                        severity=config.severity_for("MG101", Severity.WARNING),
                        path="meshes",
                        message=(
                            f"Asset has {total_triangles:,} triangles "
                            f"(limit: {config.max_triangles:,})"
                        ),
                        details={"triangles": total_triangles, "limit": config.max_triangles},
                    )
                )
            if total_vertices > config.max_vertices:
                findings.append(
                    Finding(
                        rule_id="MG101",
                        severity=config.severity_for("MG101", Severity.WARNING),
                        path="meshes",
                        message=(
                            f"Asset has {total_vertices:,} vertices "
                            f"(limit: {config.max_vertices:,})"
                        ),
                        details={"vertices": total_vertices, "limit": config.max_vertices},
                    )
                )

    # Also catch out-of-range accessor references in animation samplers.
    animations = data.get("animations")
    if isinstance(animations, list) and config.is_enabled("MG104"):
        for anim_idx, animation in enumerate(animations):
            if not isinstance(animation, dict):
                continue
            samplers = animation.get("samplers")
            if not isinstance(samplers, list):
                continue
            for sampler_idx, sampler in enumerate(samplers):
                if not isinstance(sampler, dict):
                    continue
                for field in ("input", "output"):
                    if field in sampler and not _is_valid_index(sampler[field], accessor_count):
                        findings.append(
                            Finding(
                                rule_id="MG104",
                                severity=config.severity_for("MG104", Severity.ERROR),
                                path=f"animations[{anim_idx}].samplers[{sampler_idx}].{field}",
                                message=(
                                    f"Invalid animation sampler {field} accessor index "
                                    f"{sampler[field]!r} (accessors count: {accessor_count})"
                                ),
                                details={
                                    "accessor_index": sampler[field],
                                    "count": accessor_count,
                                },
                            )
                        )

    return findings
