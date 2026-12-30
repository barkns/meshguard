# Changelog

All notable changes to this project will be documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-30

### Added

- Binary `.glb` container parser validating 12-byte header magic, version 2, total file length, 4-byte chunk alignment, JSON/BIN chunk ordering, and `buffers[0].byteLength` consistency.
- glTF 2.0 `.gltf` JSON parser and document structure checks.
- Geometry rules (`MG101`-`MG104`) covering primitive draw-mode triangle/vertex budgets, `NORMAL`/`TEXCOORD_0` presence, empty meshes/primitives, and accessor index bounds.
- Transform rules (`MG201`-`MG204`) covering unapplied root scales, non-uniform scale on mesh/skinned nodes, negative scale and 4x4 matrix determinants, and non-finite `NaN`/`Inf` values.
- Rigging rules (`MG301`-`MG304`) covering skin joint count budgets, joint/skeleton index validation, `inverseBindMatrices` count/type matching, and iterative node hierarchy depth and cycle detection.
- Buffer and resource integrity rules (`MG401`-`MG404`) covering embedded image byte budgets, missing or truncated external files, URI path traversal and absolute paths, and unreferenced buffers/images.
- Built-in presets (`default`, `webgl`, `mobile`, `strict`) and `meshguard.toml` configuration overrides using `tomllib` on Python 3.11+ with a pure-stdlib fallback for Python 3.10.
- Plain-text, JSON, and SARIF 2.1.0 output reporters and the `meshguard` CLI.
