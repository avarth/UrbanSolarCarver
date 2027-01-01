# Quick Start

## Python API

Run the full pipeline in one call:

```python
from urbansolarcarver import load_config, run_pipeline

cfg = load_config("config.yaml")
result = run_pipeline(cfg, out_dir="./outputs")
print(f"Carved mesh: {result.exporting.export_path}")
```

Or run stages individually for finer control:

```python
from urbansolarcarver import load_config, preprocessing, thresholding, exporting
from pathlib import Path

cfg = load_config("config.yaml")

# Stage 1: compute per-voxel carving scores
pre = preprocessing(cfg, Path("outputs/preprocessing"))

# Stage 2: apply threshold to create binary mask
thr = thresholding(pre, cfg, Path("outputs/thresholding"))

# Stage 3: reconstruct mesh from mask
exp = exporting(thr, cfg, Path("outputs/exporting"))
```

The decomposed workflow lets you re-run thresholding with different parameters without recomputing scores.

Relative paths inside `config.yaml` are resolved against the YAML file's folder; the `out_dir` arguments above are relative to the current directory.

### A complete example

`examples/run_from_python.py` runs on the example files of the repository, without the app:

```bash
python examples/run_from_python.py --out outputs
```

It keeps the daylight of the neighbours' windows, carves again from the same scores with more daylight to keep, then adds a second criterion for the sun on their roofs and fills the result with floors. Copy it as the start of your own script, or give it to an AI assistant together with the [configuration reference](configuration.md) and the [API reference](../api/index.md).

## CLI

```bash
# Run stages sequentially
urbansolarcarver preprocessing -c config.yaml
urbansolarcarver thresholding -c config.yaml -f outputs/preprocessing/manifest.json
urbansolarcarver exporting -c config.yaml -f outputs/thresholding/manifest.json

# Override config values on the fly
urbansolarcarver preprocessing -c config.yaml -o voxel_size=0.5 -o mode=irradiance

# View all config options
urbansolarcarver schema
```

## Input Requirements

- **Max volume mesh**: watertight mesh (PLY recommended; any format Trimesh reads) representing the theoretical maximum buildable volume.
- **Test surface mesh**: planar faces whose solar/daylight access is to be protected. Each face must be a flat panel.
- **EPW weather file**: hourly climate data for the site location (required for `time-based`, `irradiance` and `benefit`; not used by `daylight`, `tilted_plane` or `radiative_cooling`).
- All meshes must share the same coordinate system and units (meters recommended).
