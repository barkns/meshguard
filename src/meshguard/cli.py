from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from meshguard import __version__
from meshguard.engine import validate_paths
from meshguard.models import MeshGuardError, Severity
from meshguard.presets import PRESET_NAMES, load_config
from meshguard.reporters import render_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meshguard",
        description="Headless glTF/GLB 3D asset linter and validation CLI.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="One or more .gltf/.glb files or directories to scan recursively.",
    )
    parser.add_argument(
        "--preset",
        choices=PRESET_NAMES,
        default=None,
        help="Built-in validation budget preset (default: config preset or 'default').",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        default=None,
        help="Path to meshguard.toml override file (auto-detected in cwd if omitted).",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "sarif"),
        default="text",
        help="Output report format (default: text).",
    )
    parser.add_argument(
        "--fail-on",
        choices=("error", "warning"),
        default="error",
        help="Minimum finding severity that triggers exit code 1 (default: error).",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress summary output in text mode; print nothing when clean.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2

    try:
        config = load_config(preset=args.preset, config_path=args.config)
        report = validate_paths(args.paths, config=config)
    except (MeshGuardError, OSError) as exc:
        print(f"meshguard: error: {exc}", file=sys.stderr)
        return 2

    rendered = render_report(report, fmt=args.output_format, quiet=args.quiet)
    if rendered:
        print(rendered)

    fail_severity = Severity(args.fail_on)
    return 1 if report.exceeds_threshold(fail_severity) else 0


if __name__ == "__main__":
    raise SystemExit(main())
