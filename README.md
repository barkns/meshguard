# meshguard

Headless glTF 2.0 / GLB 3D asset linter and validation CLI for CI/CD pipelines.

## Why

3D asset export bugs routinely slip past code review and only surface inside a game engine or WebGL runtime: unapplied Blender root scales, mirrored transforms with inverted normals, missing UV channels, broken skin joint indices, oversized embedded textures, or stray external file references. `meshguard` parses `.gltf` JSON and `.glb` binary containers directly using the Python standard library with zero runtime dependencies and no GPU or GUI required, so asset checks run quickly inside GitHub Actions, pre-commit hooks, and export scripts.

## Installation

Requires Python 3.10 or newer.

```bash
pip install git+https://github.com/barkns/meshguard.git
```

For local development:

```bash
git clone https://github.com/barkns/meshguard.git
cd meshguard
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Usage

Validate individual files or recursively scan asset directories:

```bash
meshguard assets/
meshguard character.glb --preset mobile --fail-on warning
meshguard assets/ --format json
meshguard assets/ --format sarif > meshguard.sarif
```

Captured terminal output from scanning a directory with two clean props and one broken character GLB under `--preset mobile`:

```text
$ meshguard assets --preset mobile
assets/characters/hero.glb
  ERROR    MG203  nodes[0] (Armature)             Negative scale [-1, 1, 1] flips winding and inverts normals
  ERROR    MG302  skins[0] (HeroRig).joints[2]    Joint node index 99 is out of range (nodes count: 2)
  WARNING  MG101  meshes                          Asset has 32,000 triangles (limit: 25,000)
  WARNING  MG102  meshes[0] (Quad).primitives[0]  Primitive is missing TEXCOORD_0 attribute
  WARNING  MG201  nodes[0] (Armature)             Unapplied non-identity root scale [-1, 1, 1] (expected [1, 1, 1])
  WARNING  MG202  nodes[1] (Body)                 Non-uniform scale [1, 1.25, 1] on mesh or skinned node

Checked 3 files: 2 errors, 4 warnings, 0 info
```

### CLI Options

| Flag | Description |
| --- | --- |
| `--preset {default,webgl,mobile,strict}` | Built-in budget and severity preset |
| `--config PATH` | Explicit path to `meshguard.toml` (auto-loaded from cwd if present) |
| `--format {text,json,sarif}` | Output format (`text` by default) |
| `--fail-on {error,warning}` | Minimum severity that returns exit code `1` (`error` by default) |
| `-q`, `--quiet` | Omit summary line in `text` output; print nothing when clean |
| `-V`, `--version` | Print installed version and exit |

### Exit Codes

- `0`: All files parsed and no findings met or exceeded `--fail-on`.
- `1`: One or more findings met or exceeded `--fail-on`.
- `2`: CLI usage error, invalid configuration, missing path, or malformed `.gltf`/`.glb` container.

## Presets and Configuration

| Preset | Max Triangles | Max Vertices | Max Joints | Max Depth | Max Embedded Image | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `default` | 100,000 | 100,000 | 128 | 32 | 2 MiB | Default severities |
| `webgl` | 50,000 | 50,000 | 64 | 24 | 1 MiB | WebGL / Three.js targets |
| `mobile` | 25,000 | 25,000 | 48 | 16 | 512 KiB | Mobile GPU joint and memory limits |
| `strict` | 50,000 | 50,000 | 64 | 16 | 1 MiB | Promotes all warnings to errors |

Place a `meshguard.toml` file in your repository root (or pass `--config`) to override thresholds or rule severities:

```toml
preset = "webgl"

[thresholds]
max_triangles = 60000
max_vertices = 60000
max_mesh_triangles = 30000
max_joints = 64
max_node_depth = 24
max_embedded_image_bytes = 1048576
require_normals = true
require_texcoord_0 = true

[rules]
disabled = ["MG404"]

[rules.severity]
MG101 = "error"
MG201 = "info"
```

## Rule Reference

| Rule | Category | Default | Description |
| --- | --- | --- | --- |
| `MG101` | Geometry | `warning` | Total or per-mesh triangle/vertex count exceeds configured budget |
| `MG102` | Geometry | `warning` | Surface primitive is missing `NORMAL` or `TEXCOORD_0` vertex attribute |
| `MG103` | Geometry | `error` | Mesh has no primitives or primitive produces zero geometry |
| `MG104` | Geometry | `error` | Primitive, morph target, or animation sampler references an invalid accessor index |
| `MG201` | Transforms | `warning` | Root scene node has an unapplied non-identity scale transform |
| `MG202` | Transforms | `warning` | Mesh, skinned, or joint node has non-uniform scale axes |
| `MG203` | Transforms | `error` | Node has negative scale or negative 4x4 matrix determinant (inverted normals) |
| `MG204` | Transforms | `error` | Node TRS or matrix array contains `NaN`, `Inf`, or wrong element count |
| `MG301` | Rigging | `warning` | Skin joint count exceeds configured limit |
| `MG302` | Rigging | `error` | Skin joint or skeleton root node index is outside the `nodes` array |
| `MG303` | Rigging | `error` | Skin `joints` length mismatches `inverseBindMatrices` accessor count or type |
| `MG304` | Rigging | `warning` | Node hierarchy depth exceeds limit or contains a cycle |
| `MG401` | Buffers | `warning` | Embedded base64 data-URI or `bufferView` image exceeds byte size budget |
| `MG402` | Buffers | `error` | External `.bin` or image URI file is missing on disk or truncated |
| `MG403` | Buffers | `error` | External URI contains path traversal (`..`), absolute path, or `file://` scheme |
| `MG404` | Buffers | `warning` | Buffer or image is not referenced by any `bufferView` or `texture` |

## GitHub Actions

```yaml
name: Validate 3D Assets

on: [push, pull_request]

jobs:
  meshguard:
    runs-on: ubuntu-latest
    permissions:
      security-events: write
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/barkns/meshguard.git
      - name: Lint glTF/GLB assets
        run: meshguard assets/ --preset webgl --format sarif > meshguard.sarif
      - name: Upload SARIF report
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: meshguard.sarif
```

## License

MIT License. See [LICENSE](LICENSE).
