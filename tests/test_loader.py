from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from meshguard.loader import (
    GLB_CHUNK_TYPE_BIN,
    GLB_CHUNK_TYPE_JSON,
    GLB_HEADER_SIZE,
    GLB_MAGIC,
    GLB_VERSION,
    load_asset,
)
from meshguard.models import AssetLoadError
from tests.fixtures import build_valid_gltf_and_bin, pack_glb, write_glb_fixture, write_gltf_fixture


def test_load_valid_glb(tmp_path: Path) -> None:
    glb_path = write_glb_fixture(tmp_path / "valid.glb")
    doc = load_asset(glb_path)
    assert doc.file_format == "glb"
    assert doc.data["asset"]["version"] == "2.0"
    assert doc.bin_chunk is not None
    assert doc.bin_chunk_length is not None
    assert doc.bin_chunk_length % 4 == 0
    assert doc.file_size == glb_path.stat().st_size


def test_load_valid_glb_without_bin_chunk(tmp_path: Path) -> None:
    data = {"asset": {"version": "2.0"}}
    glb_path = tmp_path / "json_only.glb"
    glb_path.write_bytes(pack_glb(data, bin_data=None))

    doc = load_asset(glb_path)
    assert doc.file_format == "glb"
    assert doc.bin_chunk is None
    assert doc.bin_chunk_length is None


def test_load_valid_glb_with_bin_alignment_padding(tmp_path: Path) -> None:
    # 5-byte buffer padded to 8 bytes (3 zero padding bytes is legal per glTF 2.0).
    data = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 5}]}
    glb_path = tmp_path / "padded.glb"
    glb_path.write_bytes(pack_glb(data, bin_data=b"abcde"))

    doc = load_asset(glb_path)
    assert doc.bin_chunk_length == 8
    assert doc.bin_chunk == b"abcde\x00\x00\x00"


def test_load_valid_glb_ignores_unknown_trailing_chunk(tmp_path: Path) -> None:
    gltf, blob = build_valid_gltf_and_bin()
    base = bytearray(pack_glb(gltf, blob))
    extra_chunk = struct.pack("<II", 4, 0x58585858) + b"TEST"
    base.extend(extra_chunk)
    struct.pack_into("<I", base, 8, len(base))

    glb_path = tmp_path / "extra_chunk.glb"
    glb_path.write_bytes(bytes(base))
    doc = load_asset(glb_path)
    assert doc.file_format == "glb"


def test_load_valid_gltf(tmp_path: Path) -> None:
    gltf_path = write_gltf_fixture(tmp_path / "valid.gltf")
    doc = load_asset(gltf_path)
    assert doc.file_format == "gltf"
    assert doc.bin_chunk is None
    assert doc.data["asset"]["version"] == "2.0"


def test_glb_truncated_header_raises(tmp_path: Path) -> None:
    path = tmp_path / "short.glb"
    path.write_bytes(b"glTF\x02\x00")
    with pytest.raises(AssetLoadError, match="Truncated GLB header"):
        load_asset(path)


def test_glb_invalid_magic_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad_magic.glb"
    path.write_bytes(struct.pack("<III", 0xDEADBEEF, GLB_VERSION, 12))
    with pytest.raises(AssetLoadError, match="Invalid GLB magic"):
        load_asset(path)


def test_glb_unsupported_version_raises(tmp_path: Path) -> None:
    path = tmp_path / "v1.glb"
    path.write_bytes(struct.pack("<III", GLB_MAGIC, 1, 12))
    with pytest.raises(AssetLoadError, match="Unsupported GLB version"):
        load_asset(path)


def test_glb_length_mismatch_raises(tmp_path: Path) -> None:
    glb = bytearray(pack_glb({"asset": {"version": "2.0"}}))
    struct.pack_into("<I", glb, 8, len(glb) + 8)
    path = tmp_path / "mismatch.glb"
    path.write_bytes(bytes(glb))
    with pytest.raises(AssetLoadError, match="GLB length mismatch"):
        load_asset(path)


def test_glb_unaligned_chunk_length_raises(tmp_path: Path) -> None:
    json_payload = b'{"asset":{"version":"2.0"}}'  # 27 bytes, not multiple of 4
    # Pad the total file length to 4 bytes while keeping chunkLength unaligned (27).
    raw = (
        struct.pack("<III", GLB_MAGIC, GLB_VERSION, 12 + 8 + len(json_payload) + 1)
        + struct.pack("<II", len(json_payload), GLB_CHUNK_TYPE_JSON)
        + json_payload
        + b" "
    )
    path = tmp_path / "unaligned_chunk.glb"
    path.write_bytes(raw)
    with pytest.raises(AssetLoadError, match="not 4-byte aligned"):
        load_asset(path)


def test_glb_first_chunk_not_json_raises(tmp_path: Path) -> None:
    raw = (
        struct.pack("<III", GLB_MAGIC, GLB_VERSION, GLB_HEADER_SIZE + 8 + 4)
        + struct.pack("<II", 4, GLB_CHUNK_TYPE_BIN)
        + b"\x00\x00\x00\x00"
    )
    path = tmp_path / "bin_first.glb"
    path.write_bytes(raw)
    with pytest.raises(AssetLoadError, match="First GLB chunk"):
        load_asset(path)


def test_glb_truncated_chunk_body_raises(tmp_path: Path) -> None:
    raw = (
        struct.pack("<III", GLB_MAGIC, GLB_VERSION, GLB_HEADER_SIZE + 8 + 4)
        + struct.pack("<II", 16, GLB_CHUNK_TYPE_JSON)
        + b"    "
    )
    path = tmp_path / "trunc_chunk.glb"
    path.write_bytes(raw)
    with pytest.raises(AssetLoadError, match="Truncated GLB chunk"):
        load_asset(path)


def test_glb_bin_chunk_smaller_than_declared_buffer_raises(tmp_path: Path) -> None:
    data = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 64}]}
    path = tmp_path / "short_bin.glb"
    path.write_bytes(pack_glb(data, bin_data=b"\x00" * 16))
    with pytest.raises(AssetLoadError, match="smaller than buffers\\[0\\]\\.byteLength"):
        load_asset(path)


def test_glb_missing_bin_chunk_for_embedded_buffer_raises(tmp_path: Path) -> None:
    data = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 16}]}
    path = tmp_path / "no_bin.glb"
    path.write_bytes(pack_glb(data, bin_data=None))
    with pytest.raises(AssetLoadError, match="no BIN chunk is present"):
        load_asset(path)


def test_glb_excess_bin_padding_raises(tmp_path: Path) -> None:
    data = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}]}
    path = tmp_path / "excess_pad.glb"
    path.write_bytes(pack_glb(data, bin_data=b"\x00" * 16))
    with pytest.raises(AssetLoadError, match="more than 3 alignment padding bytes"):
        load_asset(path)


def test_gltf_invalid_json_and_version_errors(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.gltf"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(AssetLoadError, match="Invalid glTF JSON"):
        load_asset(bad_json)

    v1 = tmp_path / "v1.gltf"
    v1.write_text(json.dumps({"asset": {"version": "1.0"}}), encoding="utf-8")
    with pytest.raises(AssetLoadError, match="Unsupported glTF asset.version"):
        load_asset(v1)


def test_load_unsupported_extension_and_missing_file(tmp_path: Path) -> None:
    txt = tmp_path / "model.obj"
    txt.write_text("v 0 0 0\n", encoding="utf-8")
    with pytest.raises(AssetLoadError, match="Unsupported file extension"):
        load_asset(txt)

    with pytest.raises(AssetLoadError, match="File not found"):
        load_asset(tmp_path / "does_not_exist.glb")
