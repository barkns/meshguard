from __future__ import annotations

import copy
import json
import struct
from pathlib import Path
from typing import Any

from meshguard.loader import (
    GLB_CHUNK_TYPE_BIN,
    GLB_CHUNK_TYPE_JSON,
    GLB_HEADER_SIZE,
    GLB_MAGIC,
    GLB_VERSION,
)


def pack_glb(data: dict[str, Any], bin_data: bytes | None = None) -> bytes:
    """Serialize a glTF JSON dict and optional BIN payload into a spec-compliant GLB."""
    json_bytes = json.dumps(data, separators=(",", ":")).encode("utf-8")
    # glTF 2.0 JSON chunk must be padded with ASCII space (0x20) to a 4-byte boundary.
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    json_chunk = json_bytes + (b" " * json_pad)

    chunks = bytearray()
    chunks.extend(struct.pack("<II", len(json_chunk), GLB_CHUNK_TYPE_JSON))
    chunks.extend(json_chunk)

    if bin_data is not None:
        # glTF 2.0 BIN chunk must be padded with null bytes (0x00) to a 4-byte boundary.
        bin_pad = (4 - (len(bin_data) % 4)) % 4
        padded_bin = bin_data + (b"\x00" * bin_pad)
        chunks.extend(struct.pack("<II", len(padded_bin), GLB_CHUNK_TYPE_BIN))
        chunks.extend(padded_bin)

    total_length = GLB_HEADER_SIZE + len(chunks)
    header = struct.pack("<III", GLB_MAGIC, GLB_VERSION, total_length)
    return header + bytes(chunks)


def build_valid_gltf_and_bin(
    *,
    num_triangles: int = 2,
    include_normals: bool = True,
    include_texcoords: bool = True,
    external_bin_uri: str | None = None,
) -> tuple[dict[str, Any], bytes]:
    """Build a valid glTF 2.0 single-mesh document with real binary attribute buffers."""
    # Use a minimal 3-vertex triangle layout; index buffer references vertices 0, 1, 2 repeatedly.
    positions = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    normals = struct.pack("<9f", 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 1.0)
    texcoords = struct.pack("<6f", 0.0, 0.0, 1.0, 0.0, 0.0, 1.0)

    index_count = num_triangles * 3
    indices = struct.pack(f"<{index_count}H", *([0, 1, 2] * num_triangles))

    blob = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    attributes: dict[str, int] = {}

    def _append_view(raw: bytes) -> int:
        # Align each view offset to 4 bytes for clean glTF compliance.
        pad = (4 - (len(blob) % 4)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        offset = len(blob)
        blob.extend(raw)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(raw)})
        return bv_idx

    pos_bv = _append_view(positions)
    attributes["POSITION"] = len(accessors)
    accessors.append(
        {
            "bufferView": pos_bv,
            "componentType": 5126,
            "count": 3,
            "type": "VEC3",
            "min": [0.0, 0.0, 0.0],
            "max": [1.0, 1.0, 0.0],
        }
    )

    if include_normals:
        norm_bv = _append_view(normals)
        attributes["NORMAL"] = len(accessors)
        accessors.append(
            {
                "bufferView": norm_bv,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
            }
        )

    if include_texcoords:
        uv_bv = _append_view(texcoords)
        attributes["TEXCOORD_0"] = len(accessors)
        accessors.append(
            {
                "bufferView": uv_bv,
                "componentType": 5126,
                "count": 3,
                "type": "VEC2",
            }
        )

    idx_bv = _append_view(indices)
    indices_acc_idx = len(accessors)
    accessors.append(
        {
            "bufferView": idx_bv,
            "componentType": 5123,
            "count": index_count,
            "type": "SCALAR",
        }
    )

    buffer_entry: dict[str, Any] = {"byteLength": len(blob)}
    if external_bin_uri is not None:
        buffer_entry["uri"] = external_bin_uri

    gltf: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "meshguard-test-fixture"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "RootMesh", "mesh": 0}],
        "meshes": [
            {
                "name": "Quad",
                "primitives": [
                    {
                        "attributes": attributes,
                        "indices": indices_acc_idx,
                        "mode": 4,
                    }
                ],
            }
        ],
        "buffers": [buffer_entry],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    return gltf, bytes(blob)


def write_glb_fixture(
    path: Path,
    *,
    num_triangles: int = 2,
    include_normals: bool = True,
    include_texcoords: bool = True,
    mutate: Any = None,
) -> Path:
    """Write a valid (or mutated) GLB file to disk."""
    gltf, blob = build_valid_gltf_and_bin(
        num_triangles=num_triangles,
        include_normals=include_normals,
        include_texcoords=include_texcoords,
    )
    if mutate is not None:
        gltf = copy.deepcopy(gltf)
        maybe_blob = mutate(gltf, bytearray(blob))
        if isinstance(maybe_blob, (bytes, bytearray)):
            blob = bytes(maybe_blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pack_glb(gltf, blob))
    return path


def write_gltf_fixture(
    path: Path,
    *,
    bin_name: str = "geometry.bin",
    write_bin: bool = True,
    num_triangles: int = 2,
    include_normals: bool = True,
    include_texcoords: bool = True,
    mutate: Any = None,
) -> Path:
    """Write a valid (or mutated) .gltf file and optional external .bin sidecar."""
    gltf, blob = build_valid_gltf_and_bin(
        num_triangles=num_triangles,
        include_normals=include_normals,
        include_texcoords=include_texcoords,
        external_bin_uri=bin_name,
    )
    if mutate is not None:
        gltf = copy.deepcopy(gltf)
        maybe_blob = mutate(gltf, bytearray(blob))
        if isinstance(maybe_blob, (bytes, bytearray)):
            blob = bytes(maybe_blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    if write_bin:
        (path.parent / bin_name).write_bytes(blob)
    path.write_text(json.dumps(gltf, indent=2), encoding="utf-8")
    return path
