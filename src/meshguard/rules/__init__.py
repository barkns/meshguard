from __future__ import annotations

from collections.abc import Callable

from meshguard.models import AssetDocument, Finding, RuleConfig, RuleMeta, Severity
from meshguard.rules.buffers import check_buffers
from meshguard.rules.geometry import check_geometry
from meshguard.rules.rigging import check_rigging
from meshguard.rules.transforms import check_transforms

RuleCheck = Callable[[AssetDocument, RuleConfig], list[Finding]]

RULE_REGISTRY: tuple[RuleMeta, ...] = (
    RuleMeta(
        rule_id="MG101",
        name="GeometryBudgetExceeded",
        category="geometry",
        default_severity=Severity.WARNING,
        description="Total or per-mesh triangle/vertex count exceeds configured budget.",
    ),
    RuleMeta(
        rule_id="MG102",
        name="MissingVertexAttribute",
        category="geometry",
        default_severity=Severity.WARNING,
        description="Surface primitive is missing required NORMAL or TEXCOORD_0 attributes.",
    ),
    RuleMeta(
        rule_id="MG103",
        name="EmptyGeometry",
        category="geometry",
        default_severity=Severity.ERROR,
        description="Mesh has no primitives or primitive produces zero geometry.",
    ),
    RuleMeta(
        rule_id="MG104",
        name="InvalidAccessorIndex",
        category="geometry",
        default_severity=Severity.ERROR,
        description="Primitive or animation references an out-of-range or malformed accessor.",
    ),
    RuleMeta(
        rule_id="MG201",
        name="UnappliedRootScale",
        category="transforms",
        default_severity=Severity.WARNING,
        description="Root scene node has a non-identity scale transform.",
    ),
    RuleMeta(
        rule_id="MG202",
        name="NonUniformNodeScale",
        category="transforms",
        default_severity=Severity.WARNING,
        description="Mesh or skinned node uses non-uniform scale axes.",
    ),
    RuleMeta(
        rule_id="MG203",
        name="NegativeScaleOrDeterminant",
        category="transforms",
        default_severity=Severity.ERROR,
        description="Node has negative scale or negative 4x4 matrix determinant.",
    ),
    RuleMeta(
        rule_id="MG204",
        name="NonFiniteTransform",
        category="transforms",
        default_severity=Severity.ERROR,
        description="Node TRS or matrix array contains NaN, Inf, or malformed entries.",
    ),
    RuleMeta(
        rule_id="MG301",
        name="SkinJointLimitExceeded",
        category="rigging",
        default_severity=Severity.WARNING,
        description="Skin joint count exceeds the configured engine/platform limit.",
    ),
    RuleMeta(
        rule_id="MG302",
        name="InvalidSkinJointIndex",
        category="rigging",
        default_severity=Severity.ERROR,
        description="Skin joint or skeleton index is outside the document nodes array.",
    ),
    RuleMeta(
        rule_id="MG303",
        name="InverseBindMatrixMismatch",
        category="rigging",
        default_severity=Severity.ERROR,
        description="Skin joints length does not match inverseBindMatrices accessor count or type.",
    ),
    RuleMeta(
        rule_id="MG304",
        name="ExcessiveHierarchyDepth",
        category="rigging",
        default_severity=Severity.WARNING,
        description="Node hierarchy depth exceeds limit or contains a cycle.",
    ),
    RuleMeta(
        rule_id="MG401",
        name="OversizedEmbeddedImage",
        category="buffers",
        default_severity=Severity.WARNING,
        description="Embedded data-URI or bufferView image exceeds configured byte limit.",
    ),
    RuleMeta(
        rule_id="MG402",
        name="MissingExternalResource",
        category="buffers",
        default_severity=Severity.ERROR,
        description="External buffer or image URI file is missing or truncated.",
    ),
    RuleMeta(
        rule_id="MG403",
        name="UnsafeResourceUri",
        category="buffers",
        default_severity=Severity.ERROR,
        description="External URI contains parent traversal ('..') or an absolute/file path.",
    ),
    RuleMeta(
        rule_id="MG404",
        name="UnreferencedResource",
        category="buffers",
        default_severity=Severity.WARNING,
        description="Buffer or image is not referenced by any bufferView or texture.",
    ),
)

RULE_BY_ID: dict[str, RuleMeta] = {meta.rule_id: meta for meta in RULE_REGISTRY}

RULE_CHECKS: tuple[RuleCheck, ...] = (
    check_geometry,
    check_transforms,
    check_rigging,
    check_buffers,
)


def run_all_rules(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    for check in RULE_CHECKS:
        findings.extend(check(asset, config))
    return findings
