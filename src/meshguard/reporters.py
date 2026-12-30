from __future__ import annotations

import hashlib
import json
from urllib.parse import quote

from meshguard import __version__
from meshguard.models import Severity, ValidationReport
from meshguard.rules import RULE_REGISTRY

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
TOOL_INFO_URI = "https://github.com/barkns/meshguard"

_SARIF_LEVELS: dict[Severity, str] = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "note",
}


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {word}"


def format_text(report: ValidationReport, quiet: bool = False) -> str:
    """Render findings as plain text grouped by file."""
    lines: list[str] = []
    failing = [result for result in report.results if result.findings]

    for result in failing:
        lines.append(result.file_path)
        path_width = max((len(f.path) for f in result.findings), default=0)
        path_width = min(max(path_width, 16), 36)
        for finding in result.findings:
            sev = finding.severity.value.upper().ljust(7)
            loc = finding.path.ljust(path_width)
            lines.append(f"  {sev}  {finding.rule_id}  {loc}  {finding.message}")
        lines.append("")

    if quiet:
        return "\n".join(lines).rstrip()

    summary = (
        f"Checked {_plural(report.total_files, 'file')}: "
        f"{_plural(report.error_count, 'error')}, "
        f"{_plural(report.warning_count, 'warning')}, "
        f"{report.info_count} info"
    )
    lines.append(summary)
    return "\n".join(lines)


def format_json(report: ValidationReport) -> str:
    """Render validation report as RFC 8259 JSON."""
    payload = {
        "tool": "meshguard",
        "version": __version__,
        "preset": report.preset,
        "summary": {
            "files_checked": report.total_files,
            "files_with_findings": report.files_with_findings,
            "errors": report.error_count,
            "warnings": report.warning_count,
            "info": report.info_count,
        },
        "files": [result.to_dict() for result in report.results],
    }
    return json.dumps(payload, indent=2, allow_nan=False)


def _sarif_artifact_uri(file_path: str) -> str:
    normalized = file_path.replace("\\", "/")
    return quote(normalized, safe="/:")


def _finding_fingerprint(uri: str, rule_id: str, node_path: str, message: str) -> str:
    digest = hashlib.sha256(
        f"{uri}\0{rule_id}\0{node_path}\0{message}".encode()
    ).hexdigest()
    return digest[:16]


def format_sarif(report: ValidationReport) -> str:
    """Render validation report as SARIF 2.1.0 for GitHub Code Scanning."""
    rules_payload = [
        {
            "id": meta.rule_id,
            "name": meta.name,
            "shortDescription": {"text": meta.description},
            "defaultConfiguration": {"level": _SARIF_LEVELS[meta.default_severity]},
            "properties": {"category": meta.category},
        }
        for meta in RULE_REGISTRY
    ]

    results_payload: list[dict[str, object]] = []
    for file_result in report.results:
        artifact_uri = _sarif_artifact_uri(file_result.file_path)
        for finding in file_result.findings:
            entry: dict[str, object] = {
                "ruleId": finding.rule_id,
                "level": _SARIF_LEVELS[finding.severity],
                "message": {"text": f"[{finding.path}] {finding.message}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": artifact_uri},
                        },
                        "logicalLocations": [
                            {
                                "fullyQualifiedName": finding.path,
                                "kind": "member",
                            }
                        ],
                    }
                ],
                "partialFingerprints": {
                    "meshguard/v1": _finding_fingerprint(
                        artifact_uri, finding.rule_id, finding.path, finding.message
                    )
                },
            }
            if finding.details:
                entry["properties"] = finding.details
            results_payload.append(entry)

    sarif_doc = {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "meshguard",
                        "version": __version__,
                        "informationUri": TOOL_INFO_URI,
                        "rules": rules_payload,
                    }
                },
                "results": results_payload,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2, allow_nan=False)


def render_report(report: ValidationReport, fmt: str, quiet: bool = False) -> str:
    if fmt == "text":
        return format_text(report, quiet=quiet)
    if fmt == "json":
        return format_json(report)
    if fmt == "sarif":
        return format_sarif(report)
    raise ValueError(f"Unsupported output format: {fmt}")
