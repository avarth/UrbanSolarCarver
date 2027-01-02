# Configuration

USC uses YAML configuration files. Mode-specific templates are in `configs/`. Relative paths inside a config file (meshes, including `context_path`, `terrain_path` and `kept_volume_path`, EPW, `out_dir`, `simulated_weights_path`) are resolved against the folder that contains the YAML file.

From Python, `load_config(path, overrides)` reads a file and `build_config(values)` validates values you already hold; both raise `ConfigError`, which lists the field and message of every problem. A new project of the browser app starts from the starting values of its mode; `build_config_from_mode_starting_values(values)` does the same in Python. The starting values are the analysis period for `time-based` (21 Dec, 10:00 to 14:00), `irradiance` (the full year) and `benefit` (15 Oct 07:00 to 15 Apr 19:00), and `tilted_plane_angle_deg: 45` for `tilted_plane`; the templates in `configs/` repeat them. They do not change the schema defaults.

## Minimal configs by mode

Required parameters vary by mode. Every config needs `max_volume_path`, `test_surface_path`, and `out_dir`; `mode` defaults to `time-based`. `time-based`, `irradiance` and `benefit` also require an analysis period, and `epw_path`; `time-based` can take `latitude`, `longitude` and `time_zone` instead of the file. `daylight`, `tilted_plane`, `radiative_cooling` and `view` need neither, and USC warns if you set settings the chosen mode does not use.

Two optional meshes describe what is around (or inside) the site and stays, in every mode: `context_path` (existing buildings and large trees) and `terrain_path` (the ground, an open sheet is fine). Leave them out and the run is the same as without them. See [Context and terrain](../modes.md#context-and-terrain).

```yaml
context_path: "path/to/surroundings.ply"   # optional
terrain_path: "path/to/terrain.ply"        # optional
```

=== "tilted_plane"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    out_dir: "outputs"
    mode: "tilted_plane"
    voxel_size: 1.0
    tilted_plane_angle_deg: 45.0   # single angle, or list of 8 for octants
    ```

=== "time-based"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    epw_path: "path/to/weather.epw"
    out_dir: "outputs"
    mode: "time-based"
    voxel_size: 1.0
    start_month: 12
    start_day: 21
    start_hour: 9
    end_month: 12
    end_day: 21
    end_hour: 15
    ```

=== "irradiance"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    epw_path: "path/to/weather.epw"
    out_dir: "outputs"
    mode: "irradiance"
    voxel_size: 1.0
    start_month: 1
    start_day: 1
    start_hour: 8
    end_month: 12
    end_day: 31
    end_hour: 18
    performance_kept: 0.7   # share of what an empty site gives the test surfaces (above 0 to 1)
    ```

=== "benefit"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    epw_path: "path/to/weather.epw"
    out_dir: "outputs"
    mode: "benefit"
    voxel_size: 1.0
    start_month: 10
    start_day: 1
    start_hour: 8
    end_month: 4
    end_day: 30
    end_hour: 16
    balance_temperature: 18.0
    balance_offset: 2.0
    performance_kept: 0.7   # share of what an empty site gives the test surfaces (above 0 to 1)
    ```

=== "daylight"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    out_dir: "outputs"
    mode: "daylight"
    voxel_size: 1.0
    performance_kept: 0.7   # share of what an empty site gives the test surfaces (above 0 to 1)
    ```

=== "radiative_cooling"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    out_dir: "outputs"
    mode: "radiative_cooling"
    voxel_size: 1.0
    dew_point_celsius: 14.0
    bliss_k: 1.8
    performance_kept: 0.7   # share of what an empty site gives the test surfaces (above 0 to 1)
    ```

=== "view"

    ```yaml
    max_volume_path: "path/to/maxVolume.ply"
    test_surface_path: "path/to/testSurfaces.ply"
    out_dir: "outputs"
    mode: "view"
    voxel_size: 1.0
    threshold: "view_from_height"   # the default; "view_kept" keeps a share of the view instead
    view_from_height_m: 12.0        # test points 12 m or more above the lowest one keep their whole view
    view_regions:
      - name: Sea
        outline: [[190, -6], [260, -6], [260, 0], [190, 0]]   # [bearing, altitude] corners, degrees
        starts_at_m: 400.0
    ```

## Key parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `criteria` | `null` | A list of criteria carved in sequence on one voxel grid, each deciding among the voxels the one before it kept. With `criteria:` present, `mode`, `test_surface_path`, the carving rule and the mode settings (the list is in [Criteria](../criteria.md#shared-settings-and-criterion-settings)) go inside each criterion, and every other key stays at the top level, shared by the chain. Run it with `usc run`; `load_config` refuses a chain file |
| `mode` | `"time-based"` | Carving mode (see [Modes](../modes.md)) |
| `context_path` | `null` | Optional mesh of the existing surroundings that stay (buildings, large trees). Rays that hit it are dropped before scoring, and every voxel column of the maximum volume it overlaps is removed. Not for balconies or shading devices |
| `sky_obstacles` | `null` | Directions that block sun and sky in every ray-based mode and in Simulate, for things too far to model as context (a ridge, a distant tower): a list of `{name, outlines}`, each outline a list of `[bearing, altitude]` corners in degrees, bearing clockwise from north. Views criteria and the angle rule ignore them. The app writes it from ticked distant features ([details](../modes.md#band-obstacles)) |
| `terrain_path` | `null` | Optional terrain mesh. Rays that hit it are dropped, and only the voxels below the ground are removed, so the site stays buildable above it |
| `kept_volume_path` | `null` | Optional closed mesh of a volume that is never carved, for example everything below a base height. The occupied voxels whose centres lie inside it are kept by every criterion, and the threshold decides among the other voxels only. The performance is measured with the kept volume in place, so a high `performance_kept` can be out of reach. Read by thresholding, so a change re-runs thresholding and not the analysis. Each closed body counts on its own, so overlapping bodies are fine |
| `context_blocks_rays` | true | With context or terrain, in the ray-based modes: drop the rays that hit them before scoring. `false` keeps the voxels they remove and their solid mass, but drops no ray, to compare with the carving that ignores them. The performance is measured with the context and the terrain blocking, as in Simulate, whatever this switch says |
| `voxel_size` | 1.0 | Voxel edge length in meters (0.01-100) |
| `grid_step` | `null` | Surface sampling spacing in meters; `null` = half the voxel size. An explicit value must be <= voxel_size |
| `ray_length` | 3000.0 | Maximum ray cast distance in meters. A ray stops where it leaves the voxel grid, so a length beyond the grid costs nothing |
| `threshold` | mode default | `performance_kept` for the weighted modes, `view_from_height` for `view`, `0` for `time-based`, unset for `tilted_plane`. See [Thresholding strategies](#thresholding-strategies) below |
| `performance_kept` | 0.7 | `daylight`, `irradiance`, `benefit` and `radiative_cooling`: the performance to keep, above 0 and at most 1. It is what reaches the test surfaces after the carving, as a share of what an empty site gives them; thresholding removes the least volume that keeps it. A higher value removes more. Needs `performance_readout` |
| `score_smoothing` | `null` | Gaussian blur radius (m) on the scores before thresholding; `null` = 1.1 x voxel_size, 0 = off. Weighted modes only |
| `carve_above` | true | Carve all occupied voxels above the lowest carved region in each column, so the result is a buildable height field without floating mass (empty cells such as a ground-floor passage never trigger it). `false` keeps mass that floats above carved zones but casts no violating shadow |
| `carve_above_min_consecutive` | 1 | Min consecutive carved voxels to trigger carve_above (2-3 avoid column removal from stray single voxels; shorter runs stay carved) |
| `ground_floor_height` | 5.0 | Massing: height of the ground floor (m), at least `voxel_size`. See [Floor-plate massing](../massing.md) |
| `floor_height` | 3.0 | Massing: height of every floor above the ground floor (m), at least `voxel_size` |
| `min_plate_dimension` | 3.0 | Massing: side of the square module and about the smallest width of a floor plate (m), at least `voxel_size` |
| `plate_tolerance` | 0.2 | Massing: largest share of a module's volume on a floor outside the carved envelope; plates never leave the maximum volume |
| `plate_stacking` | supported | Massing: `supported` builds a module only where it is built on the floor below; `free` decides each floor on its own |
| `max_slope_deg` | 75 (weighted modes except `view`), off otherwise | Steepest rise (degrees) of the kept volume after carve_above, measured against median heights, so two neighboring columns can differ by more; taller columns are cut into ramps, which removes cliffs and spires. `90` = off. It acts whatever the threshold is, and the volume it took is reported. Under `performance_kept` the performance is measured after it, so it can leave more than the share asked |
| `apply_smoothing` | false | SDF smoothing + marching cubes instead of cubic mesh |
| `min_voxels` | 300 | Remove connected voxel clusters smaller than this |
| `final_mesh_format` | `"ply"` | Mesh format of the envelope and the massing plates: `ply`, `obj`, `stl`, or `glb` (massing writes `plates.obj` as well) |
| `device` | `"auto"` | `"auto"`, `"cpu"`, or `"cuda"` |
| `performance_readout` | true | Write what thresholding needs to carve by `performance_kept` and to report the performance and the volume of a carving: preprocessing saves `performance_measure.npz` for `daylight`, `irradiance`, `benefit` and `radiative_cooling`. A config of these modes with `false` and no numeric `threshold` is refused when it is loaded, and `performance_kept` over an analysis without the file stops with a message to run preprocessing again. At a numeric threshold it changes no voxel. The setting acts at preprocessing (`false` = not written, which also saves one trace of the rays there); thresholding reports the performance whenever the analysis has the file. On the District of many buildings example (RTX 3060) thresholding takes 9.5 s for a first carving at `performance_kept: 0.9`, 2.6 s when only the share changed in the same output folder, 9.35 s for a first carving at a numeric cutoff with the readout on, and 0.93 s at a cutoff with `false`. For a sweep over cutoffs, run preprocessing with `false` |
| `diagnostics` | false | Add detailed score statistics (median, std, percentiles) to the diagnostics JSON. Basic statistics and timings are always written |
| `diagnostic_plots` | false | Write plot images (score histograms, sky-patch weight plots, threshold histogram) |

## Mode-specific parameters

| Parameter | Modes | Description |
|-----------|-------|-------------|
| `epw_path` | `time-based`, `irradiance`, `benefit` | Path to EPW weather file (`time-based` can do without it when the location is given) |
| `latitude`, `longitude`, `time_zone` | `time-based`, `irradiance`, `benefit` | The site's location, all three or none (default none: the weather file's location). See [the site's location](../modes.md#the-sites-location-latitude-longitude-time_zone) |
| `start_month` .. `end_hour` | `time-based`, `irradiance`, `benefit` | Analysis period (or one `analysis_period:` mapping with Ladybug `AnalysisPeriod.to_dict()` keys) |
| `sun_steps_per_hour` | `time-based` | Sun positions per hour (default 12 = every 5 min; Ladybug timesteps 1-60) |
| `min_altitude` | `time-based` | Ignore sun positions below this altitude in degrees (default 5.0) |
| `time_basis` | `time-based` | Clock of the analysis period's hours: `standard` (default, the local standard time of the EPW, or of `time_zone` with a typed location), `daylight_saving` (standard time + 1 h on every date) or `solar` (true solar time, 12:00 = solar noon). Only `standard` is accepted in `irradiance` and `benefit`, whose hourly EPW records are in standard time ([details](../modes.md#time-basis-standard-daylight-saving-or-solar-time-time_basis)) |
| `balance_temperature` | `benefit` | Free-running balance-point temperature (°C, default 15); unused when `simulated_weights_path` is set |
| `balance_offset` | `benefit` | Half the width of the dead band around the balance point (°C, default 2); unused when `simulated_weights_path` is set |
| `simulated_weights_path` | `benefit` | Path to a `simulated_weights.json` artifact (`usc simulate-weights`): simulated hourly weights replace the balance-point rule ([details](../modes.md#simulated-weights)) |
| `include_harm` | `benefit` | Experimental: subtract summer-overheating contributions per sky patch |
| `tilted_plane_angle_deg` | `tilted_plane` | Cut angle from 0 to 90 degrees (a number, or a list of 8 for the compass directions); lower angles remove more volume |
| `view_regions` | `view` | The regions of the view to keep, required: each has a `name`, an `outline` of `[bearing, altitude]` corners in degrees (bearing clockwise from north), or `outlines`, a list of such outlines (a cell belongs to the region when its centre lies inside any of them), and optionally `starts_at_m`, `level_m` and `colour` ([details](../modes.md#view)) |
| `view_targets` | `view` | Nearby surfaces to keep in view instead of `view_regions` (a criterion has one or the other): a list of `{name, path}`, `path` a surface file read like a test surface file (relative to the config's folder), names different. The sight lines end 1 cm in front of the faces, so the normals must face the test points. A target takes no space and is not removed from the maximum volume ([details](../modes.md#view-targets-nearby-things-given-as-geometry)) |
| `view_from_height_m` | `view` | Height in metres above the lowest test point of the criterion from which every test point keeps every sight line to the regions (at least 0, default 0); used by the `view_from_height` threshold, the mode's default. Score smoothing is never applied under it, and the slope limit is off unless `max_slope_deg` is set ([details](../modes.md#view)) |
| `view_kept` | `view` | Share of the view an empty site leaves that the carving keeps (above 0, at most 1, default 0.75); used by the `view_kept` threshold, which reads the cutoff from one trace that gives the view kept at every candidate cutoff |
| `dew_point_celsius` | `radiative_cooling` | Night-time dew point (°C, default 14) |
| `bliss_k` | `radiative_cooling` | Bliss angular-attenuation constant (default 1.8) |
| `min_sky_elevation_deg` | `radiative_cooling` | Give no weight in the scores to sky patches whose centre is below this angle in degrees (default 0: all patches). With `performance_kept` the share to keep still counts the whole sky, so the setting only changes which voxels are carved first |
| `rays_per_patch` | weighted modes, `view` | Shared by every criterion of a chain (set it at the top level). Rays per Tregenza sky patch from each test point: 1 (the patch centre), 4 (default), 9 or 16 (spread over the patch, repeatable), which close the gaps between patch centres far from the test surfaces ([details](../modes.md#sky-patches-and-rays-per-patch-rays_per_patch)) |
| `edge_taper` | weighted modes | Sample points closer than this (m) to their surface's edge count proportionally less in the scores (default 0 = off). With `performance_kept` the share to keep still counts these points in full, so the setting only changes which voxels are carved first. The browser UI shows it in Night cooling (`radiative_cooling`) only |

## Thresholding strategies

After preprocessing computes per-voxel obstruction scores, thresholding decides which voxels to remove. This is the main design control: it sets the trade-off between solar protection and buildable volume.

!!! note "Mode-specific threshold semantics"
    The strategies below apply to the **weighted modes** (`irradiance`, `benefit`, `daylight`, `radiative_cooling`) whose scores are continuous values.

    **`tilted_plane`** is strictly binary: a voxel either protrudes above the cut plane (removed) or it does not (kept). Do not set `threshold`; leave it unset (`None`). Setting a string method or a value > 0 raises a validation error.

    **`time-based`** scores are **shaded area x duration in m²·h** (how much protected surface the voxel shades, and for how long, during the period). Use a non-negative number: `threshold: 0` removes any voxel that shadows at any sampled moment (strict, default); `threshold: 5` lets each voxel cause up to 5 m²·h, and the kept voxels together can shade far more. See [Modes: violation-count thresholds](../modes.md#for-violation-count-modes-time-based-tilted_plane) for details.

**`performance_kept`** (the default of the weighted modes)
:   Removes the least volume that leaves the test surfaces a given share of what an empty site gives them. You set the performance, and the volume is the result. `performance_kept: 0.9` keeps 90% of what an empty site gives and removes more than `performance_kept: 0.7`. The share can also be written with the rule, `threshold: {method: performance_kept, value: 0.9}`. The share reached is at most 0.1 point below the share asked, except where no cut reaches it (the issue `performance_kept_not_reached`). When the least carving already gives the share asked, no score is cut. See [Performance and volume of a carving](../modes.md#performance-and-volume-of-a-carving).

**Numeric value** (e.g., `threshold: 0.35`)
:   Manual cutoff on the scores, in the mode's score unit: kWh for `irradiance` and `benefit`, m² of fully hidden sky for `daylight` and `radiative_cooling`, m²·h for `time-based` (see [Modes](../modes.md)). Carves all voxels scoring above this value. Set `diagnostic_plots: true` to get the score histogram and pick a value from it.

!!! tip
    The **decomposed pipeline** is designed for threshold exploration. Compute scores once (`preprocessing`), then re-run `thresholding` with different parameters; it takes seconds because the ray tracing is already done.

## CLI overrides

Any config value can be overridden from the command line:

```bash
urbansolarcarver preprocessing -c config.yaml     -o voxel_size=0.5     -o mode=irradiance     -o performance_kept=0.8
```

Relative paths given in overrides are resolved against the current directory, not the YAML's folder.

## Output structure

With the default output folders (`<out_dir>/preprocessing`, `<out_dir>/thresholding`, `<out_dir>/exporting`, and `<out_dir>/massing` when massing runs):

```
outputs/
  preprocessing/
    scores.npy, voxel_grid.npy, footprint.json, test_points.npy, test_normals.npy, manifest.json, diagnostics/
  thresholding/
    mask.npy, manifest.json, diagnostics/
  exporting/
    export.ply (or .obj/.stl/.glb), manifest.json, diagnostics/
  massing/
    plates.json, plates.obj (and plates.ply/.stl/.glb), manifest.json, diagnostics/
  run_report.md
```

Every manifest carries `usc_version`, the version of Urban Solar Carver that made it, and a `run_id`, new on each run of its stage; the manifests after preprocessing record the `run_id` they were built from. A stage refuses an upstream that was re-run since (`StageChainError`, naming the stage to re-run), so re-run preprocessing once for a run folder written by an earlier version.

Weighted modes also write `preprocessing/patch_weights.npy`. With `performance_readout` on, `daylight`, `irradiance`, `benefit` and `radiative_cooling` also write `preprocessing/performance_measure.npz`: the test points, the value of each sky patch, the rays the surroundings block and what reaches each test point on an empty site, so that thresholding can measure the performance without a mesh.

A chain (`criteria:`) writes each criterion's `preprocessing` and `thresholding` folders to
`<out_dir>/criteria/<id>/`, with `criteria/chain.json` beside them; `exporting`, `massing` and `run_report.md` stay
in `<out_dir>` ([details](../criteria.md#output-folders)).

## Full reference

See `configs/REFERENCE_all_options.yaml` for every parameter with descriptions, or run:

```bash
urbansolarcarver schema
```
