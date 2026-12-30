from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from meshguard.loader import load_asset
from meshguard.models import (
    SEVERITY_RANK,
    AssetLoadError,
    FileResult,
    RuleConfig,
    ValidationReport,
)
from meshguard.rules import run_all_rules
from meshguard.rules.geometry import compute_geometry_stats

ASSET_EXTENSIONS: frozenset[str] = frozenset({".gltf", ".glb"})
_SKIP_DIRS: frozenset[str] = frozenset({".git", "__pycache__", ".venv", "node_modules"})


def discover_assets(targets: Sequence[str | Path]) -> list[Path]:
    """Expand file and directory arguments into a deduplicated, sorted asset list."""
    discovered: list[Path] = []
    seen: set[Path] = set()

    for raw_target in targets:
        target = Path(raw_target)
        if not target.exists():
            raise AssetLoadError(f"Path not found: {target}")

        if target.is_file():
            resolved = target.resolve()
            if resolved not in seen:
                seen.add(resolved)
                discovered.append(target)
            continue

        if target.is_dir():
            matches: list[Path] = []
            for root, dirnames, filenames in os.walk(target):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
                root_path = Path(root)
                for filename in sorted(filenames):
                    candidate = root_path / filename
                    if candidate.suffix.lower() in ASSET_EXTENSIONS:
                        matches.append(candidate)

            matches.sort(key=lambda item: item.as_posix())
            for match in matches:
                resolved = match.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    discovered.append(match)
            continue

        raise AssetLoadError(f"Unsupported path type: {target}")

    return discovered


def _display_path(path: Path, base_dir: Path) -> str:
    try:
        return path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def validate_file(
    path: str | Path,
    config: RuleConfig,
    display_path: str | None = None,
) -> FileResult:
    """Load and validate a single .gltf or .glb asset."""
    asset = load_asset(path)
    findings = run_all_rules(asset, config)
    findings.sort(
        key=lambda item: (
            -SEVERITY_RANK[item.severity],
            item.rule_id,
            item.path,
            item.message,
        )
    )
    stats = compute_geometry_stats(asset.data)
    return FileResult(
        file_path=display_path if display_path is not None else Path(path).as_posix(),
        file_format=asset.file_format,
        findings=findings,
        stats=stats,
    )


def validate_paths(
    targets: Sequence[str | Path],
    config: RuleConfig,
    cwd: Path | None = None,
) -> ValidationReport:
    """Validate all discovered assets across file and directory targets."""
    base_dir = cwd if cwd is not None else Path.cwd()
    asset_paths = discover_assets(targets)
    results = [
        validate_file(path, config=config, display_path=_display_path(path, base_dir))
        for path in asset_paths
    ]
    return ValidationReport(preset=config.preset, results=results)
