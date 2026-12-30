from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from meshguard.models import ConfigError, RuleConfig, Severity
from meshguard.rules import RULE_BY_ID

if sys.version_info >= (3, 11):
    import tomllib as _tomllib
else:  # pragma: no cover - exercised on Python 3.10
    _tomllib = None

PRESET_NAMES: tuple[str, ...] = ("default", "webgl", "mobile", "strict")

_STRICT_PROMOTED_RULES: tuple[str, ...] = (
    "MG101",
    "MG102",
    "MG201",
    "MG202",
    "MG301",
    "MG304",
    "MG401",
    "MG404",
)

_INT_THRESHOLD_KEYS: dict[str, tuple[int, bool]] = {
    # key: (minimum_value, allow_none)
    "max_triangles": (0, False),
    "max_vertices": (0, False),
    "max_mesh_triangles": (0, True),
    "max_joints": (0, False),
    "max_node_depth": (1, False),
    "max_embedded_image_bytes": (0, False),
}

_FLOAT_THRESHOLD_KEYS: dict[str, float] = {
    "scale_tolerance": 0.0,
    "non_uniform_scale_tolerance": 0.0,
}

_BOOL_THRESHOLD_KEYS: tuple[str, ...] = (
    "require_normals",
    "require_texcoord_0",
    "check_root_scale",
    "check_external_files",
)

_ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset({"preset", "thresholds", "rules"})
_ALLOWED_RULES_KEYS: frozenset[str] = frozenset({"disabled", "severity"})

_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_INT_RE = re.compile(r"^[+-]?\d(?:_?\d)*$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:\d(?:_?\d)*\.\d(?:_?\d)*(?:[eE][+-]?\d(?:_?\d)*)?|\d(?:_?\d)*[eE][+-]?\d(?:_?\d)*)$"
)


def get_preset(name: str) -> RuleConfig:
    """Return a fresh RuleConfig populated for the named preset."""
    if name == "default":
        return RuleConfig(
            preset="default",
            max_triangles=100_000,
            max_vertices=100_000,
            max_joints=128,
            max_node_depth=32,
            max_embedded_image_bytes=2 * 1024 * 1024,
        )
    if name == "webgl":
        return RuleConfig(
            preset="webgl",
            max_triangles=50_000,
            max_vertices=50_000,
            max_joints=64,
            max_node_depth=24,
            max_embedded_image_bytes=1 * 1024 * 1024,
        )
    if name == "mobile":
        return RuleConfig(
            preset="mobile",
            max_triangles=25_000,
            max_vertices=25_000,
            max_joints=48,
            max_node_depth=16,
            max_embedded_image_bytes=512 * 1024,
        )
    if name == "strict":
        return RuleConfig(
            preset="strict",
            max_triangles=50_000,
            max_vertices=50_000,
            max_joints=64,
            max_node_depth=16,
            max_embedded_image_bytes=1 * 1024 * 1024,
            severity_overrides={rule_id: Severity.ERROR for rule_id in _STRICT_PROMOTED_RULES},
        )
    valid = ", ".join(PRESET_NAMES)
    raise ConfigError(f"Unknown preset '{name}' (expected one of: {valid})")


def parse_toml(text: str) -> dict[str, Any]:
    """Parse TOML using stdlib tomllib on 3.11+ or pure-stdlib fallback on 3.10."""
    if _tomllib is not None:
        try:
            parsed = _tomllib.loads(text)
        except _tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Invalid TOML syntax: {exc}") from exc
        return parsed
    return _parse_toml_fallback(text)  # pragma: no cover


def load_config(
    preset: str | None = None,
    config_path: str | Path | None = None,
    cwd: Path | None = None,
) -> RuleConfig:
    """Resolve final RuleConfig from preset and optional meshguard.toml overrides."""
    resolved_config_path: Path | None = None
    if config_path is not None:
        resolved_config_path = Path(config_path)
        if not resolved_config_path.is_file():
            raise ConfigError(f"Config file not found: {resolved_config_path}")
    else:
        base_dir = cwd if cwd is not None else Path.cwd()
        candidate = base_dir / "meshguard.toml"
        if candidate.is_file():
            resolved_config_path = candidate

    raw_data: dict[str, Any] = {}
    if resolved_config_path is not None:
        try:
            text = resolved_config_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"Failed to read config {resolved_config_path}: {exc}") from exc
        raw_data = parse_toml(text)
        _validate_top_level(raw_data, resolved_config_path)

    file_preset = raw_data.get("preset")
    if file_preset is not None and not isinstance(file_preset, str):
        raise ConfigError("'preset' in config must be a string")

    selected_preset = preset or file_preset or "default"
    config = get_preset(selected_preset)

    if raw_data:
        _apply_config_overrides(config, raw_data)

    return config


def _validate_top_level(data: dict[str, Any], path: Path) -> None:
    unknown = set(data.keys()) - _ALLOWED_TOP_LEVEL_KEYS
    if unknown:
        keys = ", ".join(sorted(unknown))
        raise ConfigError(f"Unknown top-level key(s) in {path}: {keys}")


def _apply_config_overrides(config: RuleConfig, data: dict[str, Any]) -> None:
    thresholds = data.get("thresholds")
    if thresholds is not None:
        if not isinstance(thresholds, dict):
            raise ConfigError("[thresholds] section must be a table")
        valid_keys = (
            set(_INT_THRESHOLD_KEYS) | set(_FLOAT_THRESHOLD_KEYS) | set(_BOOL_THRESHOLD_KEYS)
        )
        unknown = set(thresholds.keys()) - valid_keys
        if unknown:
            raise ConfigError(f"Unknown threshold key(s): {', '.join(sorted(unknown))}")

        for key, value in thresholds.items():
            if key in _INT_THRESHOLD_KEYS:
                min_val, _ = _INT_THRESHOLD_KEYS[key]
                if not isinstance(value, int) or isinstance(value, bool) or value < min_val:
                    raise ConfigError(
                        f"Threshold '{key}' must be an integer >= {min_val}, got {value!r}"
                    )
                setattr(config, key, value)
            elif key in _FLOAT_THRESHOLD_KEYS:
                min_val = _FLOAT_THRESHOLD_KEYS[key]
                if (
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or float(value) < min_val
                ):
                    raise ConfigError(
                        f"Threshold '{key}' must be a number >= {min_val}, got {value!r}"
                    )
                setattr(config, key, float(value))
            elif key in _BOOL_THRESHOLD_KEYS:
                if not isinstance(value, bool):
                    raise ConfigError(f"Threshold '{key}' must be a boolean, got {value!r}")
                setattr(config, key, value)

    rules = data.get("rules")
    if rules is not None:
        if not isinstance(rules, dict):
            raise ConfigError("[rules] section must be a table")
        unknown_rules = set(rules.keys()) - _ALLOWED_RULES_KEYS
        if unknown_rules:
            raise ConfigError(
                f"Unknown key(s) in [rules]: {', '.join(sorted(unknown_rules))}"
            )

        disabled = rules.get("disabled")
        if disabled is not None:
            if not isinstance(disabled, list) or not all(isinstance(r, str) for r in disabled):
                raise ConfigError("rules.disabled must be a list of rule ID strings")
            for rule_id in disabled:
                if rule_id not in RULE_BY_ID:
                    raise ConfigError(f"Unknown rule ID in rules.disabled: '{rule_id}'")
                config.disabled_rules.add(rule_id)

        severity_map = rules.get("severity")
        if severity_map is not None:
            if not isinstance(severity_map, dict):
                raise ConfigError("[rules.severity] section must be a table")
            for rule_id, raw_sev in severity_map.items():
                if rule_id not in RULE_BY_ID:
                    raise ConfigError(f"Unknown rule ID in [rules.severity]: '{rule_id}'")
                if not isinstance(raw_sev, str):
                    raise ConfigError(
                        f"Severity for '{rule_id}' must be a string, got {raw_sev!r}"
                    )
                try:
                    config.severity_overrides[rule_id] = Severity(raw_sev.lower())
                except ValueError as exc:
                    raise ConfigError(
                        f"Invalid severity '{raw_sev}' for '{rule_id}' "
                        "(expected error, warning, or info)"
                    ) from exc


# --- Pure-stdlib TOML subset parser for Python 3.10 (zero runtime dependencies) ---


def _strip_comment(line: str) -> str:
    in_double = False
    in_single = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                return line[:idx]
    return line


def _split_top_level(text: str, delimiter: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth_bracket = 0
    depth_brace = 0
    in_double = False
    in_single = False
    escaped = False

    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                depth_bracket += 1
            elif ch == "]":
                depth_bracket -= 1
            elif ch == "{":
                depth_brace += 1
            elif ch == "}":
                depth_brace -= 1
            elif ch == delimiter and depth_bracket == 0 and depth_brace == 0:
                parts.append(text[start:idx])
                start = idx + 1

    if in_double or in_single or depth_bracket != 0 or depth_brace != 0:
        raise ConfigError(f"Unterminated literal or container in TOML: {text!r}")
    parts.append(text[start:])
    return parts


def _parse_key_segment(raw: str) -> str:
    key = raw.strip()
    if not key:
        raise ConfigError("Empty key in TOML")
    if (key.startswith('"') and key.endswith('"')) or (
        key.startswith("'") and key.endswith("'")
    ):
        return _parse_string(key)
    if not _BARE_KEY_RE.match(key):
        raise ConfigError(f"Invalid TOML key: {key!r}")
    return key


def _parse_dotted_key(raw: str) -> list[str]:
    return [_parse_key_segment(seg) for seg in _split_top_level(raw, ".")]


def _parse_string(raw: str) -> str:
    if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
        return raw[1:-1]
    if not (raw.startswith('"') and raw.endswith('"') and len(raw) >= 2):
        raise ConfigError(f"Invalid TOML string: {raw!r}")
    body = raw[1:-1]
    out: list[str] = []
    idx = 0
    escapes = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", '"': '"', "\\": "\\"}
    while idx < len(body):
        ch = body[idx]
        if ch != "\\":
            out.append(ch)
            idx += 1
            continue
        idx += 1
        if idx >= len(body):
            raise ConfigError(f"Trailing escape in TOML string: {raw!r}")
        esc = body[idx]
        if esc in escapes:
            out.append(escapes[esc])
            idx += 1
        elif esc == "u" and idx + 5 <= len(body):
            out.append(chr(int(body[idx + 1 : idx + 5], 16)))
            idx += 5
        else:
            raise ConfigError(f"Unsupported escape sequence '\\{esc}' in TOML string")
    return "".join(out)


def _parse_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        raise ConfigError("Missing value in TOML assignment")
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        return _parse_string(val)
    if val == "true":
        return True
    if val == "false":
        return False
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        items = _split_top_level(inner, ",")
        parsed: list[Any] = []
        for idx, item in enumerate(items):
            stripped = item.strip()
            if not stripped:
                if idx == len(items) - 1:
                    continue
                raise ConfigError(f"Empty element in TOML array: {val!r}")
            parsed.append(_parse_value(stripped))
        return parsed
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        table: dict[str, Any] = {}
        if not inner:
            return table
        for entry in _split_top_level(inner, ","):
            stripped = entry.strip()
            if not stripped:
                raise ConfigError(f"Empty entry in TOML inline table: {val!r}")
            eq_parts = _split_top_level(stripped, "=")
            if len(eq_parts) != 2:
                raise ConfigError(f"Invalid TOML inline table entry: {stripped!r}")
            _assign_nested(table, _parse_dotted_key(eq_parts[0]), _parse_value(eq_parts[1]))
        return table
    if _INT_RE.match(val):
        return int(val.replace("_", ""))
    if _FLOAT_RE.match(val):
        return float(val.replace("_", ""))
    raise ConfigError(f"Unsupported or invalid TOML value: {val!r}")


def _assign_nested(target: dict[str, Any], keys: list[str], value: Any) -> None:
    cursor = target
    for key in keys[:-1]:
        existing = cursor.get(key)
        if existing is None:
            existing = {}
            cursor[key] = existing
        elif not isinstance(existing, dict):
            raise ConfigError(f"Key conflict on TOML table '{key}'")
        cursor = existing
    leaf = keys[-1]
    if leaf in cursor:
        raise ConfigError(f"Duplicate TOML key '{leaf}'")
    cursor[leaf] = value


def _bracket_balance(text: str) -> int:
    depth = 0
    in_double = False
    in_single = False
    escaped = False
    for ch in text:
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
    return depth


def _parse_toml_fallback(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    current_table = root
    lines = text.splitlines()
    idx = 0

    while idx < len(lines):
        line = _strip_comment(lines[idx]).strip()
        idx += 1
        if not line:
            continue

        if line.startswith("["):
            if line.startswith("[[") or not line.endswith("]"):
                raise ConfigError(f"Invalid TOML table header: {line!r}")
            header_keys = _parse_dotted_key(line[1:-1])
            cursor = root
            for key in header_keys:
                existing = cursor.get(key)
                if existing is None:
                    existing = {}
                    cursor[key] = existing
                elif not isinstance(existing, dict):
                    raise ConfigError(f"TOML table '{key}' conflicts with scalar value")
                cursor = existing
            current_table = cursor
            continue

        # Handle multi-line arrays by joining subsequent lines until brackets balance.
        while _bracket_balance(line) > 0:
            if idx >= len(lines):
                raise ConfigError(f"Unterminated TOML array starting at: {line!r}")
            continuation = _strip_comment(lines[idx]).strip()
            idx += 1
            if continuation:
                line = f"{line} {continuation}"

        parts = _split_top_level(line, "=")
        if len(parts) != 2:
            raise ConfigError(f"Invalid TOML assignment: {line!r}")
        key_path = _parse_dotted_key(parts[0])
        value = _parse_value(parts[1])
        _assign_nested(current_table, key_path, value)

    return root
