# Simulate

A carving protects sun, sky or solar energy on test surfaces. **Simulate** shows how much of it reaches each test point with the maximum volume, the carved envelope or the building massing standing on the plot, so you can see whether the carving did what it should, and how much the new building itself gets, on its own facades and roofs. It is a quick check while designing, inside the browser UI. It traces triangle meshes, not voxels, and it does not replace a check of the finished design with an external tool.

Simulate is a workspace beside the pipeline. It changes no criterion, no shared setting and no pipeline step, and it starts nothing by itself: a study runs only when you press **Run**. From the command line, `usc simulate <project folder>` runs the same studies ([CLI](api/cli.md)).

## Envelope and Simulate

The switch **Inputs | Envelope | Develop | Simulate | Outputs** in the header, next to the project name, changes the workspace. Simulate hides the left panel and gives the 3D view the whole window. Envelope shows the step you left, with its folds and scroll position. The Layers menu and the viewer tools are the same in every workspace. The context and the terrain are drawn in Simulate; the test surfaces of criteria and of other studies are not, only those of the selected study.

The **Sky dome** (in **Backdrop**, the view toolbar's last button, off at first) is the selected study's, not Envelope's: each of the 145 sky patches coloured by the value it carried in the study's last run, the solar energy of the period from that patch for Solar energy and Useful solar gains (kWh/m²), its weight of the overcast sky, the night sky cooling or the sky for the metrics of the sky. It changes with the study selected and is dimmed with it when the study is out of date. A sun hours study traces sun positions, not patches, so it has no dome; nor has a result run before the patch values were kept: the Layers menu then lists the Sky dome without a check box and says to run the study again.

## Studies

A study is a metric on **study surfaces** over a period. Simulate calls them study surfaces so they are not taken for the test surfaces of the criteria, which Envelope protects. The **Studies** panel floats over the top left of the 3D view and collapses to an icon. Each row has a colour swatch, the study's name (whole, on up to two lines; the whole on hover) and one line: what it simulates while its result is current (its geometry when it simulates it, its files, then the project's surfaces it samples, for example "the massing, facades.obj, the context"), otherwise **Out of date**, **Not run yet** or the reason it cannot run (for example **Add study surfaces**). Pressing a row selects the study for the view: **one study is on the view at a time**, with the geometry it accounts for, and its test surfaces are the ones coloured. When none is selected, the first study with a result is (or the first study), so a finished run shows its values without a press. The settings button of a row opens its popover.

**Add study** adds one of these, and opens its settings, where the metric is chosen:

- **Sun**: Sun hours, Solar energy or Useful solar gains. A new study starts from Sun hours. The metrics that need the weather file are greyed until the project has one; Sun hours needs only a location, the weather file's or one typed in Inputs.
- **Sky**: Sky view factor, Sky exposure, Overcast sky component or Cooling sky.
- **Views**, which opens **From test surfaces** and **From the new building** (see [View studies](#view-studies)).
- **Same as a criterion** opens the list of criteria. The study takes the metric of the criterion's mode (see the table below), its period, the mode settings the metric reads and a copy of its test surface files. No link to the criterion is kept; changing the criterion later does not change the study.

Three metrics measure what an Envelope criterion of another name carves for, and say so in the (i) of the study's metric: Useful solar gains ("Called Solar heating in Envelope"), Overcast sky component (Daylight) and Cooling sky (Night cooling); the service gives it as `criterion_label` of each metric.

The popover of a study holds:

| Control | Meaning |
|---|---|
| Name | The title of the popover; type over it to rename the study. A study is named from its metric and period, for example "Sun hours, 21 Dec" or "Useful solar gains, 15 Oct to 15 Apr". Typing a name keeps it from then on |
| Metric | One of the metrics of the study's kind (sun, sky or views). Changing it resets the settings to those of the new metric and keeps the values both metrics have |
| Study surfaces | One switch for each surface whose test points the study measures: each test surface file the project stores (the criteria's), the context, the ground, and the geometry built on the site (see below). Under them, **Built on the site**: what stands on the site, a list like the metric's (see [Geometry](#geometry)). A study does not take files of its own: add them in the Test surfaces box of the Site step. Switching a file off, or deleting the study, leaves the file in the project |
| View from | For view studies (see [Where the view is taken from](#where-the-view-is-taken-from)) |
| Distant features | For Distant features in view: a switch for each painted feature |
| Analysis period | The same control as in the Criteria step. Shown for the metrics that sum over a period |
| More settings | The test point spacing (below), and the few settings the metric reads: balance temperature, dead band and harm for useful solar gains; dew point and Bliss coefficient for the cooling sky; the time basis (standard, daylight saving or solar time) for sun hours |
| Duplicate study | Adds a copy of the study at the end of the list, named "*name* copy" (a copy of a copy, or a second copy, is "*name* copy 2", and so on): its metric, settings and files, not its results. With it the same metric can be run with the maximum volume in one study and the envelope in the other |
| Delete study | Removes the study and moves its results to the recycle bin. Its number is not used again |

While the popover is open it shows the study selected in the list, so selecting another study shows the settings of that one. Every change is saved at once. The studies are stored in `project.json` under `studies`, apart from the criteria. They cannot be changed while a carving run or a simulation is going.

Besides its files, a study can simulate surfaces of the project, each with a switch under **Study surfaces**: the geometry it accounts for, to see how much sun or sky the new building gets; the context and the ground, for example to count the sun hours on the neighbors' facades or on the ground. A study needs at least one surface to simulate:

- **The geometry** it accounts for (named by it: Max volume, Envelope or Massing; greyed for Nothing): the faces of its mesh, without those facing down (its bottom, which stands on the ground, and the soffits of overhangs), without the parts of faces that another part covers, and with a point on the line between two floors counted once: the massing is one closed block per floor, so the top of each floor under the next is left out while an uncovered terrace is kept; a maximum volume joined from several bodies loses the faces where they touch. The envelope and the massing lose the faces that stand further past the maximum volume than a voxel's diagonal (the voxel size times √3), measured as the shortest distance to the maximum volume: a voxel envelope stands up to that far outside it, also beside a face of the maximum volume that is not square to the voxel grid, and those faces are kept. A result whose faces were sampled by the earlier rule, a voxel along each point's normal, is out of date and runs again. The envelope is sampled as it was built: a voxel envelope has a flat piece on every step, and the pieces smaller than the spacing give no point. A smoothed envelope, whose triangles are mostly smaller than the spacing, is sampled triangle by triangle instead, about one point per spacing squared of area (placed by a fixed seed, so a run again gives the same points). The setting is `sample_geometry`.
- **Context**: the faces of the context files, without those facing down (the bottoms, which stand on the ground). Each closed body is turned to face out first, so its facades and roofs face away from it. The switch is greyed until the project has surroundings files.
- **Ground**: the ground around the site, within the circle of the compass ring that the view draws. The circle's centre is the middle of the plan of the maximum volume and the project's test surface files together, and its radius is 0.75 times their longer side, at least their height. For a 30 m by 50 m maximum volume 20 m high, with no test surface beyond it, the radius is 37.5 m. The ring and the ground move together when a test surface file reaches further out. What the ground is depends on the project, and the switch's tooltip says which of the two it is:
  - **with a terrain file**, the top surface of the terrain. The points lie on a square grid in plan, one spacing apart, dropped onto the terrain, so a part with small triangles counts no more than a part with large ones, and the part of the file beyond the circle does not change the figures. Each point has the slope of its triangle. Where the terrain ends inside the circle there are no points, and a terrain that does not reach the circle at all is refused;
  - **without one**, a flat disc at the lowest point of the maximum volume.

The context is sampled face by face (each flat piece of it on its own), and the flat disc as one panel. The setting is `surfaces_from` of the study (`context`, `ground`); choosing or dropping one makes the result out of date, and so does adding, changing or removing the terrain. A study that names the context while the project has no such file cannot run (**Add context**). The project report says whether a study measured "Terrain around the site" or "Flat ground".

The surroundings still block while they are sampled. A test point on one of their faces starts its rays a centimetre off the face, along the face's normal (the origin offset every test point has), so the face it stands on does not block it, while the rest of its body and the other bodies do. That needs closed bodies, which face out once turned. An open body (a facade without a roof, say) or one whose faces point into it after the turn reads as shaded by itself on the faces that point the wrong way: a point on such a face looks into its own body. The ground under the bodies sees nothing and gets 0, and those points are excluded from the result card's figures (see [the result card](#the-legend-the-colour-range-and-the-result-card)). The faces of the study's own geometry are traced the same way: a point on its facade does not read its own building as shading it, while the rest of the building does.

## Metrics

Each carving mode has a metric of the same quantity, which **Same as a criterion** takes.

| Metric | Unit | Carving mode it matches | Weather file |
|---|---|---|---|
| Sun hours | h | Sun hours | needed, or a typed location |
| Solar energy | kWh/m² | Solar energy | needed |
| Useful solar gains | kWh/m² | Solar heating | needed |
| Overcast sky component | % | Daylight | not needed |
| Cooling sky | % | Night cooling | not needed |
| Sky view factor | % | Angle rule | not needed |
| Sky exposure | % | none | not needed |

- **Sun hours**: hours of direct sun in the period. Each hour counts the sun position of that hour, and a position counts 1 h when it is above 5° altitude and in front of the test surface (no cosine of incidence). The 5° is the same for every study: **Same as a criterion** does not copy the minimum altitude of a time-based criterion, so a study counts the sun above 5° whatever the criterion's minimum altitude. The time basis says which clock the hours are read in; it is a setting of sun hours only. A new study starts at 21 December, 10 to 14 h. **Quick calculation** (a switch under the analysis period, off at first; the setting `quick`) counts the sun on every n-th day only, n chosen so that the period gives at most about 240 sun positions, each kept day counting for the days it stands for: 1 October to 30 April then takes every 22nd day. A run of a study whose test points are kept (below) then takes about a second on 1.5 million points; the result card says "Quick count: the sun on every 22nd day". Off, every hour of every day counts.
- **Solar energy** and **Useful solar gains**: direct and diffuse energy that reaches the surface in the period, from the weather file's Perez sky and the cosine of incidence. Useful solar gains count only the hours that need heating (the gains that heat the building; it was called useful solar energy before), with the balance temperature, dead band and weights of Solar heating. Ground reflection is left out. A new study starts with the whole year (solar energy) or 15 October to 15 April, 7 to 19 h (useful solar gains).
- **Overcast sky component**: light from a CIE overcast sky. On a vertical facade this is the vertical sky component, at most 39.6 % by the formula, and 39.5 to 40.2 % with the 145 sky patches of the program, depending on the direction of the wall.
- **Cooling sky**: the long-wave cooling potential toward the clear night sky that the surface sees, from the dew point and the Bliss coefficient.
- **Sky view factor**: the cosine-weighted share of the view taken by the sky. An unobstructed horizontal surface has 100 %, an unobstructed wall 50 %.
- **Sky exposure**: the share of the sky dome that the surface sees, each direction with the same weight (Sky Exposure in Ladybug's View Percent). An unobstructed wall has 50 %.

Overcast sky component, Cooling sky and Sky view factor are a percentage of what an unobstructed horizontal surface receives. Study names, units and the per-study defaults are listed by `GET /projects/{name}/studies`.

## View studies

A view study measures how much of the view from a surface nothing blocks. There are two kinds, chosen in **Add study** and fixed afterwards:

| | Views from test surfaces | Views from the new building |
|---|---|---|
| Measured on | The test surface files, the context, and the ground | The facades and roofs of what is built on the site |
| Built on the site | Nothing, Maximum volume, Base volume, Envelope or Massing | The same without Nothing. A new study takes the envelope once it is built, the maximum volume before |
| Result | The view in each case, and how much of it is lost | The view of the building, and of its faces by compass point |

The metrics are percentages, need no weather file and have no analysis period. There are two, **Open view** and **Distant features in view**. Open view has a **Range**, each a view type of Ladybug's View Percent component, whose name the (i) of the metric gives:

| Metric | Ladybug | 100 % is |
|---|---|---|
| Open view, 30° above and below the horizon (the default) | Horizontal 30-Degree Offset | The full circle, from 30° below to 30° above the horizon |
| Open view, horizontal | Horizontal Radial | The full circle at eye level |
| Open view, all directions | Spherical | The whole sphere |
| Distant features in view | none | All of the chosen features |

Ladybug's two other types, Sky Exposure and Sky View, are the metrics Sky exposure and Sky view factor of a sky study.

### Where the view is taken from

**View from** has two choices. A new study has neither, and does not run until one is picked.

| | Standing person | Facade or window |
|---|---|---|
| The view is taken from | **Person height** above the surface, 1.5 m at first | The surface itself |
| Directions | All around | Only those in front of the surface |
| Highest open view, with nothing in the way | 100 % | 50 % for a facade, as half of the directions are behind the surface. Ladybug also counts those by default |
| Suits | Surfaces up to 20° from level: ground, streets, terraces, flat roofs | Surfaces steeper than 20° |

A run calculates both, so changing **View from** in the study's settings changes the view, the figures and the legend at once, without another run. **Person height** and the 20° (**Slope limit**) are in Project settings, under **View settings**, and are the same for every view study and Views criterion. The (i) of **View from** gives their values. A change puts the view studies out of date.

**Surfaces that do not suit the choice.** Before the run the popover says about how much of the area does not suit it (read from the surfaces, with the ground under buildings still in; from the result once there is a current one), for example "About 35 % of this area is steeper than 20°, so it does not suit a standing person. It is left out." Those surfaces are drawn in gray and are in none of the figures. **Include steep surfaces** (or **Include flat surfaces**, for a facade or window) adds them to the figures; the warning stays. When no surface suits the choice the study still runs, with a warning that none is counted; its result has no figures until the other choice is picked or they are included.

**Sloped surfaces for a standing person.** The eyes are above the point, and the view passes over the terrain or the building the surface belongs to. A sloped test surface that lies on neither, for example one imported without its terrain, blocks nothing itself, so the view passes through the slope and the values are too high. The result card and the project report warn of it with the share of the counted area, from 1 % up; it looks 0.5 m below the surface, on slopes of more than 1°.

**Calculation settings**, a table of the project report, lists the rules with the values used:

- the person height, or the 1 cm the view starts in front of a facade, and the slope limit;
- the number of directions checked;
- the distance between the points (about, on slanted faces), each of which counts the same in the averages;
- ground under a building or a neighbor is left out. A surface counts as ground up to about 45.6° from level; one within 0.2 m of a neighbor's roof stands on that roof and stays;
- faces of buildings and context that face down, within about 26° of straight down, are not measured;
- a point a little inside the new building counts as on its surface: up to 5 cm for the maximum volume and the base volume, and more for the envelope and the massing, whose faces follow the voxels;
- without a terrain, directions below the horizon count as open;
- distant features are divided into cells of 0.5° by 0.25°, larger up to 2° by 1° when there are many, with at least 4 lines of sight in each;
- obstacles farther than the ray length are not checked.

### What is measured

**What blocks** is the context, the terrain and what is built on the site. The roof or terrain a person stands on blocks the view down too, so a standing person in the middle of a large open roof has a little over 50 % in the 30° band. Without a terrain nothing stops the directions below the horizon, and they count as open; the project report's Calculation settings say so for the metrics that look there. Distant features ticked **Blocks sun and sky** do not block the views.

**Distant features in view** looks for the features of the project that are switched on under **Distant features** in the popover, at the start all with painted squares. The value is the visible part of the chosen features, by solid angle, and the selected study shows them on the band in the 3D view, with the other features fainter. The metric is greyed until a feature is painted. From a facade or window, a surface that faces none of the chosen features has no value: it is drawn in grey and is in none of the figures, and the project report says how much of the surface that is.

**The cases** of a study from test surfaces, all of them in the project report, are the site **without neighbors** (only the terrain blocks), the **empty site** (the context too), the **maximum volume**, and what is built on the site. The case without neighbors is left out when the project has no context and when the study measures the context. It is also left out for a standing person when some of the surfaces are roofs of neighbors, for example from a test surface file: without its neighbor such a roof would stand on nothing. **Reduction** is the share of the view taken away: for the empty site compared with the site without neighbors, for the other cases compared with the empty site. The result card leaves out the case without neighbors, which no proposal can change, and gives how the loss is spread as for the other studies ([The result card](#the-legend-the-colour-range-and-the-result-card)). With two or more distant features, **By distant feature** gives the mean of each. Ground under the building or inside a neighbor is left out of the figures; inside a neighbor it is drawn in grey.

A study from the new building traces only its own geometry, so it has no loss, no **Compared with empty site (%)** and no comparison with the maximum volume. To compare the envelope with the maximum volume, duplicate the study and change **Built on the site**.

View studies have no sky dome. A Views criterion that looks at distant features makes a study of Distant features in view from its test surfaces with **Same as a criterion**, and takes its **View from**; one that looks at targets makes a Sky view factor study.

## What Simulate fixes

These choices are not settings:

- **Sky**: Tregenza's 145 patches. Each patch is traced with jittered sub-rays, as the carving traces them, at the project's rays per patch (the value of the first criterion that is on, 4 when the project has no criterion). One ray per patch would leave gaps of about 12° between the rays and show banding.
- **Sun**: one position per hour.
- **Test points**: sampled on the study's surfaces at its **spacing** (More settings). Until you type one, a study follows the carving's spacing (the grid step of the shared settings, else half the voxel size), and the field shows that value with "Same as in Envelope"; a typed spacing is kept with the study (`sample_spacing`), and **Use the spacing of Envelope** takes it back. A study keeps its test points between runs while what they are sampled from is the same (its files, the project's surfaces it samples and their files, the ground disc, the geometry whose faces it samples, the spacing): a new metric, period or setting then traces at once, without sampling again (on 1.5 million points, a sun hours run of one day went from 7.5 s to 0.6 s). The app then reads only the new values: it sends the points key of the patches it holds (`GET /projects/{name}/studies/{study_id}/values?points_key=...`), and the service leaves the patches out while the points are the same (11.7 MB in place of 82.2 MB on the same points). The app keeps the patches of the three studies read last, and lets them go when Simulate closes. A study with more than 5 million test points is refused, and the message gives the spacing that fits; **Test point limit per study** in Project settings, under **More detail settings**, raises the limit to 10 million at most (`max_study_points`). The limit is there for the time and the memory: with 4.3 million points a study of useful solar gains took 26 s and 2.9 GB of memory (RTX 3060), and each million more adds about 0.5 GB. The page draws every point: 4.8 million took about 1 GB in the browser and the view turned at 29 frames a second. A change of the limit leaves the results current, and a study it refused can run again. The context and a large ground disc can reach that quickly: a disc of 100 m radius at 0.5 m is about 126,000 points.
- **Blocking**: the context and the terrain of the project always block, with the geometry the study accounts for.
- **North and ray length** come from the shared settings.

## Geometry

A study accounts for one geometry, chosen under **Built on the site** in its settings (the setting `geometry`): it stands on the site and blocks while the study's points are traced, with the context and the terrain. A study on the envelope, the massing or the base volume traces the maximum volume as well, on the same points, so its result card can say what the full block would leave them (below); the view and the colours stay those of the study's geometry.

| Built on the site | What blocks |
|---|---|
| **Nothing** | Only the context and the terrain: the empty site. The view draws the maximum volume as a ghost, so the site still reads |
| **Maximum volume** | The maximum volume mesh as you added it (not its voxels). A new study accounts for it |
| **Envelope** | The envelope mesh that **Build envelope** wrote, clipped by the maximum volume |
| **Massing** | The building massing mesh, clipped by the maximum volume. With a [transfer between sites](massing.md#transfer-between-sites) the floors received are part of it, and the view draws them in orange |

**Envelope** and **Massing** are greyed until Envelope and Develop have built them, with the reason on hover ("Build the envelope first, in Envelope"); a study that accounts for one that is gone says so on its row and does not run. With several criteria the envelope is the result of the whole chain. Envelope may show the geometry out of date; Simulate still traces the mesh on disk. To compare two geometries, make two studies (**Duplicate study**) and select one, then the other.

## Run

**Run** runs the studies that need it: those not run yet and those out of date. A study whose result is up to date is not computed again, and with nothing to run the button waits ("Every study is up to date"). With several studies the button reads **Run all** with the number it runs, for example "Run all (2)". While more than one study needs a run and the selected one is among them, **Run selected** beside it runs the selected study alone and leaves the others as they are. Each study traces its points twice: with the geometry it accounts for, and with nothing built (the values on an empty site, see below). A study that cannot run says why on its row (nothing to simulate, no surroundings or terrain file for a study that samples them, no maximum volume, its envelope or massing not built, no weather file for a metric that needs one (no location for Sun hours), a setting the engine refuses). One that the engine refuses, for example for too many test points, keeps its message until its inputs change, and the other studies still run. A study whose surfaces give no test point (a surface that is not one flat face is skipped) but whose geometry's faces do runs on the geometry's points, and its warning says so; a study with no test point at all is refused.

There is one job at a time. While a carving run is going, Run shows "A carving run is in progress" and waits; while a simulation is going, Envelope's run buttons say so. Nothing is queued. The progress shows under Run with a Cancel button.

## The legend, the colour range and the result card

The legend along the bottom of the view, centred, or just right of the studies panel and a study's open settings when they reach under it, shows the scale the values are coloured by, with a switch between two:

- **Value** in the study's unit (for example kWh/m²), the default: each point coloured by its value.
- **Compared with empty site (%)**: each point coloured by its share of its **value on an empty site**, its value with nothing built on the plot (no maximum volume, envelope or massing). The surroundings and the terrain still block, so the value on an empty site is not a value without any context: it is the most each point can receive in the city as it is. The scale runs from 0 to 100 %, the same for every geometry, so studies on Max volume, Envelope and Massing compare directly. For a point on the faces of the study's own geometry, the value on an empty site is its value with that geometry taken away, so the share is what the building's own shape costs it. A point that gets nothing on an empty site (a facade that sees no sun in the period, say) loses nothing, so it counts as 100 %.

A study's values spread mostly with the way each surface faces: on a Solar energy study of the brownfield example's scene the roofs reach about 1,550 kWh/m² while the facades lie between 200 and 800. By value, move the high end down to the facades' range to see their differences (below); by share, every point is measured against its own value on an empty site, and the maximum volume keeps 78 % of it there and the envelope 99 %.

**The colour range.** Two marks on the legend set the low and the high end of the colours. The palette runs between them, and a value beyond an end takes that end's colour, so the colours can spread over the values that matter (the facades between 200 and 800 kWh/m², say, rather than 0 to the roofs' 1,550). Drag a mark, or press on the bar to move the nearer one; or focus a mark and use the arrow keys (1 % of the bar), Page Up and Page Down (10 %) and Home and End; Delete puts it back to its default. The ends cannot pass each other. By value the low end is the study's **target** and the high end its upper end, both saved with the study (by default 0 and the 99th percentile of the values shown, so a few high values, a roof turned to the sun, do not leave the rest in the middle of the palette; the bar still runs to the highest value); the column **At target** of the result card gives the share of points at or above the low end. By share the ends are percentages, 0 and 100 by default, kept for each study while the app is open.

**The palettes** are fixed: Magma by value, Viridis by share. Both are matplotlib's perceptually even palettes, from dark to light without a grey middle (Viridis is the one most readable with the common colour vision deficiencies), so the two colourings do not look alike. The values of [view studies](#view-studies) have a palette of their own, from dark navy for a blocked view to light sky blue for an open one, also in even steps of lightness; by share they are in Viridis like the others. The report uses the same palettes.

The **result card** in the bottom right corner is for the selected study. It answers three questions: how much the surfaces get, how much the building takes from them, and where. A table has one row for each case, on the same points: the **Empty site**, the **Maximum volume** and, for a study on the envelope, the massing or the base volume, that geometry. The first two need no run of their own, so one study shows what the carving gives back to the surroundings. The columns are:

- **Mean**, with the unit,
- **Reduction**: the decrease of the mean compared with the empty site, also in the column's (i),
- **At target**, with a target (the low end by value): the share of points at or above it.

**How the loss is spread.** A mean hides who pays: a reduction of 12 % can be a little for everyone or a lot for a few. Under the table, for example under **Massing compared with the empty site**, a bar divides the points by what each one loses:

- **loses over 20 %**: a loss large enough to be noticed. The limit is the one BRE BR 209 uses for daylight and sunlight, a value under 0.8 times its former value. It is the same for every metric, and it is a guide, not a check of compliance,
- **loses less**: from 1 to 20 %,
- **unaffected**: less than 1 %,
- **already at 0**: points with nothing to lose, which get nothing on the empty site either.

**Show where it loses over 20 %** under the bar keeps the colour on the points of the bar's first part and draws all others grey, so the view shows the points the bar counts. Their colours still mean what the legend says, by value or by **Compared with empty site (%)**. Press it again for all the colours. A study where no point loses that much has no such button.

Ground under buildings is excluded from these figures and from those of the project report, because it receives no sun or sky in any case: the ground that the study's building stands on, and the ground inside the neighbors (the context), when the context is closed. This applies to any study surface that faces up (the ground, a surface drawn on the ground) and lies inside a building's volume; ground under an overhang is included. The same points are left out of every case the study compares, so a study on the envelope still counts the open ground that the maximum volume would cover. The view colours all the points.

A study that simulates the faces of its geometry has a table of its own for them, **The massing** (or The envelope, The maximum volume): the mean, and the share at the target, of all faces, of the roofs (faces whose normal points up by more than about 45 degrees) and of the facades facing north, east, south and west (in 90 degree sectors centred on each, from the project's north). What the building's own shape costs these faces is in the project report. The button at the top right of the card minimises it to its title, so it covers less of the view.

## Out of date

A result is **out of date** when any of these changed since it was computed: the study's settings (including its metric, its period, the geometry it accounts for, what it simulates and its spacing), its study surface files, the weather file, the context, the terrain, the maximum volume, or the envelope or massing mesh it accounts for (a study on the maximum volume stays current when the envelope is rebuilt). The surface tolerance of the envelope and massing, which follows the voxel size they were built with, counts too. So do the shared settings a study reads: the site's location (latitude, longitude and time zone, typed or the weather file's), the distant features ticked **Blocks sun and sky**, north, the ray length, the test point spacing of the carving for a study that follows it (the voxel size and the grid step) and the rays per patch of the first criterion that is on. A study of sun or sky with a context that ran before the ground under the neighbors was excluded is out of date until it runs again, and so is a study with a building that ran before the ground under it was excluded. A study that samples the ground goes out of date when the compass ring moves (a test surface file reaching further out). Turning a criterion on or off in Envelope can therefore make every study out of date. The result stays on the view in grey, with the **Out of date** stamp at the top of the view, and the row says "Out of date". Nothing reruns by itself: press **Run**. Moving the project folder does not make a result out of date. Changing the target does not either. Files are compared by what they hold, so a change undone (a drawn block, then Undo) or a file added and removed again leaves the result current; a result computed before this release is compared by each file's size and time until it runs again. A file saved over an input file in the project folder counts as a change once the app has found it (see [Replacing a file in the project folder](ui.md#replacing-a-file-in-the-project-folder)).

## Where the results are kept

Each study's results are in `<project>/simulate/<study number>/`:

| File | Content |
|---|---|
| `check_points.npz` | The test points, their normals, the corners of the square patch each draws, the frame the coordinates are relative to, and `geometry_point_count`: how many of the points, the last ones, are on the faces of the study's geometry |
| `check_values.npz` | One value per point for `open` (nothing built) and for the geometry the study accounts for (`max_volume`, `envelope` or `massing`; none for Nothing), and `covered_points`, true for each point on ground under the study's building (none for Nothing) |
| `check_sky.json` | The value of each of the 145 sky patches for the study's metric, drawn as the study's sky dome; none for sun hours |
| `check_summary.json` | The metric, unit, settings, the geometry, the point counts and the spacing, for each column its mesh, triangle count, surface tolerance and statistics (over all the points, the ground under the building too; a view study leaves out the points without a figure), and what the result was computed from (with the ground disc when the ground is sampled). It is written last, so a folder without it has no result |
| `check_summary.json` of a view study | Also `view_from`, `statistics` under `surface` and `standing`, `method` (the rules and tolerances used), `steep_point_count`, `unsupported_slope_count`, the mean of each distant feature on the empty site and with the study's geometry, whether surfaces facing up are roofs of neighbors (`on_neighbors`), and whether directions below the horizon count as open; `check_values.npz` then also has the values of a standing person (each column with the prefix `standing_`), `steep_points`, the column `without_context` and `left_out_points` (1 for ground inside a neighbor, 2 for a surface that faces none of the chosen features) |
| `refusal.json` | Only for a study the engine refused: the message and the inputs it was refused with |
| `inputs_by_content.json` | Written by the service after a run: the content digest of each file the result was computed from, with what the summary records, so a file written again with the same bytes leaves the result current |

Reopening the project shows the last results. The studies also use `inputs/joined/study_surfaces_<number>.ply`, the joined test surface file of a study, beside the criteria's.

The service routes are under `/projects/{name}/studies` (with `POST /projects/{name}/studies/{id}/duplicate` for Duplicate study) and `POST /projects/{name}/simulate` (with `?study_id=` for one study; 422 when no study is left to run); the engine request is `check`, which takes the ground disc as `ground_disc` (see [Engine requests](api/engine-requests.md#commands)).

## The sun tool

The **Sun** button in the view's toolbar (beside Frame all, the top view and the ground aid), in every mode alike, opens the sun tool: the site with the sun as architects study it on a sun path diagram and with shadow drawings. Its panel opens under the toolbar; the button again, or the panel's close button, takes everything of the sun away. It stays open when you change workspace. It needs the project's location (typed in Inputs, or the weather file's), which gives the sun's course; without one it says so. North is the project's, as in the carving.

- The **sun path** is drawn while the tool is open, on the hemisphere around the scene: the sun's arcs on the March equinox (the September one lies within a fraction of a degree of it) and the two solstices (dashed), a line for each whole hour showing where the sun stands at that hour through the year (labelled at its highest point), the day's arc (bold) and, at a moment, the sun.
- A switch chooses **Sun path only** or **Sun path and shadows**.
- A moment: a day on a year strip (with 21 Mar, 21 Jun, 21 Sep and 21 Dec as presets) and a time on a day strip, each with one handle, as the criteria panel's strips are drawn (drag the handle or press on the strip; the arrow keys move a day or 5 minutes, Page Up and Page Down a month or an hour). The panel says how high the sun stands and its bearing from north, or that it is below the horizon.
- **Clock**, at the end: the times are read as the site's **local standard time**, **local solar time** (noon when the sun crosses the meridian) or **local daylight saving time** (an hour ahead of standard time on every date, as the engine reads it).

With **Sun path and shadows** the scene is lit by the sun at that moment: the maximum volume, the envelope, the massing, the surroundings and the terrain cast shadows on each other, and on the ground where there is no terrain. The sky light is lowered meanwhile, so the shade reads. The hours of sun over a period are a **Sun hours** study (its **Quick calculation** gives them in about a second); the view's earlier count of hours in shade is gone.

The **Show** switch beside the studies panel's title hides the selected study from the view (its colours, legend and result card) and shows it again, for a clear view of the shadows.

The tool reads two routes: `GET /projects/{name}/sun-chart?date=MM-DD&time_basis=` (the arcs of the March equinox, the solstices and `date`, every 5 minutes, and an hour line for each whole hour, a point a week) and `GET /projects/{name}/sun-positions?from=MM-DD&to=MM-DD&start=&end=&step=&time_basis=` (the sun above the horizon every `step` minutes from minute `start` to `end` of each day from `from` to `to`, over the new year when `to` comes first and over midnight when `end` comes before `start`, with its altitude and azimuth; on every n-th day, `day_step`, when that would be more than 240 positions). `time_basis` is `standard` (the default), `solar` or `daylight_saving`. Both answer 404 without a weather file.

## Not there yet

These belong to a later milestone:

- studies on other designs (meshes added for Simulate only),
- snapshots of results,
- CSV export of the values,
- side-by-side views with linked cameras,
- a command-line command for the check.
