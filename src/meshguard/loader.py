from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

from meshguard.models import AssetDocument, AssetLoadError

# glTF 2.0 binary container constants (little-endian uint32).
GLB_MAGIC = 0x46546C67  # ASCII "glTF"
GLB_VERSION = 2
GLB_HEADER_SIZE = 12
GLB_CHUNK_HEADER_SIZE = 8
GLB_CHUNK_TYPE_JSON = 0x4E4F534A  # ASCII "JSON"
GLB_CHUNK_TYPE_BIN = 0x004E4942  # ASCII "BIN\0"


def load_asset(path: str | Path) -> AssetDocument:
    """Load and validate the container structure of a .gltf or .glb file."""
    asset_path = Path(path)
    if not asset_path.exists():
        raise AssetLoadError(f"File not found: {asset_path}")
    if not asset_path.is_file():
        raise AssetLoadError(f"Not a regular file: {asset_path}")

    suffix = asset_path.suffix.lower()
    if suffix == ".glb":
        return _load_glb(asset_path)
    if suffix == ".gltf":
        return _load_gltf(asset_path)
    raise AssetLoadError(f"Unsupported file extension '{asset_path.suffix}': {asset_path}")


def _load_gltf(path: Path) -> AssetDocument:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise AssetLoadError(f"Failed to read {path}: {exc}") from exc

    data = _decode_gltf_json(raw, source=str(path))
    _validate_gltf_root(data, source=str(path))
    return AssetDocument(
        file_path=path,
        file_format="gltf",
        data=data,
        bin_chunk=None,
        bin_chunk_length=None,
        file_size=len(raw),
    )


def _load_glb(path: Path) -> AssetDocument:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise AssetLoadError(f"Failed to read {path}: {exc}") from exc

    actual_size = len(raw)
    if actual_size < GLB_HEADER_SIZE:
        raise AssetLoadError(
            f"Truncated GLB header in {path}: expected at least {GLB_HEADER_SIZE} bytes, "
            f"got {actual_size}"
        )

    magic, version, declared_length = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC:
        raise AssetLoadError(
            f"Invalid GLB magic in {path}: expected 0x{GLB_MAGIC:08X}, got 0x{magic:08X}"
        )
    if version != GLB_VERSION:
        raise AssetLoadError(
            f"Unsupported GLB version in {path}: expected {GLB_VERSION}, got {version}"
        )
    if declared_length < GLB_HEADER_SIZE:
        raise AssetLoadError(
            f"Invalid GLB length in {path}: header declares {declared_length} bytes"
        )
    if declared_length != actual_size:
        raise AssetLoadError(
            f"GLB length mismatch in {path}: header declares {declared_length} bytes, "
            f"file has {actual_size} bytes"
        )
    # Header is 12 bytes and every chunk header/body must be 4-byte aligned.
    if declared_length % 4 != 0:
        raise AssetLoadError(
            f"GLB file length ({declared_length}) is not 4-byte aligned in {path}"
        )

    offset = GLB_HEADER_SIZE
    if offset + GLB_CHUNK_HEADER_SIZE > actual_size:
        raise AssetLoadError(f"Missing required JSON chunk in {path}")

    chunk_index = 0
    json_data: dict[str, Any] | None = None
    bin_chunk: bytes | None = None
    bin_chunk_length: int | None = None

    while offset < actual_size:
        if offset + GLB_CHUNK_HEADER_SIZE > actual_size:
            raise AssetLoadError(
                f"Truncated GLB chunk header at offset {offset} in {path}"
            )

        chunk_length, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += GLB_CHUNK_HEADER_SIZE

        # glTF 2.0 spec requires every chunk data payload to be padded to a 4-byte boundary.
        if chunk_length % 4 != 0:
            raise AssetLoadError(
                f"GLB chunk {chunk_index} length ({chunk_length}) is not 4-byte aligned in {path}"
            )
        if offset + chunk_length > actual_size:
            raise AssetLoadError(
                f"Truncated GLB chunk {chunk_index} in {path}: declared {chunk_length} bytes, "
                f"only {actual_size - offset} bytes remain"
            )

        chunk_payload = raw[offset : offset + chunk_length]
        offset += chunk_length

        if chunk_index == 0:
            if chunk_type != GLB_CHUNK_TYPE_JSON:
                raise AssetLoadError(
                    f"First GLB chunk in {path} must be JSON (0x{GLB_CHUNK_TYPE_JSON:08X}), "
                    f"got 0x{chunk_type:08X}"
                )
            json_data = _decode_gltf_json(chunk_payload, source=str(path))
        elif chunk_type == GLB_CHUNK_TYPE_BIN:
            if chunk_index != 1:
                raise AssetLoadError(
                    f"GLB BIN chunk must be chunk 1 (found at chunk {chunk_index}) in {path}"
                )
            if bin_chunk is not None:
                raise AssetLoadError(f"Duplicate GLB BIN chunk in {path}")
            bin_chunk = chunk_payload
            bin_chunk_length = chunk_length
        elif chunk_type == GLB_CHUNK_TYPE_JSON:
            raise AssetLoadError(f"Duplicate GLB JSON chunk at chunk {chunk_index} in {path}")
        # Unknown trailing chunk types are permitted by glTF 2.0 after alignment/bounds checks.

        chunk_index += 1

    if json_data is None:
        raise AssetLoadError(f"Missing required JSON chunk in {path}")

    _validate_gltf_root(json_data, source=str(path))
    _validate_glb_buffer_consistency(json_data, bin_chunk_length, source=str(path))

    return AssetDocument(
        file_path=path,
        file_format="glb",
        data=json_data,
        bin_chunk=bin_chunk,
        bin_chunk_length=bin_chunk_length,
        file_size=actual_size,
    )


def _decode_gltf_json(payload: bytes, source: str) -> dict[str, Any]:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AssetLoadError(f"Invalid UTF-8 in glTF JSON ({source}): {exc}") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AssetLoadError(f"Invalid glTF JSON ({source}): {exc}") from exc

    if not isinstance(parsed, dict):
        raise AssetLoadError(f"glTF root must be a JSON object ({source})")
    return parsed


def _validate_gltf_root(data: dict[str, Any], source: str) -> None:
    asset = data.get("asset")
    if not isinstance(asset, dict):
        raise AssetLoadError(f"Missing required 'asset' object in {source}")
    version = asset.get("version")
    if not isinstance(version, str) or not version.startswith("2."):
        raise AssetLoadError(
            f"Unsupported glTF asset.version '{version}' in {source} (expected 2.x)"
        )


def _validate_glb_buffer_consistency(
    data: dict[str, Any],
    bin_chunk_length: int | None,
    source: str,
) -> None:
    buffers = data.get("buffers")
    if not isinstance(buffers, list) or not buffers:
        return

    first_buffer = buffers[0]
    if not isinstance(first_buffer, dict) or "uri" in first_buffer:
        return

    byte_length = first_buffer.get("byteLength")
    if not isinstance(byte_length, int) or isinstance(byte_length, bool) or byte_length < 0:
        raise AssetLoadError(
            f"Invalid buffers[0].byteLength ({byte_length!r}) in GLB {source}"
        )

    if bin_chunk_length is None:
        if byte_length > 0:
            raise AssetLoadError(
                f"GLB buffer 0 declares byteLength={byte_length} without a URI, "
                f"but no BIN chunk is present in {source}"
            )
        return

    if byte_length > bin_chunk_length:
        raise AssetLoadError(
            f"GLB BIN chunk length ({bin_chunk_length} bytes) is smaller than "
            f"buffers[0].byteLength ({byte_length} bytes) in {source}"
        )

    # glTF 2.0 pads the BIN chunk with 0..3 trailing zero bytes to align to 4 bytes.
    if bin_chunk_length - byte_length > 3:
        raise AssetLoadError(
            f"GLB BIN chunk length ({bin_chunk_length} bytes) exceeds "
            f"buffers[0].byteLength ({byte_length} bytes) by more than 3 alignment padding bytes "
            f"in {source}"
        )
