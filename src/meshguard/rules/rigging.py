from __future__ import annotations

from typing import Any

from meshguard.models import AssetDocument, Finding, RuleConfig, Severity


def _is_valid_index(value: Any, length: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < length


def _skin_label(index: int, skin: dict[str, Any]) -> str:
    name = skin.get("name")
    if isinstance(name, str) and name:
        return f"skins[{index}] ({name})"
    return f"skins[{index}]"


def _node_label(index: int, nodes: list[Any]) -> str:
    if 0 <= index < len(nodes) and isinstance(nodes[index], dict):
        name = nodes[index].get("name")
        if isinstance(name, str) and name:
            return f"nodes[{index}] ({name})"
    return f"nodes[{index}]"


def check_rigging(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    data = asset.data
    nodes = data.get("nodes")
    node_list = nodes if isinstance(nodes, list) else []
    node_count = len(node_list)

    accessors = data.get("accessors")
    accessor_list = accessors if isinstance(accessors, list) else []
    accessor_count = len(accessor_list)

    skins = data.get("skins")
    if isinstance(skins, list):
        for skin_idx, skin in enumerate(skins):
            if not isinstance(skin, dict):
                continue

            skin_path = _skin_label(skin_idx, skin)
            joints = skin.get("joints")
            joint_list = joints if isinstance(joints, list) else []

            # MG301: skin joint count budget.
            if config.is_enabled("MG301") and len(joint_list) > config.max_joints:
                findings.append(
                    Finding(
                        rule_id="MG301",
                        severity=config.severity_for("MG301", Severity.WARNING),
                        path=skin_path,
                        message=(
                            f"Skin has {len(joint_list)} joints (limit: {config.max_joints})"
                        ),
                        details={"joints": len(joint_list), "limit": config.max_joints},
                    )
                )

            # MG302: out-of-range joint or skeleton node indices.
            if config.is_enabled("MG302"):
                for pos, joint_idx in enumerate(joint_list):
                    if not _is_valid_index(joint_idx, node_count):
                        findings.append(
                            Finding(
                                rule_id="MG302",
                                severity=config.severity_for("MG302", Severity.ERROR),
                                path=f"{skin_path}.joints[{pos}]",
                                message=(
                                    f"Joint node index {joint_idx!r} is out of range "
                                    f"(nodes count: {node_count})"
                                ),
                                details={"joint_index": joint_idx, "node_count": node_count},
                            )
                        )

                if "skeleton" in skin and skin["skeleton"] is not None:
                    skeleton_idx = skin["skeleton"]
                    if not _is_valid_index(skeleton_idx, node_count):
                        findings.append(
                            Finding(
                                rule_id="MG302",
                                severity=config.severity_for("MG302", Severity.ERROR),
                                path=f"{skin_path}.skeleton",
                                message=(
                                    f"Skeleton root node index {skeleton_idx!r} is out of range "
                                    f"(nodes count: {node_count})"
                                ),
                                details={"skeleton_index": skeleton_idx, "node_count": node_count},
                            )
                        )

            # MG303: inverseBindMatrices count and type consistency with joints.
            if config.is_enabled("MG303") and "inverseBindMatrices" in skin:
                ibm_idx = skin["inverseBindMatrices"]
                if not _is_valid_index(ibm_idx, accessor_count):
                    findings.append(
                        Finding(
                            rule_id="MG303",
                            severity=config.severity_for("MG303", Severity.ERROR),
                            path=f"{skin_path}.inverseBindMatrices",
                            message=(
                                f"Invalid inverseBindMatrices accessor index {ibm_idx!r} "
                                f"(accessors count: {accessor_count})"
                            ),
                            details={"accessor_index": ibm_idx, "accessor_count": accessor_count},
                        )
                    )
                else:
                    ibm_acc = accessor_list[ibm_idx]
                    ibm_count = ibm_acc.get("count") if isinstance(ibm_acc, dict) else None
                    ibm_type = ibm_acc.get("type") if isinstance(ibm_acc, dict) else None
                    if ibm_type is not None and ibm_type != "MAT4":
                        findings.append(
                            Finding(
                                rule_id="MG303",
                                severity=config.severity_for("MG303", Severity.ERROR),
                                path=f"{skin_path}.inverseBindMatrices",
                                message=(
                                    f"inverseBindMatrices accessor {ibm_idx} has type "
                                    f"'{ibm_type}' (expected 'MAT4')"
                                ),
                                details={"accessor_index": ibm_idx, "type": ibm_type},
                            )
                        )
                    elif (
                        not isinstance(ibm_count, int)
                        or isinstance(ibm_count, bool)
                        or ibm_count != len(joint_list)
                    ):
                        findings.append(
                            Finding(
                                rule_id="MG303",
                                severity=config.severity_for("MG303", Severity.ERROR),
                                path=skin_path,
                                message=(
                                    f"Skin has {len(joint_list)} joints, but inverseBindMatrices "
                                    f"accessor {ibm_idx} has count {ibm_count!r}"
                                ),
                                details={
                                    "joints": len(joint_list),
                                    "inverse_bind_matrices_count": ibm_count,
                                },
                            )
                        )

    # MG304: node hierarchy depth limit and cycle detection.
    if config.is_enabled("MG304") and node_count > 0:
        findings.extend(_check_node_hierarchy_depth(data, node_list, config))

    return findings


def _check_node_hierarchy_depth(
    data: dict[str, Any],
    nodes: list[Any],
    config: RuleConfig,
) -> list[Finding]:
    node_count = len(nodes)
    children_map: list[list[int]] = []
    has_parent: set[int] = set()

    for node in nodes:
        child_indices: list[int] = []
        if isinstance(node, dict):
            raw_children = node.get("children")
            if isinstance(raw_children, list):
                for child in raw_children:
                    if _is_valid_index(child, node_count):
                        child_indices.append(child)
                        has_parent.add(child)
        children_map.append(child_indices)

    roots: list[int] = []
    seen_roots: set[int] = set()
    scenes = data.get("scenes")
    if isinstance(scenes, list):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            scene_nodes = scene.get("nodes")
            if not isinstance(scene_nodes, list):
                continue
            for idx in scene_nodes:
                if _is_valid_index(idx, node_count) and idx not in seen_roots:
                    roots.append(idx)
                    seen_roots.add(idx)

    for idx in range(node_count):
        if idx not in has_parent and idx not in seen_roots:
            roots.append(idx)
            seen_roots.add(idx)

    findings: list[Finding] = []
    visited_anywhere: set[int] = set()
    reported_cycles: set[int] = set()

    def _walk_root(start: int) -> None:
        max_depth_seen = 0
        deepest_node = start
        # Iterative DFS stack: (node_idx, depth, next_child_pos)
        stack: list[tuple[int, int, int]] = [(start, 1, 0)]
        active_path: set[int] = {start}
        visited_anywhere.add(start)

        while stack:
            curr, depth, child_pos = stack[-1]
            if depth > max_depth_seen:
                max_depth_seen = depth
                deepest_node = curr

            kids = children_map[curr]
            if child_pos < len(kids):
                stack[-1] = (curr, depth, child_pos + 1)
                nxt = kids[child_pos]
                if nxt in active_path:
                    if nxt not in reported_cycles:
                        reported_cycles.add(nxt)
                        findings.append(
                            Finding(
                                rule_id="MG304",
                                severity=config.severity_for("MG304", Severity.WARNING),
                                path=_node_label(nxt, nodes),
                                message="Cycle detected in node hierarchy",
                                details={"node_index": nxt, "cycle": True},
                            )
                        )
                    continue
                active_path.add(nxt)
                visited_anywhere.add(nxt)
                stack.append((nxt, depth + 1, 0))
            else:
                stack.pop()
                active_path.discard(curr)

        if max_depth_seen > config.max_node_depth:
            findings.append(
                Finding(
                    rule_id="MG304",
                    severity=config.severity_for("MG304", Severity.WARNING),
                    path=_node_label(deepest_node, nodes),
                    message=(
                        f"Node hierarchy depth {max_depth_seen} exceeds limit "
                        f"({config.max_node_depth})"
                    ),
                    details={
                        "depth": max_depth_seen,
                        "limit": config.max_node_depth,
                        "root_node": start,
                    },
                )
            )

    for root in roots:
        _walk_root(root)

    # Catch isolated pure-cycle components where every node has an incoming edge.
    for idx in range(node_count):
        if idx not in visited_anywhere:
            _walk_root(idx)

    return findings
