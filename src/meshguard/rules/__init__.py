from __future__ import annotations

from collections.abc import Callable

from meshguard.models import AssetDocument, Finding, RuleConfig, RuleMeta, Severity
from meshguard.rules.geometry import check_geometry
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
)

RULE_BY_ID: dict[str, RuleMeta] = {meta.rule_id: meta for meta in RULE_REGISTRY}

RULE_CHECKS: tuple[RuleCheck, ...] = (
    check_geometry,
    check_transforms,
)


def run_all_rules(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    for check in RULE_CHECKS:
        findings.extend(check(asset, config))
    return findings
