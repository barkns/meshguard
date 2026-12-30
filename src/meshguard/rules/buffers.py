from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, unquote_to_bytes

from meshguard.models import AssetDocument, Finding, RuleConfig, Severity

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_HTTP_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)
_FILE_SCHEME_RE = re.compile(r"^file:", re.IGNORECASE)


def _is_valid_index(value: Any, length: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < length


def _item_label(collection: str, index: int, entry: dict[str, Any]) -> str:
    name = entry.get("name")
    if isinstance(name, str) and name:
        return f"{collection}[{index}] ({name})"
    return f"{collection}[{index}]"


def _estimate_data_uri_bytes(uri: str) -> int | None:
    """Return decoded byte size of a RFC 2397 data URI without full base64 decode."""
    comma_idx = uri.find(",")
    if comma_idx == -1:
        return None
    meta = uri[5:comma_idx]
    payload = uri[comma_idx + 1 :]
    is_base64 = any(part.strip().lower() == "base64" for part in meta.split(";"))
    if is_base64:
        cleaned = "".join(payload.split())
        if not cleaned:
            return 0
        padding = 0
        if cleaned.endswith("=="):
            padding = 2
        elif cleaned.endswith("="):
            padding = 1
        return max(0, (len(cleaned) * 3) // 4 - padding)
    return len(unquote_to_bytes(payload))


def _is_unsafe_uri(uri: str) -> str | None:
    """Return a reason string if a non-data URI uses traversal or an absolute path."""
    if _FILE_SCHEME_RE.match(uri):
        return "uses file:// URI scheme"

    decoded = unquote(uri)
    for candidate in (uri, decoded):
        if candidate.startswith(("/", "\\")):
            return "uses an absolute path"
        if _WINDOWS_DRIVE_RE.match(candidate):
            return "uses a Windows drive path"
        segments = re.split(r"[/\\]", candidate)
        if any(segment == ".." for segment in segments):
            return "contains parent directory traversal ('..')"
    return None


def _check_external_uri(
    uri: str,
    item_path: str,
    asset_dir: Path,
    config: RuleConfig,
    findings: list[Finding],
    expected_byte_length: int | None = None,
) -> None:
    if uri.startswith("data:"):
        return
    if _HTTP_SCHEME_RE.match(uri):
        return

    unsafe_reason = _is_unsafe_uri(uri)
    if unsafe_reason is not None:
        if config.is_enabled("MG403"):
            findings.append(
                Finding(
                    rule_id="MG403",
                    severity=config.severity_for("MG403", Severity.ERROR),
                    path=item_path,
                    message=f"Unsafe external URI '{uri}' {unsafe_reason}",
                    details={"uri": uri, "reason": unsafe_reason},
                )
            )
        return

    if not config.check_external_files or not config.is_enabled("MG402"):
        return

    decoded = unquote(uri)
    base_dir = asset_dir.resolve()
    target = (base_dir / decoded).resolve()
    try:
        target.relative_to(base_dir)
    except ValueError:
        if config.is_enabled("MG403"):
            findings.append(
                Finding(
                    rule_id="MG403",
                    severity=config.severity_for("MG403", Severity.ERROR),
                    path=item_path,
                    message=f"External URI '{uri}' resolves outside the asset directory",
                    details={"uri": uri},
                )
            )
        return

    if not target.is_file():
        findings.append(
            Finding(
                rule_id="MG402",
                severity=config.severity_for("MG402", Severity.ERROR),
                path=item_path,
                message=f"Referenced external file not found: '{uri}'",
                details={"uri": uri},
            )
        )
        return

    if expected_byte_length is not None:
        actual_size = target.stat().st_size
        if actual_size < expected_byte_length:
            findings.append(
                Finding(
                    rule_id="MG402",
                    severity=config.severity_for("MG402", Severity.ERROR),
                    path=item_path,
                    message=(
                        f"External buffer file '{uri}' is truncated "
                        f"({actual_size} bytes < declared {expected_byte_length} bytes)"
                    ),
                    details={
                        "uri": uri,
                        "actual_bytes": actual_size,
                        "declared_bytes": expected_byte_length,
                    },
                )
            )


def check_buffers(asset: AssetDocument, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    data = asset.data
    asset_dir = asset.file_path.parent

    buffers = data.get("buffers")
    buffer_list = buffers if isinstance(buffers, list) else []

    buffer_views = data.get("bufferViews")
    buffer_view_list = buffer_views if isinstance(buffer_views, list) else []
    bv_count = len(buffer_view_list)

    images = data.get("images")
    image_list = images if isinstance(images, list) else []

    textures = data.get("textures")
    texture_list = textures if isinstance(textures, list) else []

    # Check external URIs on buffers (MG402 / MG403).
    for buf_idx, buf in enumerate(buffer_list):
        if not isinstance(buf, dict):
            continue
        uri = buf.get("uri")
        if isinstance(uri, str) and uri:
            byte_len = buf.get("byteLength")
            expected_len = (
                byte_len
                if isinstance(byte_len, int) and not isinstance(byte_len, bool)
                else None
            )
            _check_external_uri(
                uri=uri,
                item_path=_item_label("buffers", buf_idx, buf),
                asset_dir=asset_dir,
                config=config,
                findings=findings,
                expected_byte_length=expected_len,
            )

    # Check images for oversized embedded payloads (MG401) and external URIs (MG402 / MG403).
    for img_idx, img in enumerate(image_list):
        if not isinstance(img, dict):
            continue
        img_path = _item_label("images", img_idx, img)
        uri = img.get("uri")
        if isinstance(uri, str) and uri:
            if uri.startswith("data:"):
                if config.is_enabled("MG401"):
                    size = _estimate_data_uri_bytes(uri)
                    if size is not None and size > config.max_embedded_image_bytes:
                        findings.append(
                            Finding(
                                rule_id="MG401",
                                severity=config.severity_for("MG401", Severity.WARNING),
                                path=img_path,
                                message=(
                                    f"Embedded data-URI image is {size:,} bytes "
                                    f"(limit: {config.max_embedded_image_bytes:,} bytes)"
                                ),
                                details={
                                    "bytes": size,
                                    "limit": config.max_embedded_image_bytes,
                                    "storage": "data_uri",
                                },
                            )
                        )
            else:
                _check_external_uri(
                    uri=uri,
                    item_path=img_path,
                    asset_dir=asset_dir,
                    config=config,
                    findings=findings,
                )
        elif "bufferView" in img and config.is_enabled("MG401"):
            bv_idx = img["bufferView"]
            if _is_valid_index(bv_idx, bv_count):
                bv = buffer_view_list[bv_idx]
                byte_len = bv.get("byteLength") if isinstance(bv, dict) else None
                if (
                    isinstance(byte_len, int)
                    and not isinstance(byte_len, bool)
                    and byte_len > config.max_embedded_image_bytes
                ):
                    findings.append(
                        Finding(
                            rule_id="MG401",
                            severity=config.severity_for("MG401", Severity.WARNING),
                            path=img_path,
                            message=(
                                f"Embedded bufferView image is {byte_len:,} bytes "
                                f"(limit: {config.max_embedded_image_bytes:,} bytes)"
                            ),
                            details={
                                "bytes": byte_len,
                                "limit": config.max_embedded_image_bytes,
                                "storage": "buffer_view",
                                "buffer_view": bv_idx,
                            },
                        )
                    )

    # MG404: unreferenced buffers and images.
    if config.is_enabled("MG404"):
        referenced_buffers: set[int] = set()
        for bv in buffer_view_list:
            if not isinstance(bv, dict):
                continue
            buf_ref = bv.get("buffer")
            if _is_valid_index(buf_ref, len(buffer_list)):
                referenced_buffers.add(buf_ref)

        for buf_idx, buf in enumerate(buffer_list):
            if buf_idx not in referenced_buffers:
                buf_obj = buf if isinstance(buf, dict) else {}
                findings.append(
                    Finding(
                        rule_id="MG404",
                        severity=config.severity_for("MG404", Severity.WARNING),
                        path=_item_label("buffers", buf_idx, buf_obj),
                        message="Buffer is not referenced by any bufferView",
                        details={"resource": "buffer", "index": buf_idx},
                    )
                )

        referenced_images: set[int] = set()
        for tex in texture_list:
            if not isinstance(tex, dict):
                continue
            src = tex.get("source")
            if _is_valid_index(src, len(image_list)):
                referenced_images.add(src)
            extensions = tex.get("extensions")
            if isinstance(extensions, dict):
                for ext_payload in extensions.values():
                    if isinstance(ext_payload, dict):
                        ext_src = ext_payload.get("source")
                        if _is_valid_index(ext_src, len(image_list)):
                            referenced_images.add(ext_src)

        for img_idx, img in enumerate(image_list):
            if img_idx not in referenced_images:
                img_obj = img if isinstance(img, dict) else {}
                findings.append(
                    Finding(
                        rule_id="MG404",
                        severity=config.severity_for("MG404", Severity.WARNING),
                        path=_item_label("images", img_idx, img_obj),
                        message="Image is not referenced by any texture",
                        details={"resource": "image", "index": img_idx},
                    )
                )

    return findings
