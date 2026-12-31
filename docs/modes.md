# Carving Modes

USC supports seven carving modes, each using a different strategy to determine which voxels to remove from the maximum buildable volume.

## Mode overview

| Mode | Type | Weight Source | Requirements |
|------|------|---|---|
| `time-based` | Violation count | Sun vectors at the site | Location (typed or from the EPW) + analysis period |
| `irradiance` | Weighted | Perez all-weather sky | EPW + analysis period |
| `benefit` | Weighted | Heating-benefit sky | EPW + analysis period (+ balance temperature or a simulated-weights file) |
| `daylight` | Weighted | CIE overcast luminance | None (no EPW, no analysis period) |
| `tilted_plane` | Binary | Geometric fixed angle | Angle specification only |
| `radiative_cooling` | Weighted | Clear-sky emissivity + Bliss | Dew point temperature (no EPW) |
| `view` | Weighted | Solid angle of the view regions | `view_regions` (no EPW, no analysis period) |

## The site's location (`latitude`, `longitude`, `time_zone`)

Three optional settings place the site: `latitude` (degrees, -90 to 90, north positive), `longitude` (degrees, -180 to 180,
east positive) and `time_zone` (hours from UTC, standard time, -12 to 14 in steps of 0.25: India is 5.5, Nepal 5.75). Give all
three or none; one or two of them are refused. The default is none.

With the three, the sun and the sky are computed at that place; the weather file gives only the weather (radiation and
temperatures). This holds for `time-based`, `irradiance`, `benefit`, Simulate, the Sun tool and the sunrise and sunset in the
run summary. With none, the location is the weather file's, as before: a project that sets no location gives the results it
gave. The typed location takes the weather file's elevation when the project has a file, else 0. `time_basis` applies to the
site's time zone: standard time is the site's, daylight saving is one hour later and solar time is true solar time.

| Mode | Needs |
|---|---|
| `time-based` (Simulate: sun hours) | the three settings or a weather file |
| `irradiance`, `benefit` (Simulate: solar energy, useful solar energy) | a weather file; the three settings are optional |
| `daylight`, `radiative_cooling`, `view`, `tilted_plane` | neither |

`time-based` reads only the sun's position from the weather file, so with a typed location it runs without one. The sky of
`irradiance` and `benefit` takes the file's direct and diffuse radiation and builds the sky matrix at the site; the typical
building's weights are computed at the site too. A typed location far from the file's is the user's choice: the app shows the
distance and warns above 50 km, and warns when the typed time zone differs from the file's, because the file's hours are in
its own standard time.

## Sky patches and rays per patch (`rays_per_patch`)

The four weighted modes divide the sky into the 145 Tregenza patches, give each patch a weight, and trace rays from
every test point toward the patches its surface faces. A voxel's score is the weight of the rays that cross it.

With `rays_per_patch: 1` each point sends one ray to each patch centre. The centres are 12° apart in altitude (12° to
60° in azimuth), so the rays of one point reach a voxel layer at distance d about 0.21 × d apart. Rays from the other
points of a test surface fill the space between them only up to the surface's own extent. Beyond about five times
the height of the test surfaces, voxels between the rows of rays get no ray at all and score 0, and the scores show
horizontal and diagonal bands. On a brownfield of four sites (an earlier state of the brownfield example; facades 8 to 24 m high, maximum volumes 30 to 190 m away),
38 % of the maximum volume's voxels scored 0 and the tallest tower column scored 0 over four bands 4 to 12 m high.

`rays_per_patch` 4 (the default), 9 or 16 trace that many rays per patch. The patch is cut into 2 × 2, 3 × 3 or
4 × 4 cells of equal solid angle, and each ray points at a place in its cell drawn from a hash of the test point, the
patch and the cell, carrying that share of the patch weight. Neighboring points draw different places, so their
rays no longer line up into rows. The places depend on nothing else, so a run gives the same scores every time and
for any batch size; CPU and GPU agree to float32 rounding (their sine and cosine can differ in the last bit, so a ray
grazing a voxel edge may cross the neighbor). Rays that the surface does not face are skipped, so a patch its plane cuts counts the part
in front of it: a wall sees exactly half of the overcast sky.

Measured in daylight mode on an RTX 3060. The brownfield (19,193 test points), against 64 rays per patch; a district of many
buildings (`examples/test_inputs/multiple_buildings`, 527,000 test points, test surfaces beside the volumes, so little banding at 1 ray):

| `rays_per_patch` | Brownfield: voxels scoring 0 | Brownfield: keep or carve decisions that differ, when the voxels with 70 % of the score are removed | Brownfield: preprocessing | District: preprocessing |
|---|---|---|---|---|
| 1 | 38 % | 30 % | 1.15 s | 12.3 s |
| 4 | 6 % | 6.4 % | 1.18 s | 13.9 s |
| 9 | 5.5 % | 4.7 % | 1.20 s | 15.2 s |
| 16 | 5 % | 3.8 % | 1.33 s | 17.0 s |

The remaining zeros are voxels that no test point sees (behind context, or behind the surfaces). The sub-rays are
generated inside the tracing kernels, so memory does not grow with them. The rays are ordered by patch, so the GPU
threads that run together trace the same direction from neighboring points and find the voxels they visit in its
cache; this is what keeps the extra rays cheap.
`rays_per_patch: 1` reproduces the scores of the versions before sub-rays in `daylight` and `radiative_cooling`; in
`irradiance` and `benefit` the cosine below changes them. Time-based mode traces sun positions and `tilted_plane`
its planes, so neither reads this setting.

In `irradiance` and `benefit` a ray's weight is also multiplied by cos θ to its surface's normal (see [Thresholding strategies](#for-weighted-modes-irradiance-benefit-daylight-radiative_cooling)); `daylight` and `radiative_cooling` keep the patch weight.

## Context and terrain

Two optional meshes describe what is around (or inside) the site and stays whatever is built: `context_path` for
existing buildings and large trees, `terrain_path` for the ground. Both are opaque. Balconies, external shading
devices and billboards are not context. Without them a run is the same as before.

**Context** does two things, in every mode:

- **Whole columns go.** Where the context lies in a voxel column of the maximum volume (a voxel of the grid counts
  when its centre lies inside the context, not on its surface), the whole column is removed from the buildable mass,
  above and below the context. Nothing is built on top of kept buildings, under tree crowns or beside a chimney within
  its columns. To build on or over an existing building, remove it from the context. A context face shared with the
  maximum volume (a party wall) takes no voxel of the site. Only the context bodies that reach the voxel grid count
  here, so a large city model around the site costs little and its distant parts cannot disturb the result.
- **Rays that hit it are dropped** (ray-based modes: `time-based`, `irradiance`, `benefit`, `daylight`,
  `radiative_cooling`). Each ray from a test point is tested against the context mesh before scoring; a ray that hits
  it within `ray_length` adds nothing to any voxel, because that sun or sky is lost whatever is carved. The test is
  against the mesh, not the voxel grid, so context far outside the grid still blocks. Weights are not renormalised:
  a test point whose sky is half hidden keeps half its weight in play.

**Terrain** blocks rays exactly like context, but removes only the voxels whose centre lies below the ground (where
the terrain crosses the column's vertical centre line, the highest crossing if there are several). The rest of the
column stays buildable, so a sloping site keeps its volume above the ground. A voxel centre on the ground counts as
above it. An open sheet is fine; a column the
terrain does not cover keeps all its voxels.

**Test surfaces on context buildings.** A neighbor's facade is usually a face of its own context building. Each ray
starts 1 cm off the test surface along its normal and hits closer than 1 mm are ignored, so a test surface lying on
a context face is not blocked by that face; other parts of the same building (a second wing) block normally. A test
surface drawn inside a context mass, below the terrain, or facing into its own building has all its rays blocked:
the run reports a `test_points_blocked` warning with their count (ray-based modes), since those points protect
nothing.

**`tilted_plane`** traces no rays to the sky, so context and terrain only remove voxels there: the planes are the
same as without them.

**Account for context blocking** (`context_blocks_rays`, on by default). Off, the context and the terrain still
remove their voxels and still count as solid mass, but no ray is tested against them: the carving is the one that
ignores what they block, on the same reduced maximum volume, for comparison. The run report says when it is off.
The [performance](#performance-and-volume-of-a-carving) is measured with the context and the terrain blocking, as in
Simulate, whatever this switch says.
Dropping the rays lowers the scores, so with it on the cutoff usually needs another look. A view criterion can also
let the context hide none of its sight lines while the terrain still does: see `protect_hidden_views` under
[view](#view).

**Context and ground are solid.** The rule that keeps a facade's own building from counting as its obstruction (a
voxel the facade plane passes through, with mass behind it, is the facade's own skin) treats everything inside the
context and below the terrain as solid mass, like the maximum volume. The space under a tree crown or above a kept
building is not solid: a column removed there is empty, and a sliver of the maximum volume left in front of it counts
as an obstruction like any thin part of the maximum volume.

**Context mesh not closed.** The column rule needs closed (watertight) context bodies to tell inside from outside. An
open context mesh gives a `context_not_closed` warning: where an open body reaches the voxel grid, the columns removed
may be too few or too many. It still blocks rays.

The run report (and `summary["context"]` in the preprocessing diagnostics) gives the voxels removed by the context
columns and below the ground, the volume and share of the maximum volume removed, the rays dropped and their share
of the ray weight, and the test points with every ray blocked. Everything after preprocessing (thresholding,
`carve_above`, the slope limit, export, massing) sees the reduced maximum volume; the massing footprint leaves out
the columns context took.

### Band obstacles

Some things are too far or too large to model as context: a mountain range, a distant tower. A distant feature painted on the
band around the model (see [A Views criterion](ui.md#a-views-criterion)) can be ticked **Blocks sun and sky**. The app
then writes it into the config as `sky_obstacles`, a list of `{name, outlines}` beside `context_path`. It is a shared
setting, not a criterion key. Each outline is a list of `[bearing, altitude]` corners in degrees, bearing clockwise from
true north, altitude -90 to 90, checked like a `view_regions` outline: at least three corners, no self-crossing. Each corner is taken within 180 degrees of the one before it, so consecutive
corners must be less than 180 degrees of bearing apart; the closing edge, from the last corner back to the first, is not
adjusted. An outline round the whole horizon therefore needs corners in between, for example 0, 120, 240 and 360 on each
long side.

```yaml
sky_obstacles:
  - name: Ridge to the north
    outlines:
      - [[340, -2], [340, 14], [20, 18], [20, -2]]
```

- **Lookup.** The outlines become a table of 0.5 degree cells (720 by 360, north taken from `north_deg`); a cell is
  blocked when its centre is inside an outline. A ray or sky patch whose direction falls in a blocked cell is dropped, as
  a context hit is: it adds nothing to any voxel.
- **Order.** Obstacles are tested before the context; a ray behind both counts as behind the obstacle. They block when
  `context_blocks_rays` is off too, since they are not meshes.
- **Modes.** The ray-based modes (`time-based`, `irradiance`, `benefit`, `daylight`, `radiative_cooling`) drop the
  blocked directions. Views criteria (`view`) and the angle rule (`tilted_plane`) ignore obstacles, and obstacles never
  block a sight line. In Simulate every column, including "open", loses the blocked directions.
- **Coarseness at 1 ray per sky patch.** A patch is kept or dropped by its centre direction, so a feature smaller than a
  sky patch (about 12 degrees) blocks the whole patch or none of it. At 4, 9 or 16 rays per patch each sub-ray is looked up.
- **Report.** Under Context the line `Rays dropped by distant features: N of M rays (P%), Q% of the ray weight` (when the run has no Context section, the report gives the line its own `### Distant features` heading), and the run summary key
  `sky_obstacles` with `rays_total`, `rays_dropped` and `weight_dropped_share`. The context figures count only the rays
  the obstacles left, and "Test points with every ray blocked" counts points blocked by either.

Without obstacles every score is unchanged.

## Thresholding strategies

USC has two threshold strategies, the performance to keep (`performance_kept`) and a numeric cutoff on the scores, and in the `view` mode two more, `view_from_height` and `view_kept`. The right choice depends on the mode.

### For weighted modes (irradiance, benefit, daylight, radiative_cooling)

Scores are continuous **weighted sums**: the sky-patch weight of every ray a voxel blocks, times the area of protected surface that ray's sample point stands for (about `grid_step`² m², times its `edge_taper` weight when that is set). The score is a physical quantity, but somewhat too high, depending on the sample spacing (see [Scores and the sample spacing](#scores-and-the-sample-spacing)):

| Mode | Score unit | A voxel's score is |
|---|---|---|
| `irradiance` | kWh | the solar energy (direct and diffuse) it keeps from the protected surfaces over the analysis period |
| `benefit` | kWh | the same for the heating-useful solar energy only (the hours below the balance point, or the simulated weights) |
| `daylight` | m² | the overcast sky it hides from the protected surfaces, weighted by CIE overcast brightness, in m² of fully hidden sky |
| `radiative_cooling` | m² | the night sky's cooling potential it hides, in m² of fully hidden sky |

The patch weights of `irradiance` and `benefit` are kWh/m² per patch (Ladybug's sky matrix), counted on a surface facing the patch. The sky matrix runs Radiance's gendaymtx from the `pyradiance` package, a dependency, so no Radiance or Ladybug Tools installation is needed and every computer runs the same program; its output is read up to the end of its header, whose length differs between Radiance versions. The patches lie in the model's frame; with `north_deg` the sky is turned before Radiance's gendaymtx bins the sun into them, so each patch carries the radiation of the sky in its direction. Each ray counts its share of that weight times cos θ, the cosine of the angle between the ray and its surface's normal (per ray, so per sub-ray with `rays_per_patch` above 1), so the kWh are those the protected surface receives: a patch low in front of a facade counts fully, one grazing it nearly nothing, and a facade counts the sun that reaches it, as Simulate's solar energy does. Over a year in Golden an open horizontal point then receives 1,597 kWh/m² against the weather file's global horizontal 1,620, an open south facade 1,170 and a north one 263. The `daylight` and `radiative_cooling` weights are each patch's share of its sky and sum to 1, so 1 m² is the whole sky of 1 m² of open horizontal surface (a vertical facade sees half of it at most). Summed over a set of voxels a score counts what they block more than once when a ray crosses several of them; it compares voxels, it is not an energy balance.

| Strategy | How it works | When to use |
|----------|---|---|
| `performance_kept` (default, 0.7) | The least carving, highest scores first, that leaves the test surfaces this share of what an empty site gives them. The share is above 0 and at most 1; a higher one removes more volume. The volume left is the result. | **Recommended.** The setting says what the test surfaces keep, so it can be compared between projects, and no knowledge of the scores is needed. |
| Numeric value | Manual cutoff on the scores, in the score unit above. Voxels scoring above this value are carved. | **Advanced.** Pick it from the score histogram in `diagnostics/` (or the browser UI's). It depends on the weather, the period, the protected surfaces and the sample spacing, so it carries over between variants of one project with the same `grid_step`, not between projects. See [Scores and the sample spacing](#scores-and-the-sample-spacing). |

**The cutoff and `carve_above`.** Under both strategies one cutoff on the scores decides. With `carve_above` (the default), a column loses everything above its lowest removed voxel, so each voxel goes at the cutoff of the lowest high-scoring voxel below it. The performance and the volume are measured after this rule and after the slope limit.

**Slope limit (`max_slope_deg`, default 75 degrees for these modes, except `view`, where it is off).** Scores in a column are low near the ground, peak partway up and fall again, and a column is cut at its lowest voxel above the cutoff. Two neighboring columns whose peaks fall just above and just below the cutoff end 10-15 m apart, and small score differences leave single-column spires. After carve_above, each column may rise at most `tan(max_slope_deg)` above a 5 x 5 median of its neighbors' heights; anything higher is removed. Cliffs become ramps and spires end one step above their surroundings. The limit only removes voxels, and carving more before it never keeps more after it. In the ReSBE test blocks (33 m, 0.5 m voxels) it cut the spike area from 26-186 m² to 0-25 m² for 0-10% of extra obstruction score, reported as `obstruction_fraction_carved_by_slope_limit`. For the modes with a performance, `slope_limit_volume` gives what it took as a share of the maximum volume. The median window and the allowed step are counted in voxels, so at 1 m voxels the limit is weaker than at 0.5 m. `90` turns it off. Finer sampling (`grid_step`) reduces spikes only a little; they come from the column rule, not from rays missing voxels.

Both strategies, the score smoothing and the reported retention consider **occupied voxels only**. Rays also cross the empty cells of streets, courtyards and the grid margin, and those cells typically hold 60-80% of the total score mass; including them would make the result depend on how much air the grid contains.

#### Performance and volume of a carving

The scores do not say what the test surfaces still receive, because a ray that crosses several voxels is counted in the score of each of them. So in `daylight`, `irradiance`, `benefit` and `radiative_cooling` thresholding measures two figures. The first is what `performance_kept` sets, and both are reported after every carving, also at a numeric cutoff:

- **Performance**: what reaches the test surfaces with the kept volume in place, as a share of what they receive with the site empty (the context and the terrain stay, and block as they do in Simulate, also with `context_blocks_rays` off). It is the mean over all test points of the mode's own metric in Simulate, with the cosine of the angle between each ray and the surface: the overcast sky component for `daylight`, solar energy for `irradiance`, useful solar gains for `benefit`, cooling sky for `radiative_cooling`. The weights of `edge_taper` are not applied. The value **before carving** is the same share with the volume the criterion received.
- **Volume**: the kept voxels as a share of those of the maximum volume and, in a chain, also of those the earlier criteria left.

Nothing is reported when nothing reaches the test surfaces on an empty site, or when no voxel is left to decide about. The view mode reports the view kept instead (see [view](#view)).

**How the cutoff is found.** The scores of the analysis give at most 32 candidate cutoffs, and the cutoff that cuts no score is added to them. Thresholding builds the final mask of each, slope limit included, and one trace of the rays gives the performance at all of them: a curve of performance and volume. The search then narrows between the two candidates around the share asked, from both sides:

- The mask changes only at the score of a voxel, so a cutoff is read at one of the scores that lie between the two ends: the one nearest to where the straight line between the ends gives the share asked. The carving at that cutoff is traced. When the last two readings moved the same end, the next one is the middle one of the scores between the ends.
- A reading that reaches the share, to within 0.1 point below it, becomes the lower end. One that falls short becomes the upper end.
- The search ends when the lower end gives at most 0.2 point more than the share asked, when no score is left between the two ends, or after six readings. The lower end is the cutoff taken. A candidate that is already this close is taken without a reading.

Only the candidates and the scores of the analysis decide, so the same settings give the same mask in the app and from the command line, in a new folder or in one that holds an earlier run. On two example chains, at shares from 75 to 95 %, the share reached was between 0.09 points below and 0.15 points above the share asked, each in one reading, except where the least carving already gave more.

On a small volume close to its test surfaces single voxels change the performance by more, so the share reached can be further above the share asked. Measured at 60 shares from 40 to 99 %, where a cut was needed:

| Scene | Mean excess | Largest excess | Readings on average |
|---|---|---|---|
| 10 m cube, 0.5 m voxels | 0.17 points | 1.00 points | 2.6 |
| 10 m cube, 1 m voxels | 0.66 | 1.69 | 1.8 |
| 12 m plot across a street, 1 m voxels | 0.04 | 0.39 | 1.6 |
| 12 m plot across a street, 0.5 m voxels | 0.03 | 0.18 | 1.3 |

On the two cubes the largest excess is a step between two neighboring scores: a search with no limit on its readings, down to the last score between the two ends, gave the same largest excess. In no scene did a higher share keep more volume. On District of many buildings (Solar energy over the year, 1 m voxels) every share from 70 to 95 % in steps of 5 took one reading and was reached to within 0.03 points.

**What a carving can answer** (`outcome` in the summary):

| Outcome | Meaning |
|---|---|
| `reached` | The share asked is kept, to within 0.1 point |
| `already_there` | The least carving gives the share asked or more, so no score is cut. It is a normal result, without a warning. On the packaged examples a share of 70 % would already be there for the Daylight criterion of *Tower beside a park* (73.3 %) and for the Daylight (85.7 %) and roofs criteria of *Gap plot in a row of townhouses*, so these examples come with a higher share |
| `not_reached` | No cut reaches the share. The result is the least carving that reaches the most, with the issue `performance_kept_not_reached` |

When nothing reaches the test surfaces on an empty site, no score is cut and the run reports `performance_no_open_rays`. For `irradiance` and `benefit`, a period whose hours have no sun is reported too (`zero_patch_weights` with the cause `no_sun`).

**The least carving.** The slope limit acts at every setting, also when no score is cut. In a chain the least a criterion can carve is therefore what its slope limit alone takes from the volume it received, and that alone can raise the performance above the share asked. In the example *Tower beside a park* the Daylight criterion receives a volume at 68.8 % and its slope limit alone brings it to 73.3 %. `max_slope_deg: 90` switches the slope limit off.

**What it costs.** Thresholding on the test model `examples/test_inputs/multiple_buildings` (1 m voxels, RTX 3060):

| Run | Time |
|---|---|
| At a numeric cutoff, analysed with `performance_readout: false` | 0.93 s |
| A first carving at a numeric cutoff with the readout on: the curve is built and the carving at the cutoff is traced once | 9.35 s |
| A first carving at `performance_kept: 0.9` | 9.5 s |
| Another share in the same output folder, which reuses the curve | 2.6 s |

The last two took one reading each. Each further reading, up to six in all, builds and traces one more mask. On this example a carving that reused the curve took 2.4 s with one reading and 0.95 s with none, so by that difference each further reading adds about 1.5 s.

**Without the measure.** `performance_readout: false` acts at preprocessing, which then does not write what the performance is measured with. `performance_kept` needs it: a config with the setting off and no numeric threshold is refused when it is loaded, and an analysis without the measure is refused at thresholding, with a message to run preprocessing again. At a numeric threshold the setting changes no voxel, and over an analysis that has the measure thresholding reports the performance whatever the setting says by then. For a sweep over many cutoffs, run preprocessing with it off.

**In a chain** a criterion's figures are of the volume left after its own carving, and its value before carving is that of the volume it received from the criterion before it. The share asked is always of what an empty site gives, not of what the earlier criteria left. Later criteria only remove volume, so they can only raise its performance.

**Compared with Simulate.** These figures count whole voxels, while Simulate clips the envelope by the maximum volume. The voxels stand out of the maximum volume by up to about half a voxel, so Simulate reads a little higher: by 0.1 to 0.2 points on two packaged examples. On a plot only a few voxels wide the difference is larger, and it grows as less is carved: on a 12 m plot at 0.5 m voxels 0.9 points at 82 % kept and 1.5 points at 70 % kept, and at 1 m voxels 2 points at 82 % kept. The value before carving is lower by more: about 0.5 points on those examples and 5 on that plot.

### Scores and the sample spacing

The scores of the weighted modes and of `time-based` rise with the sample spacing (`grid_step`). Each sample point counts as a full `grid_step`² of surface. The sampling also puts points along the edges of each surface, so together the points stand for more area than the surface has. The excess is larger for small or narrow surfaces and for a wider spacing. The sum of all scores in two of the example models, compared with a spacing of 0.5 m (`daylight` and `time-based`, 2 m voxels):

| Test surfaces | 1 m | 2 m |
|---|---|---|
| `new_building`, 357 windows, half of them under 3 m² | +25 to 27% | +87 to 92% |
| `multiple_buildings`, 423 surfaces, half of them over 280 m² | +6% | +14 to 15% |

- With a numeric cutoff, choose the cutoff again after changing `grid_step`. If `grid_step` is not set, it is half the voxel size, so changing `voxel_size` changes it too.
- With `performance_kept` the effect is small, because the performance is a share and most of the excess cancels out. In five `daylight` runs, counting each point by its real area changed the volume kept by at most 0.7 percentage points.

### For violation-count modes (time-based, tilted_plane)

`time-based` scores measure **how much protected surface a voxel shades, and for how long**, in m²·h: the shaded test-surface area times the duration, summed over the analysis period. Each sample point stands for about `grid_step`² m² of surface and each sun position for 1/`sun_steps_per_hour` h. The scores are somewhat too high, more so at a wide spacing (see [Scores and the sample spacing](#scores-and-the-sample-spacing)).

| Threshold value | Meaning |
|---|---|
| `0` (default) | **Strict**: remove any voxel that shades any protected surface at any sampled moment |
| `5` | Tolerate a voxel that shades up to 5 m²·h, e.g. 5 m² of facade for one hour, or 1 m² for five hours |
| `None` | Uses the default (0 = strict) |

`performance_kept` does **not apply** to violation counts and raises an error as their `threshold`. `tilted_plane` is strictly binary (see below).

!!! tip "Physically interpretable thresholds"
    The time-based threshold has a direct meaning: `threshold: 0` means zero shadow tolerance during the analysis period; `threshold: 5` lets each voxel cast up to 5 m²·h of shadow on the protected surfaces. A numeric threshold of a weighted mode is read the same way in its unit: `threshold: 20` in `irradiance` keeps a voxel that blocks up to 20 kWh over the period.

### For the view mode

The `view` mode has two rules of its own. The default is `threshold: view_from_height`: every test point at or above a height keeps its whole view, set with `view_from_height_m` (metres above the lowest test point of the criterion, default 0) or `threshold: {method: view_from_height, value: 12}`. The other is `threshold: view_kept`: the least carving that keeps a share of the view, above 0 and at most 1, set with `view_kept` (default 0.75) or `threshold: {method: view_kept, value: 0.6}`. A numeric cutoff (in m² of fully hidden view) also works in a config file, as in the weighted modes; the app offers only the two rules. `performance_kept` is refused in this mode, which measures the view kept instead. `view_from_height` and `view_kept` are refused in the other modes. See [view](#view).

## time-based

Casts rays from test surfaces along actual sun vectors for specific dates and times. Each voxel's score is the shading it causes (m²·h, see above); with the default `threshold: 0`, a voxel is carved if **any** sun ray passes through it. There is no sky-patch weighting.

The sun is sampled `sun_steps_per_hour` times per hour (default 12, i.e. every 5 minutes). The sun moves about 15° of azimuth per hour, so hourly sampling leaves gaps between the ray sheets of consecutive hours in which mass survives while still shading the protected surface between samples; at 1 m voxels, 5-minute sampling closes them for obstructions up to ~40 m away. Ray count grows linearly with this value.

### Time basis: standard, daylight saving or solar time (`time_basis`)

By default (`time_basis: standard`) the hours of the analysis period are the EPW's local standard time.

With `time_basis: daylight_saving` they are daylight saving (summer) time: standard time plus one hour, on every date of the period, so 13:00 is read as 12:00 standard time. Weather files carry no daylight saving dates (TMY files leave the EPW header's field empty), so USC does not look up when the clocks change: a period that runs past the change of the clocks is one hour off on the days outside summer time. Split such a period, or use standard time.

With `time_basis: solar` they are true solar time: 12:00 is the moment the sun crosses the meridian, due south at a northern mid-latitude site, on every date. Solar-fence rules (Boulder: 21 December, two hours each side of solar noon) and the Japanese shadow regulation define their hours this way.

The two clocks differ by the equation of time (between about −14 and +16 minutes over the year) plus the site's distance from its time-zone meridian (4 minutes per degree of longitude). Solar noon in standard time:

| Site | 11 Feb | 21 Jun | 3 Nov | 21 Dec |
|---|---|---|---|---|
| Golden, CO (bundled EPW, 105.2° W, UTC−7) | 12:15 | 12:03 | 11:44 | 11:59 |
| Athens (23.7° E, UTC+2) | 12:39 | 12:27 | 12:09 | 12:23 |

So a 10:00-14:00 window read in standard time is up to 39 minutes off a 10:00-14:00 solar-time rule in Athens, and the carved envelope shifts with it. Ladybug computes the sun position in either clock (`is_solar_time`).

`time_basis` is read by `time-based` only. `daylight_saving` and `solar` are refused in `irradiance` and `benefit`: their analysis period selects hourly EPW records, which are in standard time, so reading the period in another clock would pair each hour with the wrong weather record. Modes without an analysis period (`daylight`, `tilted_plane`, `radiative_cooling`) ignore it with the usual "does not use" warning. In the browser UI it is **Time** (Standard time / Daylight saving time / Solar time) under "More sun settings".

```yaml
mode: time-based
analysis_period: {st_month: 12, st_day: 21, st_hour: 10, end_month: 12, end_day: 21, end_hour: 14}
time_basis: solar   # 10:00-14:00 true solar time
```

**Use case**: protect direct sunlight during specific hours (e.g., winter solstice 10:00-14:00).

**Threshold semantics**: see [violation-count thresholds](#for-violation-count-modes-time-based-tilted_plane) above.

## irradiance

Weights each Tregenza sky patch by its cumulative direct + diffuse irradiance over the analysis period, using the Perez all-weather sky model. Voxels blocking high-irradiance patches receive higher scores.

**Use case**: climate-based solar resource assessment over an entire heating or cooling season.

## benefit

Similar to irradiance, but weights hours by a heating-benefit criterion. Two weightings are available:

**Simple weights (default)**: only hours when the outdoor temperature is below `balance_temperature - balance_offset` contribute to patch weights. This protects solar access in the hours when it is useful for passive heating.

**Use case**: maximize passive solar heating potential during the heating season.

**Key parameters**: `balance_temperature` (free-running balance point; default 15 °C, typically about 12 °C for commercial to 18 °C for residential buildings), `balance_offset` (dead-band width, default 2 °C).

**Cold period**: `urbansolarcarver.sun_and_sky.cold_period.cold_period_from_weather_file(epw_path, base_temperature)` gives the start and end dates of the site's cold period, to use as the analysis period: the longest run of days whose 31-day running mean dry-bulb temperature (wrapping across the new year) is below the base, for benefit mode `balance_temperature - balance_offset`. It may wrap across the new year. Hours the EPW marks missing (99.9) are left out. The browser UI offers it as a preset of the analysis period. With `simulated_weights_path` set, the balance values are unused by the mode, so the cold period found from them describes the simple rule, not the simulated building. In climates whose temperature stays near the base all year, the longest run can be short and its dates arbitrary.

### Simulated weights

Instead of the binary cold-hour rule, benefit mode can consume hourly weights derived from a thermal simulation of a typical building (the compact 5R1C hourly model from ISO 13790). For every hour of the year the simulation answers: *if one extra watt of sun arrived in this hour, how much less heating, and how much more cooling, would the building need over the whole year?* This captures thermal lag (a noon gain stored in the mass and released into the cold evening still earns credit), diurnal mass state, and gain saturation, none of which the binary rule can express. The simple rule is the special case where the weights are 0 or 1.

Generate the weights once from an EPW and a building **archetype** (roughly ten numbers describing a typical building; the easiest form is a shoebox with per-facade window-to-wall ratios, see `configs/archetype_example.yaml`):

```bash
urbansolarcarver simulate-weights -e weather.epw -a configs/archetype_example.yaml
```

This writes `simulated_weights.json` (the weights plus full provenance) and a `.png` preview of the weights next to it. Then point a benefit config at the artifact:

```yaml
mode: benefit
simulated_weights_path: simulated_weights.json
# include_harm: true   # experimental: also subtract summer-overheating contributions
```

**In the browser app** the same weights come from the Settings of a Solar heating criterion: **Which hours count**, **Energy-weighted**. The project's **typical building** is chosen from a library (read-only examples grouped by the source of their values, and the user's own entries; a new project has none until one is chosen), edited in a form (its use, fabric and summer shading; under Advanced its room, roof and floor, and air) and calculated there or by Run analysis. Its default room is a square turned 45° with the same window share on its four walls, roof and floor adiabatic, so the weights favour no direction ([Simulated Benefit Weights: in the app](simulated-weights.md#in-the-app)); the app writes `simulated_weights_path` into the criterion's config and leaves out its balance values. See [Browser UI: the typical building](ui.md#the-typical-building).

A full-year `analysis_period` is the natural choice with simulated weights, since the schedule itself selects the useful hours. `balance_temperature` / `balance_offset` are unused (USC warns if you customize them). With `diagnostic_plots: true`, the run's diagnostics include a comparison dome showing how the simulated weights shifted the sky relative to the simple rule.

**Use case**: benefit envelopes that respond to the thermal mass, insulation, and glazing of the building stock being protected.

**Key parameters**: `simulated_weights_path`, `include_harm` (experimental; without declared seasonal shading (`shading_hot` in the archetype) harm is overstated, so treat it as a bracketing scenario).

See [Simulated Benefit Weights](simulated-weights.md) for the engine's documentation (what it implements, how it was validated against RC_BuildingSimulator, the archetype inputs, and the declared limitations) and Tutorial 5 (`examples/5_benefit_5r1c.ipynb`) for an end-to-end walkthrough.

## daylight

Weights sky patches using the CIE standard overcast sky luminance distribution. Direct sun is not considered: each patch's weight is its overcast-sky luminance, which depends on the zenith angle, times its solid angle, scaled so the weights sum to 1. No weather file or analysis period is needed.

**Use case**: protect diffuse daylight access (e.g., for daylighting codes, visual comfort).

## tilted_plane

Traditional geometric solar envelope method. Every voxel above a tilted plane at a fixed angle from each test surface is carved. No weather data is involved. Each sample point casts one ray at the plane angle, outward along the facade's horizontal normal, and every voxel at or above that ray in its (x, y) column is removed: the whole half-space above the plane, not only the band the rays cross. Where two test-surface panels meet at a convex corner or kink, their rays diverge; extra rays from the corner sweep the headings between the two normals, so the plane rotates around the corner (at 45 degrees, a column outside a right-angle corner is capped at its distance from the corner). Concave corners need no extra rays: the two planes already meet there.

The angle can be a single float (applied uniformly) or a list of 8 floats (one per compass octant N, NE, E, SE, S, SW, W, NW, chosen by the direction each facade faces).

In the app the plane can also be typed as a height-to-width ratio: under **Plane angle**, choose **As height to width** and type how many meters the building may rise for each meter of distance (1.5 for "1.5 times the street's width"). The app turns it into the angle, arctan of the ratio, to two decimals, and shows it beside the field ("1.5 : 1 = 56.31°"); with one value per direction each direction takes its own ratio. Only the angle is stored and sent to the engine, so a config file still holds `tilted_plane_angle_deg`, and a project opened again shows the angle until the ratio is chosen again.

**Use case**: quick regulatory envelopes, traditional Knowles-style solar access planes.

**Key parameter**: `tilted_plane_angle_deg`

### Example: the angle rule of the Greek New Building Regulation

The app's example *Angle rule on a sloping corner plot* is this mode on a corner plot, as the Greek New Building Regulation (law 4067/2012, article 15) describes it for its ideal envelope ("ideato stereo"). Along a street of width W the code lets a building rise 1.5 W at its building line and continue above that under a plane of the same slope, 1.5 m up for each meter back. That is one plane that starts on the ground at the building line across the street, at arctan(1.5) = 56.31 degrees.

- **Test surfaces**: the street facades of the buildings across each street, from the ground up. The plane starts at the lowest point of a test surface, so the lower edge of a facade must lie on the street's ground at the opposite building line; the height of the facade changes nothing. Where no building stands across the street, extrude the opposite building line upward into a vertical strip that faces the plot.
- **Angle**: `tilted_plane_angle_deg: 56.31`, or in the app **As height to width** with 1.5.
- **Maximum volume**: the plot, from its ground up to the greatest height allowed (32 m above its lowest point in the example).

In the example the plot is 30 by 20 m between a 12 m street that rises 5 m and a level 8 m street. The planes are 18 m and 12 m high at the plot's two building lines and meet the 32 m top about 9 m and 10 m behind them; 83 % of the maximum volume is kept. The project is placed in Athens (37.98° N, 23.73° E), which the Angle rule does not read but Simulate's sun studies do, and Develop starts with a FAR of 4, 60 % site coverage, a 32 m height limit and a 5 m module. The example covers the part of the rule that depends on the streets. It is an illustration, not a check of a building permit.

**Threshold semantics**: this mode is strictly binary: a voxel either protrudes above the cut plane or it does not. Do not set `threshold`; leave it unset (the default `None`). Setting any string method or a numeric value > 0 raises a validation error.

## view

Keeps the view from the test surfaces toward the regions you mark: the sea, a ridge, a landmark. In the app you paint them as distant features; a config file gives them as regions. A criterion can instead look at nearby things given as geometry, its [targets](#view-targets-nearby-things-given-as-geometry). A voxel's score is the share of the view it hides from the test surfaces, in m² of fully hidden view. No weather file and no analysis period are needed.

```yaml
mode: view
threshold: view_from_height   # the default; view_kept is the alternative
view_from_height_m: 12.0       # test points 12 m or more above the lowest one keep their whole view
view_regions:
  - name: Sea
    outline: [[190, -6], [260, -6], [260, 0], [190, 0]]
    starts_at_m: 400.0
```

**A region** is an outline of corners `[bearing, altitude]` in degrees, with a name. The bearing runs clockwise from true north (with `north_deg` set, from the model's north), the altitude from -90 (down) to 90 above the horizon, negative below it. A rectangle is four corners. A region gives `outline` (one closed outline) or `outlines` (several; a cell belongs to the region when its centre lies inside any of them), never both. An outline has at least three corners and its edges must not cross. Each corner is taken within 180 degrees of the one before it, so a region wider than 180 degrees needs corners in between. The closing edge is not adjusted: the last corner connects back to the first as their bearings then stand. Optional per region: `starts_at_m`, `level_m` and `colour`. The app paints a feature as squares 2 degrees on a side and writes it as a region with `outlines`, one rectangle for each run of squares, and its colour. The app does not set `starts_at_m` or `level_m`: only a config file gives them. `outline` (one closed outline) and `outlines` (several) are two ways to write a region's shape, and the same shape gives the same cells either way. A direction above 46 or below -30 degrees cannot be painted in the app, and a config can still give it.

**The regions of a criterion count as one view.** The view is cut into direction cells, and a cell's weight is its solid angle, so a wide region counts more than a narrow one; in the app, the features a criterion picks are weighted over their painted squares, and a wide feature counts more than a narrow one in the same criterion. There are no weights per region. A cell that lies in two regions belongs to the first. A region whose cells all lie in regions listed before it is refused, with a message that names them, since it would have no view to report. To give a small landmark its own say, make it a feature (or a region) of a criterion of its own, a step of a [chain](criteria.md) with its own threshold.

**The regions stand for distant things.** In the app a feature is a set of directions, the same for every test point, and so is a region in a config; a ray is not aimed at a place. The error of that is about the spread of the test points divided by the distance of the thing, in plan and in height. Test points 20 m apart looking at a ridge 2 km away differ in direction by about 0.6 degrees.

**Views below the horizon.** The terrain stops rays as in every mode. For a region with altitudes below 0, `starts_at_m` drops a ray that comes down to the region's level closer than that distance from its own test point, so what is near does not count as the sea. The distance is measured in plan. A ray going down from a test point at or below the region's level is always dropped. `level_m` is the elevation of the thing seen, in model coordinates; without it the level is the lowest elevation of the terrain when the run has one, and of the maximum volume otherwise. The rule does not look at `ray_length`. A region that goes below the horizon with no terrain (or with a terrain that blocks nothing, `context_blocks_rays` off) and no `starts_at_m` raises the warning `view_below_horizon_without_ground`, since nothing then tells its land from what lies beyond it. With terrain, a higher test point sees more of a thing below the horizon than a lower one.

**Views that existing buildings already hide** (`protect_hidden_views`, off by default). By default a sight line that an existing building (the context) already hides does not count: that view is lost whatever is carved. The volume behind such a building may then stay tall, a strip in its view shadow. With `protect_hidden_views: true` the context hides no sight line of this criterion, so those views are protected too. The terrain still hides sight lines and `starts_at_m` still applies: the ground is not a thing that may be gone tomorrow. The context still removes its voxel columns and still counts as solid mass. The view kept is then counted against the view with no building in the way, so it includes views nobody has today. It is a setting of the criterion: a sun or daylight criterion in the same chain keeps the context blocking its rays. With `context_blocks_rays: false` nothing hides sight lines in any criterion, as before. The run report and `summary["view"]` of the preprocessing diagnostics (`protect_hidden_views`) say when it is on.

**The cell size** follows the voxel size, the largest distance from a test point to the voxel grid and `rays_per_patch` (shared by a chain): one voxel at that distance, times the rays per side, kept between 0.1 and 1 degree. A cell is as high as half its width. Views traces at least 4 rays per cell, so `rays_per_patch: 1` traces 4. A region smaller than one cell is refused with an error that names it: make it larger (in the app, paint more squares for the feature). A larger `voxel_size` makes the cells larger, so it does not help. When the run also reports `view_cells_coarsened`, the cells were cut larger to fit the large regions: a smaller large region, or a larger `voxel_size` for that issue only, brings them back toward the size above.

**Large regions get larger cells.** A run traces at most 320,000 sub-rays per test point (cells times rays per cell, 20,000 cells at 16 rays). When the regions need more at the cell size above, the cells are cut larger until they fit, also above 1 degree, and the run reports `view_cells_coarsened` with the cell size wanted and the one used. Sight lines are then farther apart than one voxel at the far side of the site, so the scores can show bands. A larger `voxel_size` or smaller regions avoid it. The run is not refused for this. The preprocessing diagnostics give `cells` and `cell_deg` in `summary["view"]`, with `cell_deg_wanted` when the cells were coarsened, and `levels`: per region, the level of its ground rule in model coordinates (null for a region without `starts_at_m`).

**The threshold** has two rules, and each fits a different question. The height rule says who keeps the view: every test point it counts keeps all of it. The share rule gives the most volume for a total: the view kept over all the test points reaches the share asked, and some points may keep little.

| Rule | Setting | Reads as | Fits |
|---|---|---|---|
| `view_from_height` (default) | `view_from_height_m`, in m, at least 0, default 0 | Every test point at or above this height keeps every sight line it has to the regions. The points below are not counted | The floors that must keep their view are known, as in a planning rule that protects the view from named viewpoints |
| `view_kept` | `view_kept`, above 0 and at most 1, default 0.75 | The least carving that keeps this share of the view the test points have on an empty site | A share of the view is the aim and no point has to keep all of it |

**Views kept from a height** (`view_from_height`; **Whole view** in the app, which shows the height only under More carving settings as "Include test points from", 0 by default, and draws the test surfaces below it gray in the 3D view). The height is in metres above the lowest test point of the criterion, the same datum as the height bands of the report; the preprocessing diagnostics give that point's elevation in the model's coordinates (`points_lowest_z` in `summary["view"]`, beside `points_top_m`). Height 0 counts every test point. A height above the highest test point counts none and carves nothing for the views (`view_height_above_points`); a slope limit set in the config still applies. Preprocessing writes `view_heights.npy` beside `scores.npy` and `view_measure.npz`: for each voxel, the height of the highest test point one of whose sight lines crosses it, and -1 where none does. The manifest names it (`view_heights_path`) and gives the height of the highest test point (`view_points_top_m`). Thresholding carves the voxels whose height is at or above the one asked for, then `carve_above` reads the same field. Changing the height re-runs thresholding only. A preprocessing folder without the field stops thresholding with a message to run preprocessing again. Under this rule score smoothing is never applied, and the slope limit is off unless `max_slope_deg` is set, because the result follows the rays exactly; a slope limit you set applies, and a `score_smoothing` above 0 gives the issue `score_smoothing_unused`. The threshold value in the diagnostics, the run summary and the run report is the height asked for, in m. A kept volume (`kept_volume_path`) is never carved, so a counted point can lose view to it: the results then give the view the counted points keep, and the issue `view_counted_points_lose_view` says so. An envelope carved whole says so in the rule's own words: keeping every view from that height removes the whole volume, and a greater height counts fewer test points. The guarantee is for the sight lines the run traces; a different sampling of the same surfaces showed a few counted points between 95 and 99 % on the brownfield scene.

**Share of the view** (`view_kept`). `view_kept: 0.75` asks for the least carving, in the order of the summed scores, that keeps 75 % of the view the test points would have on an empty site (with only the context and the terrain; with `protect_hidden_views`, the terrain only). There is no search. One trace gives the view kept at every candidate cutoff (up to 4096), and the cutoff is read from it: the largest candidate that still reaches the share. A second trace measures the result. Carve_above is part of the mask it measures. Smoothing keeps the default of the weighted modes. The slope limit is off unless `max_slope_deg` is set, so the view reached is the share asked, within the resolution of the candidates; a slope limit you set carves after the cutoff is chosen, so the view reached can then be above the share asked. The results show both, asked and reached. The view an empty site leaves is measured once in preprocessing and stored in `view_measure.npz`, per test point and per direction cell.

**The open view per direction cell.** Under every method, thresholding in the Views mode writes `view_cells_open.npz` beside `mask.npy` (the manifest names it, `view_cells_open_path`). Per direction cell of the run's regions it holds the cell's azimuths in the model frame, clockwise from +Y with `north_deg` included (`az_low_deg`, `az_high_deg`), its altitudes (`altitude_low_deg`, `altitude_high_deg`), its region (`region_of_cell`), the weight of its sight lines that an empty site leaves open (`open_empty`) and that the final mask leaves open (`open_now`), summed over the test points, and the run's `north_deg`. The cells of a region sum to the region's figures in the report. The trace that measures the final mask gives these sums; when nothing was carved that trace runs for them alone. A preprocessing folder written before the sums were stored thresholds as before and writes no such file.

**The curve.** Both rules report how the view and the volume change along the value asked: `view.curve` in the thresholding diagnostic and in the run summary. It holds `against` (`height_m` or `view_kept`), up to 64 points of value, view kept and volume kept, the value chosen, and whether a slope limit applied after it. The app draws it as the chart "View and volume kept". Under the height rule the results also carry `view.counted`: from which height, how many test points and the view they keep.

**Example.** The brownfield scene (sea region, 1 m voxels, 16 rays per cell, an RTX 3060). Volume kept and view kept are over all the test points. The counted points kept 100 % of their view in every row of the first table. The carving step takes about 2 to 3 s.

| Height rule, from | Volume kept | View kept |
|---|---|---|
| 0 m | 39.9 % | 100.0 % |
| 6 m | 41.6 % | 97.9 % |
| 12 m | 54.4 % | 89.5 % |
| 18 m | 55.6 % | 76.8 % |

| Share rule, asked | Volume kept | View reached |
|---|---|---|
| 50 % | 76.1 % | 50.2 % |
| 75 % | 68.2 % | 75.1 % |
| 90 % | 60.2 % | 90.0 % |

**The report** gives, in the Carving section, the view kept in all and at the start (before carving), the view kept toward each region, the view kept by height in bands of 6 m above the lowest test point, the test points with no view left (of those that had one on an empty site). Under the height rule it adds the counted points, and under the share rule one line with the share required and the share reached ("View required: 75%, reached 75.4%"). The same figures are in `summary["view"]` of the thresholding diagnostics; the curve is there and in the app, not in the report. The Preprocessing section names the regions, the cells and their size. For a chain, the report also gives a short view block for each view criterion after the Criteria table, with its regions, cells and cell size, since the Preprocessing section describes the last criterion only. The issues of the mode are `view_no_open_rays` when no test point sees any region on an empty site, under either rule (nothing is carved; a test surface facing up sees no region below the horizon), `view_kept_not_reached` when even the most this criterion can carve keeps less than asked (the result carves the least that keeps the most view it can, and nothing when carving opens no view), `view_height_above_points`, `view_counted_points_lose_view` and `score_smoothing_unused` under the height rule, `view_below_horizon_without_ground` and `view_cells_coarsened`.

**View kept is measured on the voxel grid**, with the sub-rays the scores were made with, until the first occupied voxel. Against the same sub-rays tested on meshes (the context, and the context with the exported envelope), it differed by 0.0003 on the plot scene of the tests (South region, carve fraction 0.5, view kept 0.264 on voxels, 0.263 on meshes; `tests/test_view_measure_against_meshes.py`). On the brownfield scene (19,193 test points, 1 m voxels, a Sea region below the horizon that starts at 400 m) the two agreed to 0.0001 at 50, 75 and 90 % view kept.

**What the forms look like.** Sight lines to a distant horizon are nearly level, so only the lowest part of the volume, at the height of the test points, scores. `carve_above` then removes what stands above a carved voxel in its column. Without terrain, a view clears whole columns, as a corridor toward the region. With terrain and a thing below the horizon, the forms are height caps: a column may rise up to the sight line over the ground and no higher.

**Where the view is taken from** (`viewpoint`, `surface` by default). `surface` is a facade or window: the sight lines start at the test surface and only those in front of it count. A level surface, such as ground, then sees only what lies above the horizon, and the run warns of test points on surfaces up to `standing_max_slope_deg` from level (`view_surfaces_suit_standing`). `standing` is a person standing on the test surface: the sight lines start `person_height_m` above it (1.5 m by default, up to 10) and go in all directions. Test points on surfaces steeper than `standing_max_slope_deg` (20 by default) are left out and reported (`view_surfaces_too_steep`). When all are steeper the run completes with a warning (`view_no_surface_to_stand_on`): the criterion protects no view and carves nothing. The height of `view_from_height_m` is still measured on the surface, not at the eyes. The setting works the same for distant features and for targets. In a chain, `person_height_m` and `standing_max_slope_deg` are shared: they are set once at the top of the config, for every criterion.

**In Simulate**, the metric Distant features in view measures what a criterion of distant features protects; a study made from a criterion that looks at targets shows the sky view factor. See [View studies](simulate.md#view-studies).

**Use case**: sight lines toward the sea, a skyline or a landmark, from windows and facades or from people on a square or a street.

**In the app**, the regions are distant features painted as squares on a band around the model in the Distant features section of Inputs, saved with the project, and picked by each Views criterion with a tick. The app writes the picks into the config as `view_regions`; see [A Views criterion](ui.md#a-views-criterion).

**Key parameters**: `view_regions`, `viewpoint`, `person_height_m`, `standing_max_slope_deg`, `view_from_height_m`, `view_kept`, `protect_hidden_views`

### View targets: nearby things given as geometry

A distant feature is a direction. A nearby thing (a church, a monument, a park, a lake seen from above) cannot be one, because its direction changes from one test point to the next. A Views criterion can look at **targets** instead: surfaces given as geometry. Its test points keep sight lines to points on those surfaces, and each sight line ends at the target.

```yaml
mode: view
threshold: view_from_height
view_from_height_m: 0
view_targets:
  - name: Church
    path: "path/to/church.ply"   # a surface file, read like a test surface file
```

**What a target is.** A target (in the app, a **view target**) is a surface set of the project: an imported surface file, a set picked from the surroundings, or a set drawn on flat ground, the same sets test surfaces come from. In a config file it is an entry `{name, path}` of `view_targets`, with `path` a surface file (a relative path is read from the config's folder). The name is only a label for the results; it does not enter the analysis. Names must be different and each file needs at least one face. A set cannot be a test surface and a target of the same criterion, since its points would look at themselves.

**One kind per criterion.** A Views criterion has `view_regions` or `view_targets`, not both and not neither. The share of a target's surface and the solid angle of a distant feature cannot be added, so things of both kinds go in different criteria of a [chain](criteria.md), as things of different importance already do. The other settings of the view mode (the two rules, `protect_hidden_views`, `context_blocks_rays`, the kept volume) are the same for both kinds.

**The measure.** The view kept of a target is the share of its surface still seen. The faces are sampled at about one sample per voxel (`voxel_size`), each sample standing for an equal part of the surface and with the normal of its triangle. A test point holds a share of 1 when it sees every sample, and every square metre of the target counts the same from every test point: a far point that sees the whole target counts as much as a near one. With several targets in a criterion a larger target counts more in the total; the results also give each target by itself, and a target that must be protected on its own belongs in a criterion of its own. A target too small to receive a sample at that spacing gets one, at the centre of its largest triangle.

**Samples and the limit.** A criterion takes at most 20,000 samples. Above that the spacing grows until they fit (the count is first estimated from the area, so a large target at a fine spacing takes about the memory of 20,000 samples, not that of all the samples it would get), and the run raises `view_targets_coarsened` with the spacing wanted and the one used. Sight lines are then farther apart than one voxel next to the target, so the scores can show bands. A larger `voxel_size` or smaller targets avoid it. The run is not refused for this.

**The sight line ends 1 cm in front of the target.** A ray goes from each test point to each sample, kept when both faces turn toward each other: the test surface faces the sample, and the target face faces the test point. Each ray ends 1 cm in front of its sample, along the face normal, so the target's own face does not block it. The target's normals must therefore face the test points; a target whose faces point away counts nothing, and the run says so (`view_target_unseen`). Faces picked from the surroundings face the click, so outward. Inspect's check for surfaces that face into the context also runs on the sets used as targets. Each ray's end is also moved within its sample's share of the target (computed from the test point and the sample, so a rerun gives the same rays), so that neighboring test points aim at different spots and fill the gaps between samples.

**What blocks a sight line.**

- The terrain, unless `context_blocks_rays` is off for the whole run (then nothing but the targets blocks a sight line); also with `protect_hidden_views` on.
- The context, as for distant features: unless `protect_hidden_views` is on, or `context_blocks_rays` is off for the whole run. Each ray is tested only up to its own end, so a building behind the target does not block. The context test stops 2 cm short of the end (1 cm for the end offset, 1 cm for the moved start of the ray), so an obstacle within about 2 cm of the target is not counted.
- The criterion's own targets, always, also with `protect_hidden_views` on or `context_blocks_rays` off: a target hides its own back, and an imported target that is not in the context does too. A target blocks nothing in the other criteria of a chain.
- The voxels of the maximum volume score the ray as in every view run, up to the ray's own end: voxels behind the target are not scored and do not block.

The `starts_at_m` rule of the regions does not apply to a target, which is where it is. A target ray is traced to its own end, also when that is farther than `ray_length`, because cutting it short would count the target as seen past blockers the ray never reached. `ray_length` still applies to every other ray.

**A target takes no space.** It is a surface the sight lines end at, not a solid. It is not removed from the maximum volume and the skin rule does not read it as mass. A real object on the plot (a monument, a small building) belongs in the context, where it takes space as every context body does; picking the target from the context does that. When a target crosses the maximum volume the run warns (`view_target_in_max_volume`): the volume around it is not carved for it.

**carve_above and the sight lines.** Sight lines to a target usually run low, from the test points up or down to the target, while a distant horizon is level. With `carve_above` on (the default), a carved voxel takes everything above it in its column, so most of what the run removes is the mass above the sight lines. On the brownfield scene it is 81 to 91 % of the removed volume. For the large target below (the south and east skyline, 19,481 samples) under Whole view, the volume kept is 27.7 % with `carve_above` on and 86.5 % with it off, and the view kept is the same 100 %. Turning `carve_above` off keeps that mass, at the cost of passages under it: a building that hangs over a carved sight line. It stays on by default so that the result is a height field; turn it off in the criterion's carving settings when the mass above a sight line should stay.

**Thresholding** is as for distant features. Whole view keeps for every counted test point every sight line it had to every sample on an empty site. Share of the view keeps the least carving whose share of the target surface seen, summed over the test points, reaches the value asked. The height from which test points are counted, the slope limit (off by default), smoothing under the share rule, the kept volume and the chain rule work as before.

**Results and report.** The results are the view kept in all, per target, by height and along the curve of the rule, with "of the target surface" where distant features say "of the view". Preprocessing writes `view_measure.npz` with the samples (positions, normals, triangles, weights, the target of each) in place of the cells, and the skip mask of the rays the context and the targets blocked. Thresholding writes `view_cells_open.npz` with `kind` set to `"targets"`: per sample its position, normal, drawing square (`quads`), target (`target_of_sample`), the weight of its sight lines that an empty site leaves open (`open_empty`) and that the final mask leaves open (`open_now`), in model coordinates; the share still seen of a sample is `open_now / open_empty`. The report names the targets, their samples and spacing, the sight lines, and what the context and the terrain dropped and what the targets themselves dropped.

The issues of a target run are `view_targets_coarsened`, `view_target_in_max_volume`, `view_target_unseen` (no test point sees that target on an empty site) and `view_no_open_rays` (none sees any target).

**Run time and memory.** The brownfield scene (19,193 test points, 1 m voxels, an RTX 3060), against the Sea run of distant features, which took 13.8 s in all (261.8 million sub-rays):

| Target | Samples | Rays | Time, Whole view or Share | GPU memory over idle |
|---|---|---|---|---|
| One facade, 704 m² | 704 | 8 million | 3.6 s or 4.1 s | about 1.6 GB |
| A skyline of context faces, 19,478 m² | 19,481 | 158.5 million, in 19 parts | 16.0 s or 17.0 s | about 2.6 GB |

Rays are built and traced in parts of at most 20 million, so memory does not grow with the number of samples. In these runs the context dropped 71 % of the facade's ray weight and 61 % of the skyline's, and the targets blocked themselves in 12 rays of the skyline.

**In the app**, a Views criterion chooses its **View of**, distant features or view targets, and ticks its targets among the project's surface sets; see [A Views criterion](ui.md#a-views-criterion).

**Key parameters**: `view_targets`, `viewpoint`, `person_height_m`, `standing_max_slope_deg`, `view_from_height_m`, `view_kept`, `protect_hidden_views`

## radiative_cooling (experimental)

Weights sky patches by their radiative cooling potential, using the clear-sky emissivity formula of Berdahl and Martin (1984) with the coefficients of Li, Jiang and Coimbra (2017), and a Bliss angular attenuation factor. The aim is to keep access to the cold sky dome for passive nighttime cooling. The model uses one representative night-time dew point and reads no weather file. A dew point outside −20 to 30 °C is reported, the range Berdahl and Martin expect their formula to be useful in.

**Use case**: hot-arid climates where nighttime radiative cooling is a significant design strategy.

**Key parameters**: `dew_point_celsius`, `bliss_k`, `min_sky_elevation_deg` (optional: ignore sky patches below this elevation and renormalize the rest)

!!! warning
    This mode is experimental. The clear-sky assumption may not hold in humid or cloudy climates.

!!! note "Horizontal surface assumption"
    The current implementation assumes a **horizontal analysis surface** (flat roof). The angular view-factor weighting (cos&theta;/&pi;) is only valid for upward-facing surfaces. Applying these weights to tilted or vertical test surfaces will over-weight the zenith and under-weight low-altitude sky patches, producing inaccurate cooling envelopes.
