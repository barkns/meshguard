from __future__ import annotations

import base64
from pathlib import Path

from meshguard.loader import load_asset
from meshguard.models import RuleConfig
from meshguard.rules.buffers import check_buffers
from tests.fixtures import write_glb_fixture, write_gltf_fixture


def test_valid_external_and_extension_referenced_resources(tmp_path: Path) -> None:
    tex_dir = tmp_path / "textures"
    tex_dir.mkdir()
    (tex_dir / "albedo map.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    (tex_dir / "normal.ktx2").write_bytes(b"KTX2" + b"\x00" * 16)

    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["images"] = [
            {"name": "Albedo", "uri": "textures/albedo%20map.png"},
            {"name": "NormalKtx", "uri": "textures/normal.ktx2"},
        ]
        gltf["textures"] = [
            {"source": 0},
            {"extensions": {"KHR_texture_basisu": {"source": 1}}},
        ]

    path = write_gltf_fixture(tmp_path / "scene.gltf", mutate=_mutate)
    assert check_buffers(load_asset(path), RuleConfig()) == []


def test_mg401_oversized_data_uri_and_buffer_view_images(tmp_path: Path) -> None:
    raw_bytes = b"\x00" * 2048
    encoded = base64.b64encode(raw_bytes).decode("ascii")

    def _mutate(gltf: dict, blob: bytearray) -> bytearray:
        pad = (4 - (len(blob) % 4)) % 4
        blob.extend(b"\x00" * pad)
        offset = len(blob)
        blob.extend(b"\x01" * 4096)
        gltf["buffers"][0]["byteLength"] = len(blob)
        bv_idx = len(gltf["bufferViews"])
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": offset, "byteLength": 4096})
        gltf["images"] = [
            {"name": "InlinePng", "uri": f"data:image/png;base64,{encoded}"},
            {"name": "PackedPng", "bufferView": bv_idx, "mimeType": "image/png"},
        ]
        gltf["textures"] = [{"source": 0}, {"source": 1}]
        return blob

    path = write_glb_fixture(tmp_path / "big_images.glb", mutate=_mutate)
    findings = check_buffers(load_asset(path), RuleConfig(max_embedded_image_bytes=1024))
    mg401 = [f for f in findings if f.rule_id == "MG401"]
    assert len(mg401) == 2
    assert {f.details["storage"] for f in mg401} == {"data_uri", "buffer_view"}
    assert {f.details["bytes"] for f in mg401} == {2048, 4096}


def test_mg402_missing_and_truncated_external_files(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["images"] = [{"name": "MissingAlbedo", "uri": "textures/missing.png"}]
        gltf["textures"] = [{"source": 0}]

    missing_path = write_gltf_fixture(
        tmp_path / "missing.gltf",
        write_bin=False,
        mutate=_mutate,
    )
    findings = check_buffers(load_asset(missing_path), RuleConfig())
    mg402 = [f for f in findings if f.rule_id == "MG402"]
    assert len(mg402) == 2

    # Truncated .bin sidecar file.
    trunc_dir = tmp_path / "trunc"
    trunc_path = write_gltf_fixture(trunc_dir / "trunc.gltf", write_bin=True)
    (trunc_dir / "geometry.bin").write_bytes(b"\x00" * 4)
    trunc_findings = check_buffers(load_asset(trunc_path), RuleConfig())
    assert any(f.rule_id == "MG402" and "truncated" in f.message for f in trunc_findings)


def test_mg403_path_traversal_and_absolute_uris(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["buffers"][0]["uri"] = "../escape.bin"
        gltf["images"] = [
            {"uri": "/etc/passwd"},
            {"uri": "C:\\Windows\\win.ini"},
            {"uri": "sub/%2e%2e/%2e%2e/secret.png"},
            {"uri": "file:///tmp/tex.png"},
        ]
        gltf["textures"] = [{"source": i} for i in range(4)]

    path = write_gltf_fixture(tmp_path / "unsafe.gltf", write_bin=False, mutate=_mutate)
    findings = check_buffers(load_asset(path), RuleConfig())
    mg403 = [f for f in findings if f.rule_id == "MG403"]
    assert len(mg403) == 5
    # Unsafe URIs must not fall through to disk probing in MG402.
    assert [f for f in findings if f.rule_id == "MG402"] == []


def test_mg404_unreferenced_buffers_and_images(tmp_path: Path) -> None:
    def _mutate(gltf: dict, _blob: bytearray) -> None:
        gltf["buffers"].append({"name": "OrphanBuf", "uri": "geometry.bin", "byteLength": 16})
        gltf["images"] = [{"name": "OrphanImg", "uri": "data:image/png;base64,AA=="}]

    path = write_gltf_fixture(tmp_path / "orphans.gltf", mutate=_mutate)
    findings = check_buffers(load_asset(path), RuleConfig())
    mg404 = [f for f in findings if f.rule_id == "MG404"]
    assert len(mg404) == 2
    assert {f.details["resource"] for f in mg404} == {"buffer", "image"}
