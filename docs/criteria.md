# Criteria: chained carvings

A designer often protects different things with different criteria: the daylight of the neighbors' windows, the
winter sun on a school yard, the PV potential of roofs. Each has its own test surfaces, its own sky or sun model and its
own threshold. A **chain** carves them one after the other on one voxel grid, from a single config file.

!!! note "Where this works today"
    Chains run from the CLI (`usc run`), the Python API (`run_chain`) and the daemon. The local service behind the
    browser app stores and runs projects with several criteria (see [In the browser app's service](#in-the-browser-apps-service)),
    and Grasshopper chains two criteria through the `after` input of USC_ThresholdStage (see
    [In Grasshopper](#in-grasshopper)). The browser app shows a project's criteria in the Criteria step, each with a
    switch, a menu and a panel (see [Several criteria](ui.md#several-criteria)).

## What a chain is

A chain is an ordered list of **criteria**. Each criterion is one carving pass with its own mode, test surfaces,
mode settings and carving rule (`performance_kept`, `threshold`, smoothing, `carve_above`, `max_slope_deg`).

- **The maximum volume stays as drawn.** Every criterion traces its rays over the same voxel grid, built once from the
  maximum volume, context and terrain. No mesh is made between criteria, so nothing is voxelized twice.
- **Each criterion decides among what the one before it kept.** Its cutoff, `carve_above` and slope limit act on the
  voxels still there when it starts, and it never brings back a voxel an earlier criterion removed. The order therefore
  matters. The performance to keep is always a share of what an empty site gives: `performance_kept: 0.8` in the second
  criterion asks that its own test surfaces keep 80 % of that, whatever the first one removed. When the first one left
  enough open already, the second cuts no score, and only its slope limit can still remove voxels. Later criteria can
  only raise a criterion's performance.
- **Exporting and massing build once, from the last criterion.** Massing measures its floor plates against the
  maximum volume as drawn and its saved footprint, so the facades follow the drawn outline instead of the voxel
  staircase of the envelope.

A voxel's score is the weight of the rays that cross it, and it does not depend on which other voxels remain. So a
criterion's scores are the same as in a run of its settings alone on the drawn maximum volume. Only thresholding
depends on the criterion before it.

## The config file

Settings shared by the whole chain are at the top level, and the criteria are listed under `criteria:`:

```yaml
# Shared by the whole chain
max_volume_path: "site/maxVolume.ply"
context_path: "site/surroundings.ply"
epw_path: "weather/athens.epw"
voxel_size: 1.0
out_dir: "outputs"

criteria:
  - id: daylight
    name: Daylight on neighbors' windows
    mode: daylight
    test_surface_path: "protect/windows.ply"
    performance_kept: 0.7
  - id: winter-sun
    name: Winter sun on the yard
    mode: benefit
    test_surface_path: "protect/yard.ply"
    start_month: 11
    start_day: 1
    start_hour: 8
    end_month: 2
    end_day: 28
    end_hour: 16
    performance_kept: 0.8
```

Relative paths are resolved against the folder of the YAML file, as in any config. A file with a `criteria:` list
is a chain file, and `load_config` refuses it: use `load_chain`, or let `usc run` choose.

### Shared settings and criterion settings

| Belongs to | Settings |
|---|---|
| **Each criterion** | `id`, `name`, `mode`, `test_surface_path`; the carving rule (`threshold`, `performance_kept`, `score_smoothing`, `carve_above`, `carve_above_min_consecutive`, `max_slope_deg`); the mode's own settings (the analysis period `start_month` .. `end_hour` or an `analysis_period:` mapping, `sun_steps_per_hour`, `min_altitude`, `time_basis`, `balance_temperature`, `balance_offset`, `simulated_weights_path`, `include_harm`, `tilted_plane_angle_deg`, `dew_point_celsius`, `bliss_k`, `min_sky_elevation_deg`, `view_regions`, `view_from_height_m`, `view_kept`); `edge_taper` |
| **Shared by the chain** | `max_volume_path`, `context_path`, `terrain_path`, `context_blocks_rays`, `voxel_size`, `grid_step`, `ray_length`, `rays_per_patch` (a criterion's own setting until 2026-11-09; a criterion whose mode does not trace the sky is given none), `person_height_m` and `standing_max_slope_deg` (read by the mode `view`), `device`, `epw_path`, `out_dir`, `north_deg`, `margin_frac`, `performance_readout`, and the exporting and massing settings (`min_voxels`, `apply_smoothing`, `final_mesh_format`, `ground_floor_height`, `floor_height`, `min_plate_dimension`, `plate_tolerance`, `plate_stacking`, `diagnostics`, `diagnostic_plots`) |

In code the first row is `urbansolarcarver.chain_config.CRITERION_KEYS`; every other config key is shared.
Putting a shared setting inside a criterion, or a criterion setting at the top level, is an error that names the
setting, so a file never means two things. `-o` overrides on the command line set shared settings only.

`epw_path` is shared but only reaches the criteria whose mode reads a weather file (`time-based`, `irradiance`,
`benefit`). A `daylight` criterion in the same chain does not receive it, so it raises no warning about an unused
setting.

**Ids.** A criterion's `id` names its output folder, so it is 1 to 40 letters, digits, `_` or `-`, and ids are unique
ignoring case (Windows and macOS ignore case in folder names). The names Windows reserves for devices (`CON`, `PRN`, `AUX`, `NUL`, `COM1` to `COM9`, `LPT1` to `LPT9`) cannot be folder names there and are refused. Without an `id` the criterion gets its position
(`1`, `2`, ...). Without a `name` the display name is its mode.

Every criterion is validated when the file is loaded. An error in a criterion's settings starts with
`criterion <id> (<name>):`; an error in an id or in where a setting is placed names the criterion's position.

The preprocessing manifests do not record a chain root. Each criterion voxelizes the same maximum volume, and
`thresholding` checks the grid (voxel size, origin, shape and occupancy) of the previous criterion instead.

## Running a chain

```bash
usc validate -c chain.yaml          # lists the criteria and the shared settings
usc run -c chain.yaml               # criteria in order, then exporting
usc run -c chain.yaml --produce massing
```

`usc run` runs preprocessing and thresholding of each criterion in order, then exporting (or massing) from the last.
`--start-from thresholding` reuses every criterion's existing scores and thresholds the chain again.

From Python:

```python
from urbansolarcarver import run_chain

result = run_chain("chain.yaml", out_dir="outputs", produce=("exporting", "massing"))
result.criteria[0].thresholding.retention_pct   # what the first criterion kept
result.exporting.export_path
```

`run_chain(chain, out_dir=None, produce=("exporting",), start_from="preprocessing", context=None, trace=None,
threshold_from=None)` accepts a path or a `ChainConfig` from `load_chain`, and returns a `ChainResult`: one
`PipelineResult` per criterion, then `exporting` and `massing` (None when not produced) and the issues of the call. An
issue of a criterion's stage is named `criterion <id> (<stage>)`.

With `start_from="preprocessing"`, `trace` is a collection of criterion ids: only those criteria trace their rays
again, and the others keep their existing preprocessing folder (`StageChainError` when it is missing). Thresholding
runs for every criterion from the first one that traced on, so a criterion decides after the existing run of the one
before it. `threshold_from` names a criterion, earlier in the chain than the first traced one, whose thresholding is run
again as well. With `start_from="thresholding"`, every criterion is thresholded again, or, with `threshold_from`, only that
criterion and the ones after it; the ones before it keep their thresholding folders (`StageChainError` when one is
missing). The manifest of every existing folder the run reads is checked before any stage runs, so a missing or outdated one raises
`StageChainError` without thresholding the criteria before it again. A `trace` that names no criterion of the chain (an empty one too, with `start_from="preprocessing"`) and
a `threshold_from` that is not in the chain (with either start) raise `ValueError` before anything is touched. The default of both is the
behaviour without them: every criterion traces and thresholds.

The daemon runs a chain when a `run` request names a chain file; its overrides set shared settings only, and its
`trace_criteria` and `threshold_from_criterion` keys are these two arguments (see
[Engine requests](api/engine-requests.md)).

### Output folders

```
outputs/
  criteria/
    daylight/
      preprocessing/   scores.npy, voxel_grid.npy, footprint.json, manifest.json, diagnostics/
      thresholding/    mask.npy, manifest.json, diagnostics/
    winter-sun/
      preprocessing/
      thresholding/
    chain.json         the criteria in order, with the thresholding run of each
  exporting/
  massing/             (when produced)
  run_report.md
```

The run report has a "Criteria" section with one row per criterion (name, mode, rule, cutoff with its unit, voxels at
start, voxels kept). With two or more criteria a "Chain" section follows: the maximum volume (the filled voxels the
first criterion started with), the volume left after each criterion in m³, its share of the maximum volume and, when a
criterion reports it, the performance required and the performance reached after that criterion's carving. The
total time covers every criterion's analysis and carving. Its Settings, Analysis and Carving sections
describe the last criterion.

## One step of a chain

`thresholding` takes the previous criterion's result as an optional input, `after`:

```bash
usc thresholding -c winter_sun.yaml --from outputs/criteria/winter-sun/preprocessing/manifest.json \
    --after outputs/criteria/daylight/thresholding --out outputs/criteria/winter-sun/thresholding
```

This step needs a single-criterion config (`winter_sun.yaml` holds the settings of one criterion): `usc thresholding`
reads it with `load_config`, which refuses a chain file. Give `--out` the criterion's own folder as above; without it
the result goes to `<out_dir of the config>/thresholding`, and a later `usc run -c chain.yaml --start-from exporting`
would build from the criterion that is in the chain's folder. The output folder may not be the previous criterion's own
(`StageChainError`).

```python
from urbansolarcarver import thresholding

thr2 = thresholding(pre2, cfg2, "outputs/criteria/winter-sun/thresholding", after=thr1)
```

`--after` and `after` take the folder or the `manifest.json` of the previous criterion's thresholding (the Python
function also takes its result). The mask of this run is never True where the previous mask is False.

- The manifest records `after_manifest` and `after_run_id`, and the diagnostics record `voxels_at_start`, the voxels
  this criterion decided about.
- Both criteria must share the grid (maximum volume, context, terrain, voxel size and margin). Otherwise a
  `StageChainError` names the voxel size, origin, shape or a different maximum volume. A difference in the context
  or the terrain shows up as a different maximum volume.
- When the previous criterion re-runs later, the criteria after it are refused with `StageChainError` until they are
  thresholded again, as for any stage.
- When the previous criterion kept no voxel, the mask is empty and the run reports the issue `nothing_left_to_carve`.

## Changing a criterion is cheap

Scores do not depend on the other criteria, so an earlier criterion's settings change only the thresholding of the
criteria after it, which takes seconds. Only a change to a criterion's own mode settings or test surfaces, or to a
shared setting such as the voxel size, needs its rays traced again. To change the performance to keep of the first criterion
and see the effect on the whole chain, edit it and run `usc run -c chain.yaml --start-from thresholding`.

## In the browser app's service

The local service behind `usc ui` keeps the criteria of a project in `project.json` and writes the project's `config.yaml` as a chain file from them, so a project folder also runs with `usc run -c <folder>/config.yaml`. Each criterion has its own test surface files: a file is stored once in the project, several criteria can use it, and the engine reads one joined file per criterion. A criterion's id is a number the service assigns (`1`, `2`, ...); it names the criterion's output folder and stays the same when the criteria are reordered.

A run does only what changed. The service compares each criterion's settings and test surfaces with the ones its results were made from, and asks the engine to trace only the criteria whose rays changed (`trace_criteria`), then to threshold the chain from the first traced criterion on. When a criterion earlier in the chain needs thresholding again while a later one is traced, it also sends `threshold_from_criterion`; when no criterion needs tracing, it thresholds the chain from the first criterion whose thresholding is out of date on (`threshold_from_criterion`), so the ones before it keep their results. The result of each criterion, the volume each one kept and the criterion that removed each voxel are served per criterion.

On a perimeter block of 126 by 92 m (`examples/test_inputs/basic_perimeter_block`; Sun hours, then Daylight on the same test surfaces; NVIDIA RTX 3060), the first analysis took 5 s and kept 150,569 m³. After adding the Daylight criterion at its starting 70 %, the next analysis traced only that criterion and took 4 s; the chain then kept 150,569 m³ after the first criterion and 147,772 m³ after the second. What Sun hours left already gave the facades 88.0 % of their daylight on an empty site, so Daylight cut no score and only its slope limit removed volume. The app shows a row for each criterion, runs only the ones that changed and shows the carved voxels by criterion in 3D (see [Several criteria](ui.md#several-criteria)). Projects made with an earlier version open as a chain of one criterion with their results still current. The routes, the files and the rules for what goes out of date are in [Criteria in a project](ui.md#criteria-in-a-project).

## Example: a gap plot in a row of townhouses

The app's example *Gap plot in a row of townhouses* is a chain of three criteria. A developer wants to fill a gap of four houses in a row of three and four storey townhouses (about 10 to 14 m to the ridge) and build six storeys (19.2 m). The question is how much of that volume can be built while the neighbors keep their daylight, their winter sun and the sun on their roofs.

The buildings are real: 173 buildings of curved rows of townhouses in the Netherlands, with their roof shapes, rear extensions and sheds, from the [3DBAG](https://3dbag.nl) (level of detail 2.2). The scene holds about 250 m of one block (its two rows, back to back across the backyards) and the row across the street on each side. The example names no place. Changed from the 3DBAG data: the buildings are turned so the rows run east to west and moved to the origin, each is set on level ground and drawn 2 cm smaller so that houses sharing a wall stay separate closed bodies, four houses and a shed are removed for the plot, and identifiers and attributes are dropped.

Buildings: © 3DBAG by tudelft3d and 3DGI, licensed under CC BY 4.0 ([copyright and license](https://docs.3dbag.nl/en/copyright/)).

**The example brings no weather file.** The second and third criterion need one, so add an EPW file in Inputs, under Location, before running. The figures below are with the typical year of Rotterdam The Hague Airport (`NLD_ZH_Rotterdam.The.Hague.AP.063440_TMYx`, a free download from [climate.onebuilding.org](https://climate.onebuilding.org) under Europe, Netherlands, Zuid-Holland); that site states no terms for passing its files on, so the file is not packaged. Another weather file gives other figures.

The plot is 316 m², in the south row of the block. The 3DBAG has no windows, so the facades stand for them.

| # | Criterion | Mode | Test surfaces | Period |
|---|---|---|---|---|
| 1 | Daylight of the neighbors' facades | Daylight | the facades that face the plot, of the houses across the backyards (they face south) and across the street (they face north) | none |
| 2 | Winter sun on the facades across the backyards | Solar heating | the facades across the backyards | 1 October to 30 April |
| 3 | Solar energy on the roofs | Solar energy | the roofs of the houses across the backyards and of the houses on each side of the plot | the whole year |

The test surfaces are of the houses within 34 m of the plot's middle along the row, and stand 5 cm off the buildings. The facades across the backyards are one file that the first two criteria share. Each criterion is set by the performance to keep (`performance_kept`): 90 % for the daylight and for the winter sun, and 99.5 % for the roofs. It removes the least volume that leaves its test surfaces that share of what an empty site gives them.

At 0.5 m voxels the chain kept:

| After | Volume kept | Share of the maximum volume |
|---|---|---|
| Daylight | 5,086 m³ | 79 % |
| Winter sun | 3,408 m³ | 53 % |
| Roofs | 3,321 m³ | 51 % |

What each criterion's carving gave its own test surfaces (see [Performance and volume of a carving](modes.md#performance-and-volume-of-a-carving)):

| Criterion | Performance, of what an empty site gives the test surfaces | Before carving | Volume, of the maximum volume | Volume, of what the earlier criteria left |
|---|---|---|---|---|
| Daylight | 90.0 % | 85.7 % | 78.7 % | (first criterion) |
| Winter sun | 90.1 % | 75.8 % | 52.7 % | 67.0 % |
| Roofs | 99.5 % | 98.3 % | 51.4 % | 97.4 % |

The winter sun shapes the envelope the most. The roofs already received 98.3 % of what an empty site gives them when their criterion started, so its carving removed little volume and added about one point.

With those carvings the envelope is about 10 to 13.5 m high along the street, about the height of the row, and falls to 7.5 to 10 m at the back, where the plot stands south of the facades across the backyards, about 15 m away. So at those performances the neighbors' daylight, winter sun and roofs leave room for a building about as high as the row, not for the six storeys the developer wants. The performance to keep is a choice: a lower one protects less and keeps more volume. At 70 % for each criterion, 88 % of the maximum volume stays: only the winter sun criterion cuts, since the other two already get more than that. About 0.2 % of the test points have every ray blocked, where a facade meets a shed or an extension, and protect nothing; the run reports them.

**Develop** starts with a 4 m ground floor, a 6 m module and 20 % of a module's volume allowed outside the envelope (`plate_tolerance: 0.2`): in that envelope it builds 790 m² of floor area in three storeys (316, 316 and 158 m²).

**Simulate** starts with three studies, one like each criterion, each with the envelope standing on the plot: the overcast sky component on the facades, the useful solar gains from 1 October to 30 April on the facades across the backyards, and the solar energy of the year on the roofs. They are not run yet; Run computes them, each beside its value with nothing built on the plot.

`tools/make_townhouse_gap_plot.py` fetches the buildings and writes the files; it is given the place, which it does not name.

## Example: a new urban block

The app's example *New urban block* is a whole block of 132 by 60 m on open ground in an existing neighborhood of buildings 4 to 24 m high, with a street of 16 to 18 m on each of its four sides, measured between building lines. It is divided into twelve plots of 15 to 27 m by 30 m, two rows back to back. The question is what the block can build while the neighbors and its own buildings keep their sun and daylight.

**Each plot is a drawn site, and one set of rules holds for every plot.** The plots may rise to 22 m in the maximum volume. In Develop the rules are for all sites and each site keeps to them on its own area: a floor area ratio of 2 and a coverage of 60 %, with no height limit.

**Nothing says where the courtyard is except the block's own facades.** The maximum volume fills the whole block, up to the line in the middle where the plots meet back to back. The rear facades of the twelve buildings are test surfaces inside it, each 15 or 18 m from its street and 13 to 22 m high. What stands in front of them takes their sun and daylight, so it is carved away.

| # | Criterion | Mode | Test surfaces | Performance to keep |
|---|---|---|---|---|
| 1 | Solar gain of the facades around | Solar heating, 1 October to 30 April | the walls that face the block, of the 21 buildings within 36 m of it, 7,879 m² | 75 % |
| 2 | Daylight of the facades around | Daylight | the same | 80 % |
| 3 | Solar energy on the roofs around | Solar energy, the year | the roofs of the same buildings, 7,453 m² | 99.7 % |
| 4 | Solar gain of the courtyard facades | Solar heating, 1 October to 30 April | the rear facades of the block's own buildings, 4,026 m² | 75 % |
| 5 | Daylight of the courtyard facades | Daylight | the same | 75 % |

The street facades of the new buildings are not test surfaces: they stand on the outline of the block, so nothing in it can shade them. A wall of a building around counts when it faces the block's nearest point within 60 degrees, so a building across a corner can have two.

With voxels of 1 m:

| After | Share of the maximum volume kept | Performance before and after |
|---|---|---|
| Solar gain of the facades around | 96 % | 64.8 % to 74.9 % |
| Daylight of the facades around | 95 % | 79.7 % to 81.4 % |
| Solar energy on the roofs around | 93 % | 99.4 % to 99.7 % |
| Solar gain of the courtyard facades | 61 % | 0.5 % to 75.1 % |
| Daylight of the courtyard facades | 59 % | 66.4 % to 75.1 % |

The first two lower the north-west corner to about 12 m at the street. The third looks as if it asked for nearly everything, but most of the roofs are 21 m high and lose less than 0.5 % of their solar energy to a full block; what the last tenths of a percent protect is two buildings of 5 m across the north street, and they lower the north-east corner. The last two criteria make the courtyard and slope the south wing down toward it. The middle of the courtyard keeps a mound up to 8 m high, which shades the facades little.

**Develop** starts with a 4 m ground floor, 3 m floors and a 7.5 m module, with **Keep** at Interior and **Vertical vs spread** at Vertical. It builds 14,828 of the 15,840 m² permitted, a floor area ratio of 1.87, in four to six storeys on 42 % of the block. The envelope has room for more (the green parts in the view), so on most plots the floor area ratio decides and not the envelope. What is missing is mostly on three plots, North 2, North 5 and South 4, which reach 1.6 to 1.7: there the envelope over the plot is too small for the floors permitted (the red parts). The other plots come within one or two modules of what they are permitted. Each plot trims its own building, so the wings are of unequal height and leave openings between some neighbors, through which the courtyard meets the street.

The five steps of Vertical vs spread differ little here, 1.87 to 1.88, since 60 % coverage leaves each plot few ways to place its floors. With **The sites as a whole** the block shares one ratio and one coverage, and a plot with a large envelope can take what another cannot build.

**Simulate** starts with five studies of the massing. The first three are like the first three criteria: the facades around the block get 90 % of the solar gain and 92 % of the daylight of an empty site, and the roofs 99.9 % of the solar energy. The last two are on the massing's own faces, streets and courtyard, and not on the courtyard facades of the criteria, which stand where the buildings were expected and not where they came out. The reduction is what the new buildings take from themselves and from each other:

| Study | Faces of the massing | Without the new buildings' shade | With it | Reduction |
|---|---|---|---|---|
| Solar gain of the new buildings | all | 187 kWh/m² | 172 kWh/m² | 8.2 % |
| | facades only | 144 kWh/m² | 131 kWh/m² | 8.8 % |
| Daylight of the new buildings | all | 48.1 % | 45.5 % | 5.5 % |
| | facades only | 31.6 % | 29.3 % | 7.3 % |

**The example brings no weather file.** Solar heating and Solar energy need one: add an EPW file in Inputs before running it. The figures here are with a weather file of a station near the site. The buildings around are a simple model of a real neighborhood in Greece, turned square to the axes and moved; the example names no place, and the block and its streets are not a proposal for it. `tools/make_new_urban_block.py` writes the files from that model; after a change of a plot's width there, change its outline in `examples.json` too.

## Example: infill between apartment buildings

The app's example *Infill between apartment buildings* is an empty plot of 25 by 24 m between two apartment buildings of 24 and 21 m, in a neighborhood of free-standing buildings, most of them 10 to 30 m high. It shows how test surfaces and context can be as fine as a window or a balcony.

**The neighbors are drawn in detail.** The fifteen apartment buildings within 45 m of the plot have more than a block:

| Drawn | Number | Role |
|---|---|---|
| Windows and balcony doors, on the walls that can see the plot | 438, 1,513 m² | test surfaces, one for each |
| Photovoltaic panels, tilted 30° to the south | 218, 420 m² | test surfaces, one for each |
| Balconies, 1.2 m deep, with a parapet | 233 | context: they shade the windows under them |
| Stairwells on the roofs, and the bodies of the panels | | context |

The roofs south of the plot have panels too, as context only, since the plot never shades them. The two adjoining buildings have openings on their rear walls, which a deeper building on the plot shades from the side, and none on their street front, which cannot see the plot.

| # | Criterion | Mode | Test surfaces | Performance to keep |
|---|---|---|---|---|
| 1 | Daylight of the windows | Daylight | all the windows | 95 % |
| 2 | Solar gain of the windows to the rear and sides | Solar heating, 1 October to 30 April | 300 of the windows | 95 % |
| 3 | Solar energy on the PV panels | Solar energy, the year | the panels | 99.5 % |

The maximum volume is the plot as a drawn site, 30 m high. The voxels are 0.5 m, fine enough for the sample points of a window:

| After | Share of the maximum volume kept | Performance before and after |
|---|---|---|
| Daylight of the windows | 72 % | 86.7 % to 95.0 % |
| Solar gain of the windows to the rear and sides | 68 % | 93.6 % to 95.0 % |
| Solar energy on the PV panels | 67 % | 98.9 % to 99.6 % |

**The share is of what the windows get on the empty plot, balconies included.** The light a window loses to the balcony above it is lost with or without the new building, so it does not count against the plot.

**Develop** allows a coverage of 60 %, with a 4 m ground floor, 3 m floors and an 8 m module. The massing is a building along the street, 19 to 25 m high and lowest in its middle, with 2,088 m² of floors on half of the plot. With it standing, the windows keep 97 % of their daylight and those to the rear and sides 97 % of their solar gain (the three studies of the example).

**Windows or whole facades?** The same walls and roofs as whole surfaces, without balconies or panels, at the same three shares and with the same rules, keep 62 % of the volume in place of 67 %, and leave 1,788 m² of floors in place of 2,088 m². The shares are averages over the test surfaces, so what is drawn as a test surface decides what is averaged: draw what you want to protect.

**The weather file is the packaged one**, of Golden, Colorado, which lies at about the site's latitude, so the example runs as it is. Its winter is sunnier than a Greek one: for a real project add the file of the place. The buildings are a simple model of a real neighborhood in Greece, moved; the example names no place. The windows, balconies and panels are typical ones and no survey. `tools/make_apartment_infill.py` draws them and writes the files.

## Example: brownfield regeneration with development transfer

The app's example *Brownfield regeneration with development transfer* has four sites (6,973 m² together) beside an old industrial complex in a dense city. The question is what the four sites can build while the old complex keeps its daylight and its views, the city around keeps its sun, and the new buildings leave sun and daylight for each other. One site stands in the way of the view and can use little of what it is allowed, so its floor area moves to a site that has room.

**The maximum volume is four drawn sites, 100 m high.** Nobody expects 100 m: the height is set above anything the criteria leave, so that the criteria and the rules decide and not the starting box.

| # | Criterion | Mode | Test surfaces | Performance to keep |
|---|---|---|---|---|
| 1 | Daylight of the old complex | Daylight | its facades, 4,503 m² | 81.7 % |
| 2 | Solar energy on the roofs around | Solar energy, the year | 8,854 m² of roofs | 96.7 % |
| 3 | Solar gain of the facades around | Solar heating, 1 October to 30 April | 14,292 m² of facades | 86.2 % |
| 4 | Views from the old complex | Views of three distant features: the sea, the mountain and the waterfront | the facades of the old complex | 85 % of the view |
| 5 | Solar gain of the new facades | Solar heating, 1 October to 30 April | the 17 walls of the four sites | 93 % |
| 6 | Daylight of the new facades | Daylight | the same | 94 % |

**The new facades are picked on the maximum volume.** They are no file: the set *Facades of the new buildings* holds the walls of the sites, picked in Inputs with **Pick** ([how](ui.md#picking-test-surfaces)). A site that is moved, reshaped or given another height takes its walls along. The walls are as high as the maximum volume, so the two percentages are averages that include wall above what gets built. An entry of `examples.json` gives such a set in `picked_test_surfaces`, with a point on each face, the direction it is picked from, and the criteria that use it.

With voxels of 1 m:

| After | Share of the maximum volume kept | Performance before and after |
|---|---|---|
| Daylight of the old complex | 51 % | 67.2 % to 81.6 % |
| Solar energy on the roofs around | 51 % | 96.7 % already there, 96.8 % |
| Solar gain of the facades around | 41 % | 83.1 % to 86.2 % |
| Views from the old complex | 29 % | 36 % to 85 % of the view |
| Solar gain of the new facades | 26 % | 88.8 % to 93.0 % |
| Daylight of the new facades | 26 % | 93.6 % to 93.9 % |

**Develop** gives every site the same rules, each on its own area: a floor area ratio of 3 and a coverage of 60 %, with a 5 m ground floor, 3.5 m floors and an 8 m module. **Transfer development where the envelope allows it** is on:

| Site | Permitted | Built on the site's own rules | Received | Storeys |
|---|---|---|---|---|
| Site 1 | 2,372 m² | 2,347 m² | | 6 |
| Site 2 | 4,988 m² | 4,978 m² | | 9 |
| Site 3 | 7,432 m² | 1,850 m² | | 3, most of it 1 |
| Site 4 | 6,127 m² | 6,115 m² | 5,643 m² | 8, and 17 with the floors received |
| All | 20,919 m² | 15,290 m² | 5,643 m² | |

Site 3 lies between the old complex and the sea. The view leaves it an envelope of 7 m on average, which holds 1,850 m², a quarter of what it is permitted. The 5,582 m² it misses go to Site 4, the site with the most room in its envelope, and the four sites together reach their floor area ratio of 3. The floors received stay inside the envelope, so the six criteria hold for them too. Site 4 fills its 60 % coverage with them (from 41 %) and rises from 29.5 to 61 m. **Receiving sites** chooses which sites may take a transfer.

**Simulate** starts with eight studies of the massing. Four are like the first four criteria, and a fifth is of the sea view from the facades around, which no criterion protects. They count the floors received ([what a study accounts for](simulate.md#geometry)). As shares of what an empty site gives:

| Study | Massing with the floors received |
|---|---|
| Daylight of the old complex | 97.6 % |
| Solar energy on the roofs around | 99.7 % |
| Solar gain of the facades around | 94.5 % |
| Views from the old complex | 91.5 % of the view |
| Sea view from the facades around | 81.7 % of the view |

The four like a criterion are above what it asks, since the buildings fill only part of the envelope. Of the old complex's view, the sea keeps 84 %, the mountain 95 % and the waterfront 99 %. The fifth shows what the criteria leave out: with the massing standing the facades around see 26 % of the sea on average, where the empty sites would leave 32 %. To protect that too, add a Views criterion for them. An entry of `examples.json` gives a study other test surfaces than its criterion's in `test_surfaces`.

**The new buildings are studied on the massing itself.** Criteria 5 and 6 protect the walls of the 100 m maximum volume, since nothing else exists when they carve, but most of those walls are never built. So the two studies of the new buildings take the faces of the massing as their surfaces, the floors received included. The reduction is what the new buildings take from themselves and from each other:

| Study | Faces of the massing | Without the new buildings' shade | With it | Reduction |
|---|---|---|---|---|
| Solar gain of the new buildings | all | 200 kWh/m² | 168 kWh/m² | 15.8 % |
| | facades only | 173 kWh/m² | 146 kWh/m² | 15.4 % |
| Daylight of the new buildings | all | 48.4 % | 41.6 % | 14.1 % |
| | facades only | 37.2 % | 31.7 % | 14.8 % |

An unobstructed wall has an overcast sky component of 39.6 %. **By orientation** in the study's result splits the figures by facade and roof; the east facades have the least daylight, 30 %.

**The last study is of the sun on the ground** around the sites on 21 December, the shortest day, with test points every meter. The massing takes the mean from 6.0 to 5.7 hours, where the maximum volume would leave 5.1.

**The example brings no weather file.** Solar heating and Solar energy need one: add an EPW file in Inputs before running it. The figures here are with a weather file of a station near the site. The buildings are an approximate model of a real neighborhood, the example names no place, and nothing in it is a proposal for one.

## Example: a tower beside a park

The app's example *Tower beside a park* is a chain of four criteria of different kinds: Sun hours on open ground, Views of a distant feature, Daylight on the neighbors' facades and the Angle rule from the streets. A vacant block of 104 by 164 m stands among towers of 85 to 150 m. The whole block is the site, with a maximum volume of 150 m, and a park of 50 by 80 m is drawn in its south-west corner. The question is where on the block a tower can stand, and how wide, while the park keeps its winter midday sun, two neighboring towers keep most of their view of the sea, and the buildings around the block keep most of their daylight. The fourth criterion starts switched off.

**The park is drawn in the app, so it can be moved.** It is a test surface drawn on flat ground, not a file: in Inputs, under Test surfaces, **Edit outline** in the park's row opens it: drag the square handle in its middle to move the whole park, or a corner to reshape it, and the next run shows what the new layout allows. The park lies inside the maximum volume. The sun rule removes what shades it from 11:00 to 14:00, wherever on the block it is drawn. **Remove everything above a carved voxel** is off for this rule (`carve_above: false`), so volume that is too high to shade the park at those hours stays, also above the park itself. An entry of `examples.json` gives such a surface in `drawn_test_surfaces`, with its outline, its elevation and the criteria that use it.

The buildings are real: 199 buildings of a waterfront high-rise district in Japan, from [PLATEAU](https://www.mlit.go.jp/plateau/), the open 3D city models of the Ministry of Land, Infrastructure, Transport and Tourism (2024 data), 90 of them with their roof shapes (level of detail 2) and the others as blocks (level of detail 1). The scene holds the buildings within 330 m of the block. The example names no place. Changed from the PLATEAU data: the buildings are turned and moved to the origin, each is set on level ground and drawn 2 cm smaller so that buildings sharing a wall stay separate closed bodies, two sheds on the vacant block are removed, buildings both smaller than 60 m² and lower than 4 m are left out, and identifiers and attributes are dropped. The site, the park, the sea horizon and the far sides of the streets are drawn for the example and are not PLATEAU data; the block is vacant in the data and enclosed by its streets, and the site lies 6 m inside its outline.

Buildings: created by the Urban Solar Carver project by processing the 3D city model of PLATEAU (Ministry of Land, Infrastructure, Transport and Tourism, [mlit.go.jp/plateau](https://www.mlit.go.jp/plateau/)). Source: the PLATEAU website, under its [site policy](https://www.mlit.go.jp/plateau/site-policy/) and the [Public Data License 1.0](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0), which is compatible with CC BY 4.0. The ministry did not make or check the changed files.

**The example needs no weather file.** Sun hours reads the sun's positions from the location (latitude 35.5, longitude 139.6, time zone +9), and Views, Daylight and the Angle rule read neither.

| # | Criterion | Mode | Test surfaces | Rule |
|---|---|---|---|---|
| 1 | Winter sun on the park | Sun hours | the park, drawn on the ground | no shade on the park from 11:00 to 14:00, 1 November to 28 February (`threshold: 0`, the starting rule of the mode); what stands above a carved voxel stays (`carve_above: false`) |
| 2 | View of the sea | Views | the facades that face the block of two towers of 100 m, one north of the block and one east of it | 70 % of the view kept (`threshold: view_kept`, `view_kept: 0.7`) |
| 3 | Daylight of the facades around the block | Daylight | the facades that face the block, of the buildings within 90 m of it | the performance to keep: 80 % of what an empty site gives the facades (`performance_kept: 0.8`) |
| 4 | Slant planes from the streets, switched off | Angle rule | the far side of each street, as an upright strip that faces the block | everything above a plane that rises 1.5 m per meter from the far side of the street (`tilted_plane_angle_deg: 56.31`) |

The sea horizon is a distant feature: a band from bearing 196 to 246 degrees, from the horizon to 4 degrees above it. Its direction is chosen for the example, not taken from the place. The example stores it in the project (Inputs, Distant features), where its squares can be painted anew, and the second criterion picks it. An entry of `examples.json` gives such features in `distant_features`, each with its bearings, its altitudes and the criteria that keep it in view.

With voxels of 2 m:

| After | Volume kept | Share of the maximum volume |
|---|---|---|
| Winter sun on the park | 2,367,848 m³ | 91 % |
| View of the sea | 1,316,656 m³ | 51 % |
| Daylight of the facades around the block | 939,968 m³ | 36 % |
| Slant planes from the streets, when switched on | 766,656 m³ | 30 % |

With the park on the south side the sun rule costs little, 9 % of the volume: the sun stands south of the block at midday, so the volume north of the park casts no shadow on it, and what stands high enough above it casts its shadow elsewhere. The view rule then does most of the shaping. What the sun rule kept leaves the two facades 24 % of their view of the sea horizon; the second criterion removes the least volume that brings it to 70 %, which leaves the full 150 m on 45 % of the block, nothing on 16 % of it, and 6 to 40 m on the rest.

The envelope is the volume in which a building may stand, not a building. Some of it hangs over open ground, 9 % of the block at the end of the chain, most of it over the park. With **Floors rest on floors below** on, Develop places no floor there: none stands over the park.

The layout decides the result. With the park in the north-east corner, north of most of the volume, the sun rule leaves 53 % of the volume in place of 91 %, and the three criteria 28 % in place of 36 %. Develop then reaches 42,330 m² in 8 storeys, about a third of the floor area of the southern layout. Moving the park in the app shows the same.

**The Daylight criterion protects the facades around the block**: the walls toward the block of the buildings within 90 m of its outline, across its four streets and across its corners, 29,851 m² in all. A wall counts when it faces the nearest point of the block (a cosine above 0.3). It is set to keep 80 % of what an empty site gives them. Its carving takes off 29 % of what the first two criteria kept. The facades had 68.8 % before it and have 80.2 % after it, and the volume left is 36.3 % of the maximum volume, 71.4 % of what the earlier criteria left (see [Performance and volume of a carving](modes.md#performance-and-volume-of-a-carving)). At 90 % it would leave 25.5 % of the maximum volume. It is the only criterion of this example that reports a performance.

**The Angle rule follows the slant planes of the Japanese Building Standards Act** (article 56), which limits a building by planes that rise from the far side of each street it fronts: 1.5 m up per meter of distance in a commercial zone. The streets here are 19 m (north), 40 m (east), 31 m (south) and 33 m (west) from the block's outline to their far side, measured on the road polygons of the same data, so the planes stand 28.5, 60, 46.5 and 49.5 m high at the block's outline. The criterion starts switched off, so the example first shows what sun, view and daylight allow. Switched on, it removes 173,312 m³ of what the Daylight criterion left, and the same floor area then needs a wider and lower building: 23 storeys, 84 m high, on 6,616 m² of ground. Two things differ from the Act. In the Act a plane applies only within 20 to 50 m of the far side of the street, by the zone's floor area ratio, and a building further back is free of it; the Angle rule has no such limit, so the planes here cover the whole block. And the east street is drawn 40 m wide, 2 m less than measured, because a building of 16 m reaches up to 1.6 m over the measured line. The example is an illustration, not a check against the Act.

**Develop** starts with a floor area ratio of 7 and a site coverage of 50 %, a 7 m ground floor, 3.5 m floors and a 15 m module, with **Vertical vs spread** at Vertical. It places 119,108 of the 119,392 m² allowed in a tower of 41 storeys, 147 m high, on 4,568 m² of ground. At Spread nearly the same floor area takes 18 storeys, 66.5 m high.

**Simulate** starts with four studies, one like each criterion, the slant planes' streets included, with the envelope standing on the site. They are not run yet.

`tools/make_tower_by_a_park.py` fetches the building tiles and writes the files, with the far sides of the streets drawn from the street widths it holds; it is given the place, which it does not name.

## Example: a densification scenario

The app's example *Densification scenario* is a chain of three criteria above a base height. A row of eight houses, 51 m long, stands in a suburb of similar rows with gardens between them. The houses have two storeys and a pitched roof, and nothing around them is higher than 9 m. The roof is taken off and storeys are added in its place: more floor area without new ground. The question is how many storeys the neighbors can take while their facades keep most of their winter sun and daylight, and their roofs stay good for PV panels.

**The maximum volume is a drawn site, 30 m high.** The site is the row's own ground (418 m²), drawn in the app and not read from a file: change its outline or the max height in Inputs to try another proposal. 30 m is far more than the neighbors can take, so the criteria, not the proposal, decide how high the row can go. The base height of 5.6 m, the height of the eaves, keeps the two storeys below it, and the criteria decide only what is above (see [Base height and max height](ui.md#base-height-and-max-height)). An entry of `examples.json` gives the site in `drawn_sites` and the heights in `max_height_m` and `base_height_m`.

The buildings are real, in the Netherlands, from the [3DBAG](https://3dbag.nl). The example names no place. Changed from the 3DBAG data: the buildings are turned so the row runs along x (north is 54.1 degrees clockwise from +y, `north_deg`) and moved to the origin, set on level ground, and drawn 2 cm smaller so that neighbors stay separate closed bodies; identifiers and attributes are dropped. Each row of houses is one body with a gable roof, from the eaves and ridge heights in the data (about 5.6 and 9 m) and with the ridge in the middle. Narrow extensions are low blocks of 3 m, and sheds and other buildings are blocks up to their roof height. Trees are not drawn. The floor heights and the max height are chosen for the example.

Buildings: © 3DBAG by tudelft3d and 3DGI, licensed under CC BY 4.0 ([copyright and license](https://docs.3dbag.nl/en/copyright/)).

**The example brings no weather file.** The first and third criterion need one, so add an EPW file in Inputs, under Location, before running. The figures below are with the typical year of De Bilt, near Utrecht (`NLD_UT_De.Bilt.062600_TMYx`, a free download from [climate.onebuilding.org](https://climate.onebuilding.org) under Europe, Netherlands, Utrecht); it is not packaged, for the reason given for the [gap plot](#example-a-gap-plot-in-a-row-of-townhouses). Another weather file gives other figures.

| # | Criterion | Mode | Test surfaces | Period | Performance to keep |
|---|---|---|---|---|---|
| 1 | Solar heating of the neighbors' facades | Solar heating | the facades that look toward the row, up to the eaves | 1 October to 30 April | 90 % (`performance_kept: 0.9`) |
| 2 | Daylight of the neighbors' facades | Daylight | the same facades | none | 95 % |
| 3 | Solar energy on the roofs around the row | Solar energy | the pitched roofs of the same rows | the whole year | 99 % |

**The facades that count.** The long walls of eight rows are test surfaces: every side of a row that looks toward the row with the added storeys from at most 60 m, with no other row of houses in between. A side is taken whole when at least a quarter of its length does. The nearest one stands 13 m from the northeast end, at a right angle to the row; the rows across the gardens are about 35 m away. Gable ends are left out, as is the part of a wall behind an extension.

**What full storeys cost the neighbors.** The table gives what full storeys on the whole row, not carved, leave of what an empty site gives (storeys of 2.8 m, in whole voxels of 0.4 m, so one storey counts as 3.2 m and three as 8.8 m):

| Added on the whole row | Solar heating of the facades | Daylight of the facades | Solar energy on the roofs |
|---|---|---|---|
| One storey | 96 % | 98 % | 99.9 % |
| Two storeys | 93 % | 96 % | 99.5 % |
| Three storeys | 90 % | 94.6 % | 98.9 % |
| Four storeys | 88 % | 93 % | 98.5 % |
| Up to 30 m | 78 % | 86 % | 96 % |

Two full storeys meet all three criteria as they are. Three fall just short of the daylight and of the roofs, and four of all three.

At 0.4 m voxels, of the 11,228 m³ above the base height:

| After | Volume kept above the base height | Share |
|---|---|---|
| Solar heating | 4,012 m³ | 36 % |
| Daylight | 3,570 m³ | 32 % |
| Roofs | 3,460 m³ | 31 % |

**The volume steps away from the nearest facade.** What is left is highest near the southwest end, about 12 m of added height, and falls to nothing over the last 5 to 10 m at the northeast end, in front of the facade that stands 13 m away. Solar heating makes most of this shape. Daylight then lowers the first 5 m at the southwest end, beside the next row. The highest point is 19.2 m above the ground, well below the 30 m of the site, so a higher site would give much the same result.

**Develop** starts with floors of 3 m, a 6 m module and 20 % of a module's volume allowed outside the envelope, each floor resting on the one below. It builds five floors. The first two are the existing storeys, 835 m² that its totals include; at 3 m each they end at 6 m, 0.4 m above the eaves. The three added floors have 318, 217 and 100 m², so 636 m²: about three quarters more floor area on the same ground.

**The performance to keep is an average over all the test surfaces.** Facades far from the row lose little and raise the average, so some of the near ones keep less than the share asked:

| Useful solar energy, October to April, share of an empty site | The whole site up to 30 m | Envelope |
|---|---|---|
| All facades | 79 % | 92 % |
| The facade 13 m from the northeast end | 70 % | 90 % |
| The row across the gardens to the northwest | 67 % | 86 % |
| The nearer row across the gardens to the southeast | 66 % | 81 % |

Three plain storeys of 2.8 m would add more floor area (1,253 m²) and come close to the same averages. The carving does not look for the most floor area: it removes first what costs the neighbors most. To protect one facade more strictly, give it a criterion of its own.

**Simulate** starts with five studies: solar heating and daylight on the facades, each once with the base volume (*with the existing storeys*) and once with the envelope (*with the added storeys*), and the solar energy on the roofs with the envelope. They are not run yet. The base volume is the two storeys without their pitched roof. A study's figures can differ by a point from those of the carving above. An entry of `examples.json` can name a study (`name`).

| Share of an empty site | Existing storeys | The whole site up to 30 m | Envelope |
|---|---|---|---|
| Useful solar energy on the facades, October to April | 99 % | 79 % | 92 % |
| Overcast sky component on the facades | 99.5 % | 87 % | 96 % |
| Solar energy on the roofs, the whole year | not studied | 96 % | 99 % |

`tools/make_densification_scenario.py` fetches the outlines and writes the files; it is given the place, which it does not name.

## Example: hillside houses above a bay

The app's example *Hillside houses above a bay* is a chain of two criteria on sloping ground. Four plots of 20 by 23 m lie side by side on the shore of a bay, between two existing blocks of 34 and 35 m. A steep slope starts right behind them, and the houses on it look over the plots to the water: the nearest stand 9 m above the sea, those farther up 40 m. The question is how high each plot can build while the houses keep most of their view of the bay and all of their midday sun in winter.

**The site is in the southern hemisphere** (latitude -41.3), so the sun is in the north at midday, over the bay. A building on the shore stands in front of both the view and the winter sun of the same facades.

The buildings and the ground are real. Changed from the data: the scene is turned so the shore runs along x (north is 14 degrees clockwise from +y, `north_deg`) and moved to the origin; each building is a block from below its lowest ground to its roof elevation, moved from the height datum of the buildings to that of the terrain (0.4 m lower) and drawn 2 cm smaller so that neighbors stay separate closed bodies; the low buildings on the four plots are removed, buildings under 40 m² or 3.5 m are left out, and identifiers are dropped. The terrain is a sheet of about 3,900 triangles, within 0.5 m of the 1 m elevation model near the plots and 1.5 m elsewhere, cut at the shore. The plots are drawn for the example and are not in the data. It is an illustration, not an assessment of a real site.

Buildings: © Wellington City Council, [Wellington Buildings](https://gis.wcc.govt.nz/arcgis/rest/services/PropertyAndBoundaries/BuildingFootprints/MapServer/0). Terrain: Wellington City Council and Toitū Te Whenua Land Information New Zealand, [Wellington City LiDAR 1m DEM (2019-2020)](https://github.com/linz/elevation). Both are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and changed as described.

**The example needs no weather file.** Views and Sun hours read none.

| # | Criterion | Mode | Test surfaces | Rule |
|---|---|---|---|---|
| 1 | View of the bay | Views | the walls toward the plots of 22 houses up to 50 m behind them | 66 % of the view kept (`threshold: view_kept`, `view_kept: 0.66`) |
| 2 | Midday sun on 21 June | Sun hours | the same walls | no shade from 11:00 to 14:00 on the shortest day (`threshold: 0`, the starting rule of the mode) |

**The bay is a distant feature below the horizon**: a band from bearing 280 through north to 50 degrees, from the horizon to 6 degrees under it, where the houses see the water. The slope itself hides part of it from some walls, and the terrain takes care of that. Sight lines that go down over a building to the water give each plot a height cap, not a corridor (see [view](modes.md#view)).

**The protected walls follow the slope.** Each wall is cut in panels about 3 m wide, and each panel starts 0.3 m above its own ground. A wall counts when it faces the nearest point of the plots (a cosine above 0.3), 2,992 m² in all. About 11 % of the test points see no water even with the plots empty, because other buildings or the slope stand in front of them; they protect nothing, and the run says so.

**The plots are drawn sites on sloping ground.** Each starts at the level of the street in front of it, 2.5 to 4 m above the sea, and may rise 30 m. The ground climbs 2 to 6 m toward the back of a plot, and the terrain removes the part of the volume below it.

With voxels of 1 m:

| After | Volume kept | Share of the maximum volume |
|---|---|---|
| View of the bay | 34,606 m³ | 61 % |
| Midday sun on 21 June | 24,320 m³ | 43 % |

With 30 m on every plot the houses would keep 36 % of their view. The first criterion brings it to 66 %. It holds the first two plots to 13 or 14 m above the street, but few houses see the bay over Plot 4, so the view alone leaves almost all of it at 30 m. The second criterion lowers that plot to about 10 m at the back and 17 m at the street, and takes less from Plot 3. The envelope then ends 13 to 15 m above the street on most of the first three plots, with taller corners on the first and the third.

**The share of the view decides the most.** Both criteria run in each row; the massing is the one below.

| View to keep | Volume kept | Floor area |
|---|---|---|
| 50 % | 50 % | 5,336 m² |
| 66 % (the example) | 43 % | 4,692 m² |
| 80 % | 37 % | 4,140 m² |
| 90 % | 30 % | 3,220 m² |
| Whole view | 12 % | 1,564 m² |

**Develop** gives each plot 70 % coverage of its own, a 4 m ground floor, 3 m floors and an 8 m module. No floor area ratio is set, so the envelope and the coverage alone decide how much is built: 4,692 m² in four or five storeys, about 2.5 times the area of the plots. In whole modules a floor covers at most 276 m², 60 % of its plot, less than the coverage allows.

**Simulate** starts with six studies of the houses, in pairs: the view of the bay, the sun on 21 June and the daylight, each *before* and *after*. *Before* is the plots with nothing on them (`geometry: none`), *after* is with the massing (`geometry: massing`); the low buildings that stand on the plots in the data are in neither. They are not run yet.

| Mean over the walls | Before | After |
|---|---|---|
| View of the bay | 35.5 % | 31.3 % |
| Sun on 21 June, 11:00 to 14:00 | 2.67 h | 2.66 h |
| Daylight (overcast sky component) | 27.5 % | 27.3 % |

Daylight is a study and not a criterion because the first two leave it almost whole.

`tools/make_hillside_above_a_bay.py` fetches the buildings and writes the files; it is given the place.

## In Grasshopper

**USC_ThresholdStage** has an `after` input, the last one: the `thr_result` of the thresholding stage of the criterion before. Empty, it behaves as before. To chain two criteria, give the second one its own Config (a different `out_dir`), Preprocess and ThresholdStage, and connect the first ThresholdStage's `thr_result` to the second one's `after`. The second stage decides only among the voxels the first one kept and never keeps one it removed. USC_Export and USC_Massing connected to the second criterion's Config and results then build from what both criteria kept. See [Grasshopper](grasshopper.md#components).

The daemon request behind it is a `run` that starts at `thresholding` with the `after` key (`RunRequest.after`; `run_pipeline(..., after=...)` in Python). A request with `after` and a chain file, or with `after` and a `start_from` other than `thresholding`, gets a `ConfigError` reply: a chain file links its criteria itself, and a stage that does not run thresholding would ignore `after` without a message. An engine older than this feature would ignore the key and run the second criterion on its own, so the ping reply lists the engine's `features`, and `usc_gh.run_stages` pings first when `after` is given. For an engine without `run_after` it raises "The UrbanSolarCarver engine running now is older than this definition and cannot chain criteria. Restart it from USC_Session." and sends no run request.
