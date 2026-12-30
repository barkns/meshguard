from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class MeshGuardError(Exception):
    """Base error for CLI, config, and asset loading failures."""


class AssetLoadError(MeshGuardError):
    """Raised when a .gltf or .glb file cannot be read or parsed."""


class ConfigError(MeshGuardError):
    """Raised when preset selection or meshguard.toml configuration is invalid."""


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    def __str__(self) -> str:
        return self.value


SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.WARNING: 1,
    Severity.ERROR: 2,
}


@dataclass(frozen=True, slots=True)
class RuleMeta:
    rule_id: str
    name: str
    category: str
    default_severity: Severity
    description: str


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    severity: Severity
    path: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "path": self.path,
            "message": self.message,
        }
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass(slots=True)
class RuleConfig:
    preset: str = "default"
    max_triangles: int = 100_000
    max_vertices: int = 100_000
    max_mesh_triangles: int | None = None
    require_normals: bool = True
    require_texcoord_0: bool = True
    scale_tolerance: float = 1e-4
    non_uniform_scale_tolerance: float = 1e-3
    check_root_scale: bool = True
    max_joints: int = 128
    max_node_depth: int = 32
    max_embedded_image_bytes: int = 2 * 1024 * 1024
    check_external_files: bool = True
    disabled_rules: set[str] = field(default_factory=set)
    severity_overrides: dict[str, Severity] = field(default_factory=dict)

    def is_enabled(self, rule_id: str) -> bool:
        return rule_id not in self.disabled_rules

    def severity_for(self, rule_id: str, default: Severity) -> Severity:
        return self.severity_overrides.get(rule_id, default)


@dataclass(slots=True)
class AssetDocument:
    file_path: Path
    file_format: str
    data: dict[str, Any]
    bin_chunk: bytes | None = None
    bin_chunk_length: int | None = None
    file_size: int = 0


@dataclass(slots=True)
class FileResult:
    file_path: str
    file_format: str
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == Severity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == Severity.INFO)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.file_path,
            "format": self.file_format,
            "stats": dict(self.stats),
            "findings": [finding.to_dict() for finding in self.findings],
        }


@dataclass(slots=True)
class ValidationReport:
    preset: str
    results: list[FileResult] = field(default_factory=list)

    @property
    def total_files(self) -> int:
        return len(self.results)

    @property
    def files_with_findings(self) -> int:
        return sum(1 for result in self.results if result.findings)

    @property
    def error_count(self) -> int:
        return sum(result.error_count for result in self.results)

    @property
    def warning_count(self) -> int:
        return sum(result.warning_count for result in self.results)

    @property
    def info_count(self) -> int:
        return sum(result.info_count for result in self.results)

    @property
    def total_findings(self) -> int:
        return self.error_count + self.warning_count + self.info_count

    def exceeds_threshold(self, fail_on: Severity) -> bool:
        threshold = SEVERITY_RANK[fail_on]
        return any(
            SEVERITY_RANK[finding.severity] >= threshold
            for result in self.results
            for finding in result.findings
        )
