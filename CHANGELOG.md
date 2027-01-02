# Changelog

All notable changes to Urban Solar Carver are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Results and projects say what made them.** The manifest of each stage and the summary of each Simulate study record the version of Urban Solar Carver (`usc_version`), and a project file has a format number (`format_version`). A project saved by a newer version that changed the format is listed, and opening it says that a newer version is needed, instead of failing or losing what this one does not know.
- **Command line: `usc simulate`.** Runs the Simulate studies of a project folder without opening the app and prints the figures of each result card. Studies whose result is up to date are not run again; `--study` picks some by name or number. The results are the app's own, and it shows them when the project is opened.
- **Command line: the performance each criterion keeps.** `usc run` and `usc thresholding` print it as a share of the empty site beside the share required, one line per criterion, and say when it is already reached, so nothing had to be carved.
- **Start screen: projects and examples as tiles with a picture.** The three lists are now two groups of tiles, your projects and the examples, and **New project** is a button that asks for a name. The app makes the pictures by itself: a moment after a project is open, or after its model or results change, it draws the massing, else the envelope, else the sites with their surroundings, in the light of a morning sun with its shadows. The picture is one small file in the project's folder and does not count as a change. The five newest projects show first, the newest one large. **Change folder** is there however USC was started, `--projects-folder` included; the new folder is in use at once, and a window asks whether to move your projects along (`POST /api/projects-folder/move-projects`): one whose name is taken in the new folder stays, and nothing is overwritten. The folder window starts in your user folder. An example's tile names its criteria and says when a weather file is needed; its description is behind the (i). In the service, `GET /api/examples` gives `modes` in place of `mode`, with `needs_weather_file` and `picture`.
- **Project report: a view of your choice for its pictures.** The Report card of Outputs has **Use current view**: every 3D picture of the report is then taken from the view on screen, for a project whose important side does not face the standard view. The view is kept with the project until **Reset**. The Hillside houses above a bay example comes with one from the bay, as its houses face north.
- **Simulate: how the loss is spread.** Under the figures of a study a bar divides the points by what they lose compared with the empty site: over 20 %, less, unaffected, and those with nothing to lose. **Show where it loses over 20 %** keeps the colour on those points and draws the others grey. The project report has the share that loses over 20 % for each case.
- **Performance to keep: one setting for Daylight, Solar energy, Solar heating and Night cooling.** The setting is what must still reach the test surfaces, as a share of what an empty site gives them, and the volume is the result: the carving removes the least that keeps the share, slope limit included. It is typed in %, or moved as the handle **Selected** on a chart of performance against volume, with a preview of both figures. A new criterion starts at 70 %; where the least carving already gives the share, no score is cut and the step says "already reached". The share reached is at most 0.1 point below the one asked, except where no cut reaches it, which the run reports. The search for the cutoff narrows from both sides, reading at the scores of the voxels between two candidates, until the share is at most 0.2 point above the one asked, with six readings at most; on a small volume close to its test surfaces it can stay further above. The score histogram of these modes is under **Details**, with the cutoff as a mark. In a config file `performance_kept` (above 0, at most 1, default 0.7), also as a threshold method and in the Grasshopper threshold component; it needs `performance_readout`. A numeric `threshold` works as before. On District of many buildings (RTX 3060) thresholding takes 9.5 s for a first carving at 90 % and 2.6 s when only the share changes, against 0.93 s at a cutoff without the measure.
- **Performance and volume of a carving.** After a carving of a Daylight, Solar energy, Solar heating or Night cooling criterion the results give what reaches the test surfaces as a share of an empty site's, asked and reached, and the volume left, with the part the slope limit took. The (i) of Performance says why the share before carving, the one required and the one reached differ. The card, the run report and the project report show the performance where they showed shading removed. Setting `performance_readout`. A criterion of these modes analysed with an earlier version is shown as out of date until its analysis runs again.
- **Project report: the chain of criteria as a process.** Under **Volume removed by each criterion** a drawing leads the maximum volume down through the criteria to the envelope. Before each criterion it gives what is set for it: its carving rule, its test surfaces and its period or setting. After it, the volume kept, that volume's share of the maximum volume, and the performance reached or the view kept. The table and the bars under it are as before, and the drawing is a picture in the Word file.
- **Angle rule: the plane as a height-to-width ratio.** Under Plane angle, **As height to width** takes how many meters the building may rise for each meter of distance (1.5 for 1.5 times the street's width) and turns it into the angle, shown beside the field ("1.5 : 1 = 56.31°"); it works with one value and with one per direction. The engine and the config file still take the angle only.
- **Find a city and Pick on map in Location.** Inputs' Location (and the setup of a new project) can now be filled from a city or from a point on a world map, with no network and no geocoding service. **Find a city** lists the cities whose name starts with or contains what is typed, from about 7,100 that come with the app, and a picked city gives its latitude, longitude and standard time zone. **Pick on map** opens a window with the outlines of the countries, to zoom, drag and click; the placed point gives the latitude and longitude to two decimals and the time zone of the nearest listed city within 100 km, or of the longitude, with a note to check it. A typed location within 25 km of a listed city is named after it, "Athens, Greece · 37.98° N, 23.73° E". The data is from Natural Earth (public domain), written by `tools/write_location_data.py`.
- **Histogram: the voxels the slope limit removed have their own colour.** A bar of the Voxel scores histogram could be partly "Removed" left of the cutoff, which looked like an error: those voxels were removed by the slope limit, which does not read scores. They are now drawn in a third colour, with **Removed by the slope limit** in the key and their count in a bar's readout, and the other removed voxels are labelled **Removed by the cutoff**. A carving whose slope limit removed nothing, and a cutoff not run yet, show two colours as before.
- **Moving a whole outline.** The outline editor (sites, context blocks, and test surfaces drawn on the ground) has a square handle in the middle of the outline: dragged, it moves the outline and its holes in plan, at their elevations. The move is checked and saved like any other change, and Undo takes it back.
- **Test surfaces: a button for each action of a set.** A row of the Test surfaces box now shows Rename and, for a picked set, Edit picks, or for a drawn set Edit outline, as symbol buttons with tooltips in place of the ⋯ menu.
- **Simulate: the limit on the test points of a study is a setting, 5 million in place of 2 million.** Project settings has **Test point limit per study** under More detail settings (`max_study_points`, at most 10 million). A study above it is refused with the spacing that fits, as before; raising the limit lets it run and leaves the other results current.
- **Develop: the figures have a step of their own, Floor area.** Massing now holds only how the massing is built: the floor heights, the grid module, the overhang, Keep and the transfer, all in view without a fold. **Floor area**, after it, has the FAR meter, the tables, Vertical vs spread and the storeys; closed, it gives the total. A build leaves the open step open, so a setting can be changed and built again. A site that the rules leave without floors is named on the step in red, closed or open.
- **Develop: whom the rules apply to is asked in two steps.** With two or more drawn sites, **Set the rules for** chooses **All sites** (one FAR, coverage and height limit) or **Per site** (a table, a row per site). With one set, **Apply the rules to** chooses **The sites as a whole**, as one plot, or **Each site on its own**, each trimmed on its own area. This replaces **All sites together | Each site** and the row **All sites** at the top of the table, which was easy to overlook. Projects keep their settings and give the same massing.
- **Test surfaces: Pick works on the maximum volume too.** With a context and a maximum volume, **Context | Maximum volume** in the picking bar chooses which one a click picks on. Walls picked on the sites are the facades of the new buildings, so a criterion can protect them from each other without a drawn file. A wall or top picked on a drawn site follows the site when it is moved, reshaped or given another height; sets picked on files are built again when the files change (`on` of a pick in `project.json`).
- **Simulate: a study of the massing counts the floors received by a transfer between sites.** It traced the form alone, so those floors cast no shade and the results read too high. Massing writes both in one mesh (`standing.obj`, `standing_mesh_path` in the manifest), and Simulate, the Sun tool and the project report draw them. A massing with a transfer built before is out of date and has to be built once more.
- **Simulate: no warning about the walls between touching buildings.** A study on the faces of the massing, or on the context, reported the wall two touching buildings share as a "degenerate" surface that was skipped and is not protected. Such a wall gets no sun or sky and is now left out without a message. The test points and the results are the same.
- **Simulate: a study on the faces of what stands on the site counts each test point once.** The walls of two floors both gave the points on the line between them when the floor height is a whole number of spacings, so those heights counted twice in the figures. On two examples 7 and 9 % of the points were repeats and the means read 1 to 3 % low. Studies on test surfaces, the context and the ground are not affected, nor is any carving. Results from before are marked out of date.
- **Example: Hillside houses above a bay.** Four drawn sites on the shore of a bay, below a steep slope with 22 houses that look over them. Views keeps 66 % of the houses' view of the water, a distant feature below the horizon, and Sun hours keeps their midday sun on 21 June: 43 % of a 30 m maximum volume is left, and Develop places 4,692 m² in it, with no floor area ratio set. Six studies compare the houses' view, sun and daylight before and after. It is the first example with several sites on real terrain and the first in the southern hemisphere. It needs no weather file. Buildings and terrain by Wellington City Council and Toitū Te Whenua Land Information New Zealand, CC BY 4.0, processed. The packaged examples now take 2.63 MB.
- **Example: Infill between apartment buildings**, in place of New building among neighbors (its model stays in `examples/test_inputs/new_building`). An empty plot between two apartment buildings whose neighbors are drawn with their windows, balconies and rooftop PV panels: 438 windows and balcony doors and 218 panels are test surfaces of their own, and 233 balconies are context that shades the windows. Daylight and Solar heating keep 95 % for the windows and Solar energy 99.5 % for the panels, with voxels of 0.5 m. It comes with a weather file ([how it is set up](docs/criteria.md#example-infill-between-apartment-buildings)).
- **Example: Brownfield regeneration with development transfer**, in place of District of many buildings (its model stays in `examples/test_inputs/multiple_buildings`). Four sites beside an old industrial complex, carved by six criteria: daylight and views of the old complex, solar energy of the roofs and solar gain of the facades around, and solar gain and daylight of the new facades, picked on the sites. Each site has a floor area ratio of 3 and 60 % coverage. The site in front of the sea view holds a quarter of its permitted floor area, and 5,643 m² move to a site with room, so the four reach what they are permitted together. It asks for an EPW weather file. An entry of `examples.json` can now give `picked_test_surfaces`, and a distant feature several bands (`more_bands`). Simulate starts with eight studies of the massing: those of the new buildings are on the massing's own faces, one is of the sea view from the facades around and one of the sun on the ground on 21 December. A study of an example can be of a metric (`metric`) in place of like a criterion, and on other test surfaces (`test_surfaces`).
- **Example: New urban block**, in place of Perimeter block. Twelve plots with a street on every side of the block, each a drawn site with a floor area ratio of 2 and 60 % coverage of its own. Solar heating and Daylight keep 75 and 80 % for the facades around the block, Solar energy 99.7 % for the roofs around it, and Solar heating and Daylight 75 % each for the facades that the block's own buildings turn to each other, which is what makes the courtyard. Develop builds 14,828 m² in up to six storeys. It brings no weather file: add an EPW file before running it. A project made from Perimeter block stays as it is; it can no longer be reset to the example. The model stays in `examples/test_inputs`.
- **Example: Densification scenario.** A row of eight two-storey houses in a suburb loses its pitched roof and gets storeys on top. The maximum volume is a site drawn on the row's ground, 30 m high, the base height keeps the two storeys (5.6 m), and three criteria carve what is above them: Solar heating keeps 90 % of what an empty site gives the facades that look toward the row from October to April, Daylight keeps 95 % for the same facades, and Solar energy keeps 99 % for the roofs around the row. 31 % of the volume above the two storeys is left, stepping away from the nearest facade, and Develop builds 636 m² in it, in three floors. The buildings are real ones from the Netherlands, drawn with simple gable roofs, from the 3DBAG (© 3DBAG by tudelft3d and 3DGI, CC BY 4.0), turned, moved and set on level ground; the example names no place. It brings no weather file: the user adds an EPW file before running it (the figures are with the one of De Bilt). An entry of `examples.json` can now have drawn sites (`drawn_sites`, `max_height_m`) in place of a maximum volume file, give a base height (`base_height_m`) and name a study (`name`).
- **Example: Tower beside a park.** A vacant block among towers of 85 to 150 m is the site (150 m maximum volume), and a park of 50 by 80 m is drawn in its south-west corner. Sun hours keeps the park free of shade from 11:00 to 14:00, 1 November to 28 February, and Views then keeps 70 % of the view of the sea horizon (a distant feature) from the facades of two neighboring towers. Two more follow: Daylight keeps 80 % of the daylight of the facades that face the block, of the buildings within 90 m of it, and the Angle rule, switched off at first, keeps the volume under planes of 1.5 : 1 from the far sides of those streets, after the slant planes of the Japanese Building Standards Act, without their distance limit. 51 % of the volume is kept after the first two criteria and 36 % after three. At a floor area ratio of 7 and 50 % site coverage Develop places a tower of 41 storeys, 119,108 m². The park is a surface drawn on the ground: Edit outline moves or reshapes it, and the next run shows what the new layout allows. It needs no weather file. The 199 buildings are real ones from Japan, made by processing the 3D city model of PLATEAU (Ministry of Land, Infrastructure, Transport and Tourism); the Criteria page gives the changes and the setup. An entry of `examples.json` can now give test surfaces drawn on the ground (`drawn_test_surfaces`) distant features with the Views criteria that keep them in view (`distant_features`), and a criterion that starts switched off (`bypassed`).
- **Example: Gap plot in a row of townhouses.** A developer fills a gap of four houses (316 m²) in curved rows of three and four storey townhouses and wants six storeys. Three criteria carve the plot in turn: Daylight on the facades across the backyards and across the street, Solar heating on the facades across the backyards (1 October to 30 April), and Solar energy on the roofs around the plot, set to keep 90, 90 and 99.5 % of what an empty site gives them; 51 % of the volume is left. Develop starts with a 4 m ground floor, a 6 m module and a 20 % tolerance, and Simulate with three studies, one like each criterion, with the envelope on the plot. The 173 buildings are real ones from the Netherlands with their roof shapes, from the 3DBAG (© 3DBAG by tudelft3d and 3DGI, CC BY 4.0), turned, moved and set on level ground; the example names no place. It brings no weather file: the user adds an EPW file before running it (the figures are with the typical year of Rotterdam The Hague Airport). The Criteria page explains the setup. An entry of `examples.json` can now name its first criterion (`criterion_name`), give the criteria after it (`more_criteria`), each with its mode, test surfaces and settings, and give Simulate studies like its criteria (`studies`).
- **Example: Angle rule on a sloping corner plot.** The Angle rule on a corner plot as the Greek New Building Regulation (law 4067/2012) describes it (1.5 m up for each meter from the building line across the street, 56.31 degrees) on a corner plot of 30 by 20 m whose ground rises 5 m, with terrain, the neighbors as context and the street facades across its two streets as test surfaces. It is placed in Athens, and Develop starts with a FAR of 4, 60 % site coverage, a 32 m height limit and a 5 m module. The Modes page explains the setup. An entry of `examples.json` can now give settings of the project and its first criterion (`settings`).
- **View studies in Simulate**, in two kinds. *Views from test surfaces* gives the view without neighbors, on the empty site, with the maximum volume and with the envelope or massing, and how much is lost in each. *Views from the new building* gives the view from its roofs and facades. The metrics are three view types of Ladybug's View Percent (30° band, horizontal, all directions) and the visible part of the painted distant features. **View from** sets the viewpoint, a standing person or a facade or window, and can be switched on the result without a new run. Surfaces that do not suit the viewpoint are left out with a warning, and **Calculation settings** lists the rules and tolerances. Both kinds are in the project report. Their values are colored from dark navy (blocked) to light sky blue (open).
- **Sky exposure**, a metric of sky studies: the share of the sky dome a surface sees.
- **View from in a Views criterion**: the sight lines start from a facade or window, as before, or from a standing person at a person height (`viewpoint`). **Person height** and **Slope limit** are one pair for the whole project, in Project settings under View settings (`person_height_m`, `standing_max_slope_deg`, shared by the chain).
- **Distant features: the drawing tools are in a bar over the view**, with Undo, Redo, Fade context and Include below the horizon, and name the selected feature. By numbers is now the tool **Numbers**, whose fields show while it is chosen. The section in Inputs is shorter: the details of the selected feature are under its row, with Rename, Color and Delete in its menu, and explanations in the (i).
- Views criterion: the button to the distant features reads **Edit in Inputs**, and the heading Mode specific over a single setting is gone.
- Simulate: a study's settings start with its metric and surfaces, with every surface in one list, and follow the study selected in the list. A selected study without a result says so in the view, with the reason.
- **Open report** in Outputs: a report of the project for experts and decision makers, starting with the input data, then the envelope, each criterion, the massing with its alternatives and the studies, with values by surface orientation, in tables, charts and pictures of the 3D view. It starts with its contents and ends with the definitions of the terms it uses. It opens over the view, prints with numbered pages (also to a PDF), and downloads as a Word file or as one HTML file.
- Simulate: the figures of a study exclude the ground under its building, in the result card and in the project report.
- Project settings, Heights: with an imported maximum volume **Max height** is grayed out, with the reason in its (i), where it was left out.
- **Outputs in cards**: 3D models (with the mesh format) and Data, one row per file with its type, its out-of-date tag and a download mark.
- **A study on the envelope or the massing compares with the maximum volume.** Its run traces the maximum volume too, on the same points, and the result card has a row for it. The engine's study result has a `max_volume` column beside the study's geometry; `result_geometries` still names the study's own.
- **About and a ? menu.** A **?** button left of the theme button opens Documentation, Report an issue and **About Urban Solar Carver**; About also
  sits beside the version in the start screen's footer. The About window shows the app's symbol, name and version and what the software does;
  buttons to the docs, GitHub, Zenodo and the issues; the author with affiliation, email and ORCID; the published article to cite, with Copy
  citation; and the licence, main libraries and device. Its details are in `app/src/about/about.json`, checked against `CITATION.cff` and
  `pyproject.toml`.
- **A site or block shown from its row.** Pointing at a site's row in the Sites box, or a drawn block's row in the Context box, draws
  its volume in the view in the magenta of a pointed surface set, until the pointer or the focus leaves the row.

- **A surface set shown while its row is pointed at.** Pointing at a set's row in the Site step's Test surfaces box, in a criterion's Test
  surfaces or view target list, or under **Surface sets** in the Layers menu, or moving the focus into the row with the keyboard, draws the set in the 3D view
  in magenta, its faces at half strength and its edges over everything, whatever its tick. A set can be found this way before any
  criterion uses it. Pointing at a set in the view names it with its use for the selected criterion ("pv: not used by Daylight").
- **Views, stage 2: targets given as geometry.** A Views criterion can look at **view targets** instead of distant features: surface sets ticked
  under **Look at** (imported, picked from the surroundings or drawn, the same sets as the test surfaces; a set cannot be both a test
  surface and a target of one criterion). The view kept is the share of the target's surface still seen, sampled about once per voxel (at most
  20,000 samples, coarsened with a warning above that); each sight line ends 1 cm in front of its sample, so the target's normals must face the
  test points. The context and terrain block as for distant features, a criterion's own targets always block its target rays (a target hides
  its own back), and a target ray is traced to its own end, also past `ray_length`. A target takes no space and is not removed from the maximum
  volume; a warning says when it crosses it. Both rules work (Whole view, Share of the view). In a config file: `view_targets`, a list of `{name, path}`
  in place of `view_regions`; see `configs/config_view_targets.yaml`. With `carve_above` on (the default) 81 to 91 % of what a target run
  removes on the brownfield scene is mass above the sight lines; off, it stays. Run times there: one facade 3.6 to 4.1 s, a skyline of 19,481 samples 16 to 17 s
  (the Sea run of distant features takes 13.8 s), peak GPU memory about 1.6 and 2.6 GB. The app outlines the view targets before a run, shades their
  patches by what is still seen after it, and titles the results table **View target**. New issues: `view_targets_coarsened`,
  `view_target_in_max_volume`, `view_target_unseen`. The sky modes and distant features are unchanged.
- **Base image**: a map or plan of your own (PNG or JPEG, at most 8,192 px a side and 100 MB) can lie flat under the model in the 3D view,
  placed in Inputs, **Base image**. It starts centred on the maximum volume, 3 times its longest side wide, top to north, and stays where it is when
  north or the maximum volume changes. Align it with **Match two points**, or with **Scale**, **Rotate** and **Move** one at a time (model points
  snap to corners and edges; each tool shows its result before Apply, and starting the next tool keeps it, so the tools refine one another), or type Centre X and Y, Scale or Width, and Rotate; **Use the image's north** sets north from it; **Reset**, **Undo** and **Redo** step
  through the changes. Its transparency (30% to start) is in **Backdrop**. A replacement of the same pixel size keeps the alignment. It changes no result.
- **Band obstacles**: a distant feature can be ticked **Blocks sun and sky**, for a mountain or a far tower that is too far to model as
  context. Every sun and sky ray in its directions is then dropped in every criterion except Views and the angle rule, and in every
  Simulate column, including "open". The app writes the ticked features as `sky_obstacles` in `config.yaml`, a list of `{name, outlines}`
  with `[bearing, altitude]` corners; a 0.5 degree table is looked up for each ray (each sub-ray at 4, 9 or 16 rays per patch). The report
  has a line `Band obstacles: N of M rays (P%), Q% of the ray weight` and the run summary a key `sky_obstacles`. The band shows the ticked
  features (when they have squares), and the others fainter, in Carve for the other modes and in Simulate, and in Develop and Inspect as a layer that starts switched off, with a note under the tick for a feature below the horizon or 6 degrees high at most. Without obstacles every score is unchanged.

### Changed

- **Python: the engine's files are in folders.** `settings/`, `sun_and_sky/`, `rays/`, `geometry/`, `envelope/` and `typical_room/` hold the files that lay side by side in the package. A script that imports a module by its path needs the folder in it, for example `urbansolarcarver.sun_and_sky.sky_patches` in place of `urbansolarcarver.sky_patches`; the [Project Map](docs/project-map.md) lists the folders. `simulated_weights` is now four modules of `typical_room/`: `simulated_weights` (`generate_simulated_weights`, `read_simulated_weights`, `write_simulated_weights`), `room_properties` (`ZoneParams`, `expand_shoebox`), `room_simulation` (`simulate`, `attribute_solar_gains` and the free-running ones) and `window_sun`. `from urbansolarcarver import ...`, the command line, the app and the files are the same.
- **Warnings carry their numbers beside the text.** The app no longer reads the counts and lengths out of the engine's English sentences: `report_issue` gives them as `values`, and a run's `issue` events pass them on. In the app, counts of test points in these warnings now have grouped digits. A run stopped by a distant feature that is too small raises `ViewRegionTooSmallError` (a `ValueError`, as before) with the feature's name, so the command line says it in one line instead of a traceback.
- **The app no longer keeps copies of some engine values.** The settings schema gives the default sample spacing as a share of the voxel size (`automatic_voxels` of `grid_step`) and the mesh formats and the sun positions per hour as lists (`final_mesh_format`, `sun_steps_per_hour`), and the modes the service sends say which settings each one ignores (`ignored_settings`). The app reads these, the massing steps and the standing person's numbers from what it receives. No default and no calculation changed; a wrong `final_mesh_format` is refused with a message that lists the four formats.
- **No program reads the engine's English sentences any more.** What the app and its service looked for in the text of an error now comes beside it. `ConfigFieldError` (and `field_errors` of the service) has the `settings` an error is about and, for seven checks, a `code` and `values`. The schema gives the automatic slope limit, its off value and the automatic score smoothing as numbers. Errors of the typical building and of a DXF file of outlines have classes (`NoWindowsError`, `OpaqueHeatLossError`, `NoAirChangeError`, `OutlinesNotFacesError`), which are still `ValueError`. For scripts: an issue of a chain has the stage's own name in `stage` (`thresholding`, before `criterion 2 (thresholding)`) and the id in `criterion`, and the progress over the criteria comes under the stage `criteria`. The command line prints issues as before; its error messages no longer start with "Value error," or "load_mesh:". Results do not change.
- **Carving rule: the same result for every criterion.** Every kind of criterion now reads in the same order: its setting, then **With current settings**, the result of the last carving, then the chart of that kind, its tables, Details and More carving settings. The large figure of a result is always what the carving gives. For Daylight, Solar energy, Solar heating and Night cooling that is the performance reached, with the share required under it ("Required 70 %, already reached"), where the share required was the large figure; what the share is of, and that later criteria can only raise it, moved into the (i). A view criterion shows its view kept the same way. Every criterion shows its **Volume** as a share of the maximum volume, with a bar of the maximum volume in parts: kept, removed by the criterion's rule, by its slope limit, and by the earlier criteria; Sun hours and the Angle rule showed no result in their panel before, and a view criterion no volume. The card of a view criterion ends with the volume it kept, as the other cards do. The chart of performance against volume fits its axes to the curve, so a curve that lay in a corner of a chart from 0 to 100 % both ways fills the plot. The project report's column **Performance asked** is **Performance required**. The run report gives the **Performance** as a table of three states (the empty site, the volume the criterion started with, the carved volume), each with the measure on the test surfaces and its share of the empty site, and the share required on its own line, **Performance required** ("70% of the empty site"); a view criterion's line is **View required**, and the Chain table's column is **Performance required (%)**.
- **Texts of the app.** The labels, hints, warnings and messages of every screen are rewritten in plain sentences, with one name for each thing and American spelling. Some names are new: **Required view** (the setting called View kept), **Include test points from** (Count test points from), **Quick calculation** (Quick count), **Removed voxels** (Carved voxels), **View remaining** (Still seen), and in Develop **Permitted by planning limits**, **Maximum in the envelope**, **Within planning limits** and **Intermediate** (Between).
- Simulate: the result card of a sun or sky study is a table of the cases (the empty site, the maximum volume and what the study has on the site) with the mean, the reduction compared with the empty site and the share of points at the target. The building's own faces have a table of their own, by orientation.
- Simulate: the result card is shorter. The lowest 10 % is gone, from the project report too (it was 0 before and after in many studies). For a view study the notes on what is counted, the calculation settings and the case without neighbors are in the project report only, and the viewpoint is changed in the study's settings.
- **Outputs: the report is generated on request.** **Generate report** takes the place of Open report, and the report is no longer written again after each run. The last one stays available, with the time it was generated.
- Simulate: a study of one or two distant features is named after them ("View of Sea, from test surfaces"), and the list of studies gives the surfaces of each study by their names in Inputs.
- Report: alternatives of the massing that are nearly the same are described in one sentence, without a chart and a table, and the terms explain the performance, the balance temperature and the grid module where the report uses them.
- Number fields accept a decimal point or a comma and always show a point, whatever the language of the computer.
- **Add study is shorter**: Sun, Sky, the two kinds of view study, and the criteria under Same as a criterion. The metric is chosen in the study's settings.
- **Interface wording.** Messages, labels, setting help and the service's errors rewritten to be shorter and plainer, with one name per thing:
  Cutoff, test points, context, empty site, Envelope, Defaults. Renamed: a study's **Built on the site** (was Account for) and **Measure on**
  (was Simulate), **Overhang allowed per module**, **Fade context**, the **Geometry** panel.
- **`run_report.md` uses the app's names**: Settings, Analysis and Carving for Configuration, Preprocessing and Thresholding; Cutoff, Weather
  file, Test point spacing, Dead band, Storeys built; periods and dates in words ("21 Dec, 10 to 14 h"). A script that reads the old headings
  needs the new ones; `diagnostic.json` and the config keys are unchanged.
- **The Outputs panel is as wide as the others** (341 px): its padding was outside its width, so the view moved 24 px when Outputs opened.
- **Setup: a tile chooses, Next goes on.** On the site page a press on Sites or Maximum volume moved to the heights at once, so a Next after it skipped them; now the tile is shown pressed and Next, which waits for a choice, goes on. Without a location, page 1 says the criteria and studies that count the sun will ask for it later.
- **The example cards say what each example shows** before what it holds, and name the criterion last ("Criterion: Solar energy").
- **Build envelope is secondary while the envelope is current**, in the Result step and pinned in Criteria; it is primary until the envelope is built and when it is out of date.
- **The run report is drawn, not shown as markdown**: its headings, tables and lists are laid out in the panel. It names modes and carving rules as the app does, with the engine's key after each ("Solar energy (`irradiance`)"), and gives **Performance** and **Volume** for the modes that report them, and **Share of the maximum volume kept** where it said Voxel retention. The line Obstruction fraction carved is gone. `MODE_LABELS` moved to `mode_registry`, with the rules' names beside it.
- **An empty project names both ways in**: "Draw a site or add a maximum volume to start". With sites as the way in, Run analysis asks for a site, not a maximum volume file.
- **Develop says what "% of site" is read against**: a line under the table gives the site area, and says when it is the maximum volume's footprint because none is set. Before a massing is built, Develop's view shows the envelope, not the surroundings alone.
- **One name per quantity across Envelope and Simulate.** Useful solar gains, Overcast sky component and Cooling sky say "In Envelope: Solar heating", "Daylight" and "Night cooling" under their name, in Add study and under a study's metric; the service gives it as `criterion_label`.
- **Project settings.** The top bar's **Settings** button is now **Project settings**, apart from the **Settings** section of a criterion; the reasons that name it say "in Project settings".
- **A criterion named by default names all its surface sets**: "Solar energy on neighbor_roofs and neighbor_windows", and from three sets "on 3 surface sets". Before, it named the first set only.
- **Each share says what it is a share of.** A criterion's card says "Performance 71 %, keeps 61 % of the volume" (Daylight, Solar energy, Solar heating and Night cooling) or "Keeps 61 % of the volume", in place of "Removes 70 % of the obstruction" and "Removes 39 % of the remaining volume"; the Criteria summary says "Solar energy, keeps 66 % of the volume". The Result step shows **Maximum volume** in m³ beside **Envelope volume**, so the two compare; the run summary's `chain` gives it as `max_volume_m3`.
- **The maximum volume reads as a mass.** Its dotted edges now stand over a see-through solid in their own colour (dark in the light theme,
  light in the dark one), at 20 % in Inputs and fainter in the later steps, so the volume to carve stands out among the context and test
  surfaces. The voxels inside it still show, and it casts no shadow in the sun tool.
- **The app opens in the dark theme.** The light theme is one click away on the theme button, and the choice is remembered as
  before.
- **With a base height the max height is drawn too.** The maximum volume's dotted edges are shown from the start over the base
  volume, so the light solid marks the base height and the edges the max height. Before, the maximum volume layer started hidden
  and the base volume read as the whole site.
- **Develop: no more staircase edges on plates where the modules of slanted facades meet.** A module that no straight line
  separates from its neighbours (where the module grids of facades at different angles meet) was drawn from its voxel columns,
  so a plate ending on it showed one-voxel steps. Such a module now has an outline: its columns' outline with the edges it
  shares with other such modules straightened by half a module, and its neighbours' sides elsewhere. On a four-building project
  at 8 m modules the plates' edges under 1.5 m go from 311 to 133 and the floor area changes by 0.13 %; the straightened edges
  follow neither facade (3 % of the plates' perimeter there). Modules on curved facades are drawn the same way. It also restores
  floor area that was not drawn: on an L turned 20 degrees with 6 m modules, modules a coverage cap kept were drawn with 36 m2 a
  floor of their 130 m2; they are drawn with 140 m2 now.
- **Simulate: Run leaves out the studies that are up to date, and Run selected runs one.** Run computed every study that could
  run, also those whose result was current. It now runs only the studies not run yet or out of date, says how many ("Run all (2)"),
  and waits with "Every study is up to date" when there is none. **Run selected**, beside it while more than one study needs a
  run, runs the selected study alone. `POST /projects/{name}/simulate` takes an optional `study_id` and answers 422 when nothing
  is left to run.
- **Views, Share of the view: a share out of reach carves the least for the most view.** When a kept volume on the sight lines
  made the share unreachable, every scored voxel was carved, also where that opened no view. The result now takes, of the
  cutoffs that keep the most view attainable, the one that carves least, and carves nothing when carving opens no view.
  Runs whose share is reached are unchanged.
- **Sites and context blocks: a drawing the service refuses keeps its clicked points.** A site inside another, or a hole
  outside its site, showed the reason and dropped the outline; the points now stay until the outline is stored, so they
  need not be clicked again.
- **Massing run report: "Floors built" against the right total with rules per site.** The total was counted under a height
  limit of the whole plot still stored from before, so the report could read "Floors built: 6 of 2". Also: a tolerance of
  half the smallest bay that was always 0 is read again, and the guide says that with `plate_stacking: free` the modules
  above a gap in a stack are not counted as room.
- **Sites: a hole lower than the outline.** The base level stands above the site's lowest vertex, its holes' included, in
  the kept volume a run reads and in the base volume the view draws. A hole 6 m below the outline gave an error on saving;
  a hole 1 m below gave a kept volume 1 m lower than the one drawn.
- **Simulate: a study takes the project's rays per sky patch** whatever the first criterion's mode. With an Angle rule or
  Sun hours criterion first, a study traced 4 rays although the shared setting said more; a study that did is out of date.
- **A weather file reaches only the criteria whose mode reads one.** Adding, replacing or removing it put every criterion,
  the envelope and the massing out of date, also Daylight, Night cooling, Views and Angle rule, which read neither the file
  nor the site's location. The weather file and the location are now compared only for Sun hours, Solar energy and Solar
  heating; in a chain, the criteria after one of those still follow it. A result recorded before this version is compared
  as before until its next run.
- **Views, Whole view beside a kept volume:** when nothing is carved, the run says that no voxel this criterion decides
  stands on a sight line. It said that no voxel does, next to the warning that the kept volume holds voxels on them.
- **Ten fixes from the bug hunt's leftovers.**
  - A stage run again outside the app (`usc run` in the project folder) reads out of date, and the next run from the app
    brings it current; thresholding stayed out of date after every Update carving.
  - After a criterion is deleted, the next one keeps its score points and histogram (dimmed until Update carving); the
    request answered 404 and they vanished.
  - Saving the typical building reads the stage status again, so Run analysis is offered and the results are dimmed at once.
  - A change of the context (a file added, removed or replaced, a block drawn or moved) reads the surface sets again: a
    picked set shows its new faces and how many it lost.
  - A run started from the view's Out of date stamp opens Criteria, where its progress, Cancel and outcome are.
  - Deleting a site while a hole is drawn in another ends the drawing; the tool went on with the wrong site.
  - Switching to the sites is refused, naming the sites, while the base height set for a maximum volume file is at or
    above a site's height; it was accepted and every later change of the sites refused.
  - A view target file replaced in the project folder is noticed by name, as a test surface file is.
  - Develop: with a FAR on some sites only, the All sites row gives the permitted floor area with m², not a bare number
    under a FAR header.
  - Backdrop: with painted distant features and no maximum volume the row says they are drawn around the maximum volume,
    and offers no band. While painting, the text at the pointer follows at once; it showed the square before.
- **Massing: a form trimmed by FAR fills closer to its target.** After trimming, modules are put back while the drawn floor
  area stays at or under the target. The step ended at the first module that went over, also when a smaller one after it
  fitted: a 59 x 10 m bar with a 10 m module ended 188 m² under a target of 3,338 m², read as short of FAR and, with rules
  per site, given a transfer. Such a module is now skipped and the rest are tried (3,250 m² in that case). Forms can come
  out up to about one module larger, never over the target; a massing built before is out of date where this applies.
- **Develop: a shortfall the envelope did not cause is no longer shown as Cut.** With a FAR above what the uncarved maximum
  volume holds, `envelope_cut` was null and the meter drew the whole shortfall as red Cut. The massing now writes it with a
  cut of 0 and the shortfall as `still_short_m2`; the meter shows it as short, and the sites table leaves Cut blank.
- **A time zone above UTC+12 is refused where a sky matrix is built.** Solar energy and Solar heating (`irradiance`, `benefit`) and the
  Simulate studies of solar energy and useful solar gains took a typed time zone of 12.75, 13 or 14 and then failed in Radiance
  ("Bad time zone") after tracing. The settings are now refused with a message that names `time_zone`. Sun hours still takes up to 14.
- **Views: run messages beside a kept volume.** A share that cannot be reached no longer also says "already kept without carving";
  carving every voxel the criterion decides while a kept volume stays is no longer called removing the whole volume.
- **Views: a region wholly inside an earlier region is refused**, with a message naming the earlier region. It had no cell and
  reported no view, without a word (config files only: the app paints free squares).
- **Views: the below-horizon warning also comes with a terrain that blocks nothing** (`context_blocks_rays` off).

- **A Views criterion that looks at view targets shows the distant features.** Selecting it shows every painted distant
  feature at full strength with its targets, from the start; before, the band waited to be ticked in Backdrop.

- **Back to inputs is a button under the Geometries panel.** In Check geometry it was a link at the top of the panel; it is now a
  button of its own, with a back arrow, under the panel, and stays there when the panel is folded.

- **Inputs boxes say what they hold in their (i) only.** An empty box (Context, Test surfaces, Terrain, Maximum volume, Sites, the weather
  file, Base image) no longer repeats its (i) text under its title. The empty Sites box still says how to draw a site.

- **Backdrop in the view toolbar.** One **Backdrop** button replaces the toolbar's Distant features and Base image buttons. Its panel has a
  row each for the base image, the sky dome and the distant features: a check box to show or hide it, a Transparency slider (0 to 100 %)
  for the base image and the sky dome, and for the distant features their note and the Features | Still seen switch. A row with nothing to
  show is greyed and says why. These three rows and their sliders are no longer in the Layers menu; the sections are opened in Inputs.
  The painted distant features can now be shown in any view: where a criterion draws no band of its own (another mode with no feature
  ticked Blocks sun and sky, the angle rule, view targets), the band holds every painted feature at full strength, switched off until ticked.

- **Outputs, a workspace for every file to take away.** The switch in the header reads Carve | Develop | Simulate | Inspect | Outputs.
  Outputs holds the mesh file format and the downloads of both parts: the carved envelope, the massing and its data, the settings
  (`config.yaml`) and the whole project as a zip. Carve's Export step is gone (Carve has Site, Criteria and Envelope), and Develop lists no
  downloads; **Files in Outputs** in Envelope and in Develop leads there. A mesh format the last save refused marks Outputs on the switch
  with a red "!", and **Open Outputs** in Criteria's pinned bar goes there with the focus on the format.

- **Inputs and Envelope.** The switch in the header reads Inputs | Envelope | Develop | Simulate | Outputs, and a project opens in
  Inputs. Inputs has four sections: **Location** (the weather file, latitude, longitude, time zone and north, moved out of the Settings
  window), **Site** (the files and drawings of the site, until now Carve's Site step), **Base image** and **Distant features** (each with
  its name or count and the button that opens its panel). **Check geometry**, under the sections, opens the check of the geometry, which
  was the Inspect mode; **Back to inputs** returns from it, and the switch keeps Inputs pressed meanwhile. Carve is now **Envelope**, with
  two steps, **Criteria** and **Result** (until now Envelope). The Settings window keeps the voxel size, the rays, the context switch, the
  carving and the heights. The messages that sent you to Settings for the location, or to Carve for the test surfaces, now name Inputs.
- **Base image and Distant features in Inputs.** Both are edited in their sections of Inputs' side panel; the floating Base image panel
  and Distant features pane are gone. The view toolbar's two buttons open Inputs at the section from any mode and close it when pressed
  again; Draw features and a run's link to one feature do the same. Each box of Inputs keeps its description in an **i** beside its name
  once it has files. Base image now comes before Site, since the image is laid under the model before the sites are drawn over it.

- **Layers: one row per surface set.** The Layers entry **Test surfaces** is now **Surface sets**, with a row for each set of the project
  in place of a row for each criterion, and the separate **View targets** entry is gone: a view target is a set, with its row, and the
  **Targets | Still seen** switch sits under Surface sets. The selected criterion decides how the sets are drawn, in the Carve steps
  after Site and in Develop: its test surfaces filled in its colour, its view targets outlined and hatched, every other set faint grey and
  see-through; a mark before each name and its tooltip say which. In the Site step and in Simulate every set is filled in the accent
  colour. Any set is seen alone in two clicks, and Develop and Outputs start with the sets off. In a brownfield project (5 criteria, 3 sets), selecting
  Views no longer leaves rows that are ticked and draw nothing. The layer **Kept voxels, coloured by score** is now **Kept voxels**.
  No result, config or project file changes.
- **Distant features are painted in the main view.** The window **Distant features** with its own 3D view is replaced by a pane at the
  left of the main view (under the compass, 320 px): the list, the panel of the active feature, the tools with one status line,
  and folded the eye height and By numbers. The main view draws the band in any step or mode while the pane is open, frames it
  once, and hides the sky dome and the sun path (their Layers rows locked, with a note; the Distant features row too, without Still
  seen); every row is as before once the pane closes. **Fade surroundings** draws the context and the terrain faint, off by default.
  The painting tools share the view with the site, block, ground and base image tools, one at a time; Ctrl+Z goes to the pane while
  a painting tool is on and the pointer is in the view. In Simulate and Inspect the pane takes the place of their left panel.
- **The Layers menu is smaller and stays inside the view.** Rows are tighter and every name keeps to one line (whole on hover); the
  criteria under Test surfaces fold under an arrow; a layer's note sits behind an (i); the Transparency and Opacity sliders sit on
  their row. The menu and the legend share the right-hand side of the view, and the menu's list scrolls in the room the legend leaves.

### Removed

- **The Grasshopper components and the daemon.** The 27 components, their example canvas and the background process they talked to are gone, with `usc daemon start/stop/status` and the `--daemon` option of the `usc` commands. v0.12.3 is the last release that has them: a saved canvas needs that version of USC beside it, since its components load their shared code from the USC folder. To run many variants in one process, call `run_pipeline` or `run_chain` in Python inside `with CarverSession():`.
- `engine_requests` keeps the two requests the browser app's service sends, `RunRequest` and `CheckRequest`. `parse_engine_request`, `answer_engine_message`, the error reply, `MalformedEngineRequest` and the `ping`, single-stage, `run_pipeline` and `simulate_weights` requests went with the daemon. So did the replies: `handle_engine_request` returns nothing, the results are the files in the run folder and the issues are in the run context.
- The alternative spellings of a mode name (`tilted-plane`, `timebased`, `views` and others, `mode_registry.MODE_ALIASES` and `canonical_mode_name`), which `build_config_from_mode_starting_values` accepted for the Grasshopper components. A config file already refused them. `mode_registry.mode_spec(name)` gives the `ModeSpec` of a mode.
- **The carve amount and the Automatic rule** (`carve_fraction`, and `threshold: carve_fraction` or `threshold: headtail`), in the engine, the app and the Grasshopper threshold component. A config that carries one is refused with a message that names `performance_kept`. In a config file write `performance_kept` in place of `carve_fraction`: the number has another meaning, the share of an empty site's performance that is kept and not the share of the scores that is removed, so choose it anew. There is no equivalent of `headtail`: use `performance_kept` or a numeric `threshold`. Night cooling started at `carve_fraction: 0.35` and now starts at `performance_kept: 0.7`, as the other modes. A project whose criterion carries `carve_fraction` opens, but a save or a run is refused with the message: reset an example project, or remove the criterion and add it again. That works when one criterion among several carries it; otherwise, with the project closed, take the key out of every criterion in both `project.json` and `config.yaml` of the project's folder, then open the project.
- **`analysis_mesh.json` in the preprocessing folder**, and its path in `diagnostics/diagnostic.json`. It held a square per test point, took up to 83 MB per run, and nothing in the program read it. A new run deletes the one that an earlier version left in its folder.
- **The five Jupyter notebooks in `examples/`.** `examples/run_from_python.py` takes their place: one script that carves, carves again from the same scores, adds a second criterion and fills the result with floors. The test suite runs it.

### Fixed

- **A run from `exporting` or `massing` checks the results it starts from.** `run_pipeline` and `usc run --start-from` refuse stored
  results of another mode or voxel size than the config has, as a run from `thresholding` and a chain do. Before, they were used
  without a message.
- **`usc archetype` refuses values it used to drop or accept.** A value that is not a number gave a Python traceback, a negative
  window share dropped the window, and negative internal gains were written to the file. Each now gives a message and writes nothing.
  `usc simulate-weights` refuses negative internal gains too.
- **`usc validate` warns about a missing file of a view target**, as it does for the other input files.
- **`usc --quiet`** now silences Warp's start-up messages, and gives `--quiet` to the command after it. `usc ui` with a projects folder
  that cannot be made says so instead of ending with a traceback.
- **Choosing the graphics card in Python.** `cuda:9` on a computer with fewer cards says how many there are, and `cuda:x` names the
  accepted values. The message about a card that PyTorch has no code for no longer says that the CPU is used when the run stops.
  `get_active_session("AUTO")` finds the open session, as "auto" does.
- **Warnings about the settings of a criterion name the criterion**, in the command line, in `Issue.criterion` and in the app.
- **Simulate: a result from before the ground under a building was left out is out of date for every study with a building**, also for
  one without the ground as a study surface. In Python, `simulate_study` on a chain finds the voxel size of its envelope and massing
  by itself. It used 1 m if none was given.
- **Settings that no run can use are refused when they are read.** Infinity and "not a number" in any setting, an angle of the plane
  outside 0 to 90 degrees, a corner of a site without two numbers, a date that does not exist in the settings of a study, and a config
  file that is not in UTF-8. Before, they gave an error in the middle of a run or a wrong result.
- **A stage checks the files it reads.** A missing or damaged array, a grid of another size, and a threshold for another mode or voxel
  size are refused with the stage to run again. The scores and the grid are read before the earlier results are deleted. A chain that
  reuses a criterion checks its mode, its voxel size and its place in the chain.
- **The kept volume stays in the exported mesh.** The clean-up of small pieces could remove a part of it, and the smoothed mesh could
  lose thin parts of it. Thin parts stay in the smoothed mesh, but thinner than they are. Parts of the mesh that `min_face_count` removes, and a clean-up that leaves nothing, now give a warning.
  Pieces below `min_voxels` are removed without one, as before.
- **Run report and plots.** A report that cannot be written gives a warning instead of stopping a finished run, and the report of an
  earlier run is deleted first. Sky patches are drawn where they are, and N, E, S and W follow the north direction of the project.
  Several sentences of the report were wrong or unclear.
- **Rules per site that fit no site, or that two sites of one name share, give a warning.**
- **The memory in `usc preprocessing --dry-run` is that of a whole run.** It counted 5 bytes for each voxel, and a run was measured
  to need about 42, or 100 with a smoothed mesh.
- **Descriptions of settings.** About 30 descriptions in the schema said something that the program does not do. For example, the
  cutoff of Sun hours limits the shading of one voxel, not that of all voxels together.
- **Importing sites: an open polyline in survey coordinates stays open.** At coordinates of millions of metres, a polyline whose
  ends were up to about 45 m apart was read as closed and lost its last corner. The ends must now be within 1 mm. Arcs are followed
  to 5 cm in every drawing unit: a drawing in millimetres got about 30 times too many corners, and one in kilometres too few. OBJ
  files may have comments and continued lines.
- **DXF files in US survey feet are converted**, for imported sites and for all mesh inputs. They were read as metres.
- **Damaged DXF and OBJ files give a message that names the file**, and for an OBJ the line, where some of them ended in an
  internal error or used a wrong vertex. A corner of a site without a number is refused, where it was left out with its neighbour.
- **Simulate: a context solid whose faces point inwards.** A test surface up to 5 cm inside its wall, as when it is drawn on the
  wall, got no sun or sky at all, and a study on the faces of the surroundings could sample their inside. Closed bodies of the
  context, the terrain and the kept volume are now turned outwards when they are read, except where two bodies share an edge.
- **A kept volume from a file that stores the corners once per face** (most GLB files, and OBJ and PLY files with normals) was
  reported as not closed and kept nothing. It is now read like any other.
- **Two closed solids of the context that touch along an edge** are no longer reported as not closed.
- **Rounded coordinates in a binary STL file are reported in a run**, as for a PLY file.
- **Test surfaces: overlapping triangles no longer stop a run, and a closed box is no longer said to have no area.** A flat
  surface whose triangles lie on each other could stop the run with a `KeyError`. It is now left out and reported as a surface
  with overlapping triangles, in Inspect before a run and under **Skipped test surfaces** after it. A panel that the file holds
  twice is reported the same way. A closed box, or four walls that share their corner edges, was left out as having no area and
  is now reported as not flat. The test points of all other surfaces are the same as before. If no test
  surface can be used, the error gives the reasons that were found; it always blamed joined walls and the grid step.
- **Warnings that were wrong or came twice.** With a kept volume, a cutoff or a height from which the whole view is kept that
  carves everything else was said to remove the whole volume; the warning now says that only the parts that cannot be carved
  remain. A period in which the sun is never high enough was reported twice, by the analysis and by a Sun hours study. Sun
  hours and the Angle rule, which ignore **Lower weight near edges**, also warned that it leaves a narrow surface only partly
  protected. The description of `include_harm` said that shading in summer never protects volume from carving; it can.
- **Inputs: a run that starts ends the picking of test surfaces**, as it ends the drawing tools.
- **Solar heating weighted by the typical building: fresh air on a schedule.** Each degree-hour outside the comfort band was
  multiplied by the mean heat loss of the year. A room without fresh air at night loses less heat then, so the benefit of some
  hours came out above 1 and was cut off: up to 1.05 in the four example offices, and 1.50 for a room with 4 air changes per
  hour in working hours. Each degree-hour now counts with the heat loss of its own hour, and no value there is above 0.97. With
  the weather of Golden, the benefit of the year's sun is 1.1 to 1.6 % lower in the example offices and at most 0.1 % lower in
  the apartments. The harm is 8 % higher in the offices and 4 to 5 % in the apartments. Rooms with constant fresh air do not
  change. Weights calculated before are out of date, and the next analysis calculates them again.
- **Typical building: values that the calculation cannot use are refused by name.** `volume` 0, `u_opaque` 0 and
  `area_opaque` 0 stopped `usc simulate-weights` with a division by zero. A `heat_recovery` above 1 was accepted, and so was
  full heat recovery without infiltration, also in the app.
- **Compile messages that promised a second attempt.** After a failed compilation of the kernels the app now says that runs
  fail and that a restart tries again. `usc warmup` and the setup give the reason if the kernels are not ready.
- **Solar heating weighted by the typical building: the sun of late December counts fully.** The calculation stopped on 31
  December and left out the heat that the building still held for January. The benefit of the last days was too low: 0.2 in
  place of 0.95 to 1.0 on 31 December in the eight example buildings, with the weather of Golden. The solar gain of the whole
  year now counts 0.7 to 1.4 % more there, and 11.5 % more for a heavy, well insulated room. Degree-hours, heating and cooling
  of the year stay the same. Weights calculated before are out of date, and the next analysis calculates them again.
- **Solar heating weighted by the typical building: each hour's sky is computed before it is weighted.** The sun and sky
  radiation of an hour was multiplied by its weight first, so the sky model took the hour for a darker one and spread its
  light differently. With the example building and the weather of Golden, single sky patches had 0.93 to 1.15 times the
  right weight and all together 1.4 % too much. On the model `multiple_buildings` at 2 m, 0.8 % of the voxels change. Run
  the analysis of such criteria again to update them: they are not marked out of date. The rule of the cold hours is not
  affected.
- **A period without sun is named.** Solar energy and Solar heating say that the hours that count have no sunlight, and
  with a typed cutoff the run no longer says that the cutoff is too high when no voxel has a score.
- **Night cooling: the range of the dew point.** The warning comes outside -20 to 30 °C, the range Berdahl and Martin
  (1984) give for their formula, in place of -15 to 25 °C, which had no source. The coefficients are credited to Li, Jiang
  and Coimbra (2017).
- **Start screen: project folders with a name that is not allowed are named.** A project folder renamed outside the app to a
  name such as "Plot, version 2.1" was left out of the list without a word. A line under the projects folder now names it
  and says which names are allowed.
- **3D view: meshes from DXF files show.** A DXF given as maximum volume, test surfaces, context or terrain was used by the
  analysis, but its box said that the 3D view could not show it. It is now drawn, in metres, so surfaces can also be
  picked on a DXF context.
- **Check of the geometry: flipped surfaces of a DXF are saved.** Save failed with an error for a test surface file in DXF.
  It is now saved as a DXF, in metres, with the faces only. **Restore original** brings back the drawing as it was.
- **3D view: the skipped test surfaces show.** With **Skipped test surfaces** on in the Layers menu, the surfaces that a
  run left out stayed hidden behind the test surfaces. They are now drawn over them in red.
- **Angle rule: too much volume removed at inside corners.** With one angle per direction, an inside corner of the test
  surfaces, as in an L-shaped building, could also apply the angle of the direction between its two walls, although no
  wall faces that way. Where that angle was the flatter one, volume that the rule allows was removed. Only the angles of
  the two walls count there. Results with a single angle do not change, apart from a few voxels at some inside corners.
- **Project and file names in any language.** A project could only be named with the letters A to Z, and other letters
  and spaces were dropped from the name of an input file: `Οικόπεδο Α1.ply` and `Οικόπεδο Β1.ply` were both stored as
  `1.ply`, the second in place of the first. Letters of any language, spaces and brackets are now kept, and
  `config.yaml` shows them as they are.
- **A project folder renamed or copied in the file manager.** The start screen showed the project under its old name,
  and it did not open. A copy had the name of its original, and deleting the copy removed the original. The folder's
  name is now the project's name.
- **A warning whenever a carving removes everything.** With a cutoff you type, or a share of the view to keep, a criterion could
  remove the whole volume without a warning, when **Remove everything above a carved voxel** or the slope limit took the last
  of it. The check now looks at the final result.
- **Massing: one rule for when a site reaches its FAR.** The app counted FAR as reached when at most one grid module or less than
  0.5 % of the permitted floor area was missing; the massing allowed the module only, so a transfer could take floor area for a
  site shown as reached (25 m² for a site 30 m² short of 7,230 m²). The massing now decides by both and writes the result as
  `counted_short_m2`, for all sites, each site and each of the five options compared, and the app shows that. A shortfall under
  0.5 % is no longer transferred. A massing with a FAR built before is out of date: build it again.
- **Develop's FAR meter counts the floors received.** With a transfer between sites it gave the massing's own floor area beside
  "FAR reached", which counts the floors received too (73 % in the brownfield example). It now gives both together, as
  "Massing with floors received".
- **Views of view targets: the warnings speak of targets.** When neighbors hid the targets from some test points, or no target could be seen at all, the app's warning spoke of the sky or of distant features.
- **The voxel grid fits the maximum volume.** The grid was centred on the model, so walls on whole meters could fall in the middle of a voxel and the volume came out up to a voxel too wide: 11 m for a 10 m cube at 1 m voxels, a third more volume. It now starts at the model's lowest corner, and a volume whose sides are whole voxels is counted exactly. Every project's results change a little when it is run again, most where walls lie on whole voxels; a floor at the limit of what can be built can appear or go.
- **Buildings that share a wall no longer change the space beside them.** Where two bodies touched, the test for inside and outside could swap from the shared wall on: a 5 m gap between plots was 3 m wide in the envelope, and neighbors standing wall to wall lost part of their volume in the context.
- **A drawn site without floors is named when its only modules are too narrow to build.** With one set of rules for all sites, the note on empty sites counted modules that draw no floor.
- **The form comes closer to its floor area.** When modules are put back to reach the floor area ratio, one that goes over the target no longer keeps the ones after it from being tried.
- Security: the service refuses a request for a result file that names a network path, a drive or a folder above before it looks the path up. On Windows the lookup itself could contact the computer named and offer it the user's login. The request needs the app's access key, and no file outside the project was served.
- **The maximum volume is the one the carvings report.** With the first criterion switched off, or the criteria reordered, and the carving not updated yet, the Combined result line, the envelope's share and the project report took the starting volume of the first criterion listed as the maximum volume: after a criterion that carves 1,000 m³ to 600 was switched off, the next one's 300 m³ read as 50 % of a maximum volume of 600 m³ in place of 30 % of 1,000. A chain whose first criterion received nothing printed "NaN %" in the report's chain drawing; it has no drawing now. Service: a carving in `GET /projects/{name}/run/summary` has `voxels_max_volume`.
- **Performance to keep, on the chart.** A press on the Selected handle that slipped by a pixel replaced the share required by the share reached (70 % by 78.9 %) and started a carving; a press that moves the pointer by less than three pixels now moves nothing. The preview said "performance 100 %" where the most a cut gives is 99.97 %; it gives that figure, as the result does after the carving.
- Project report: a line of the chain drawing cut in the middle of an emoji (a criterion named with many of them) made the Word download fail. A line is cut between letters.
- Project report: every line of a box of the chain drawing was cut after two lines, so a list of seven test surface sets ended in "surface_c, surface_d, surf…" and the rest stood only in the box's tooltip, which a printed report and the Word file do not show. A line now takes the lines it needs; only a criterion's name is cut.
- Project report: the chain drawing had no limit on its height, and from about ten criteria it passed a page of the Word file and of a printed report. A chain that needs more than a page goes on in a further drawing, captioned "The criteria in order of application, continued."
- Project report: with a criterion's carving out of date and no envelope built, the chain drawing put the setting of today ("Performance to keep 90 %") beside the result of the last carving ("Performance 70.0 %") with no notice near it. The out-of-date notice now stands over the drawing, the table and the bars whenever a criterion in them is out of date.
- Project report: the view kept of a Views criterion was rounded to a whole percent in the chain drawing and in the table of the volumes, so 74.6 % reached of 75 % required read "View kept 75 %". It has one decimal there, as in the criterion's panel.
- The message under a criterion that still carries a carve amount told every user to "Reset the project to its example". It now offers **Reset to the example** for a project made from an example, and points every other project to Earlier projects in the help.
- A carving rule written by hand as a bare number or as a name alone (`threshold: 5`, `threshold: view_kept`) was read three ways in the app: a Sun hours criterion with `threshold: 5` showed 0 in Shade allowed per voxel and "Cutoff 0 m²·h" on its card, a Views criterion with `threshold: view_kept` showed Whole view, and Daylight with `threshold: performance_kept` said its rule was set in the config file. Every spelling now reads as the engine reads it.
- Sun hours: the cutoff line on the histogram, moved back to the cutoff the criterion holds while another cutoff waited behind a carving in progress, was ignored, and the carving ended at the waiting cutoff. The move back now replaces the cutoff that waits, as a number typed back in the field does.
- Views, Share of the view: the mark on the chart **View and volume kept** rounded the share selected to a whole percent ("Selected: 83 %" for 82.5 %) while the note over it said "Required 82.5 %". The mark, and the same chart and its caption in the project report, give the share as it was typed.
- The percentage beside **Carving** while it runs was one too low at three points of its progress (28 % for 29 %, 56 % for 57 %, 57 % for 58 %), from the rounding of the division.
- Develop: **Site coverage** took 0 %, which the engine refuses at the save (the share must be above 0). The field refuses it with "Use a number above 0, up to 100.", as every setting shown in percent now keeps the engine's bounds.
- **The Volume row of a criterion is read from its own carving.** A Daylight, Solar energy, Solar heating or Night cooling criterion whose carving removed every voxel had no Volume row; it reads 0.0 %. The row of a Sun hours, Views or Angle rule criterion was left out after the criteria before it changed and while its own analysis ran; it stays until the carving is updated.
- A criterion never carved whose stored carving rule is refused showed 70 % in Performance to keep under its settings to fix, as if it were set. The field is empty until a share is typed.
- With the analysis out of date and automatic updates on, a number typed in Shade allowed per voxel, in Required view or in the height of Whole view was lost. It is saved.
- A number field cleared with Backspace and left kept the last digit deleted on the way (7 of 70). It keeps the value from before the editing.
- A removed carving rule stored in a Sun hours or a Views criterion showed the engine's wording. It is said in the app's sentence, with what replaces the rule there.
- Develop: the first massing of a project with a terrain no longer waits about 25 s on a computer that carves on the GPU. Massing found the cells below the ground on the CPU, whose kernels were compiled for it the first time; it now uses the device of the run, as preprocessing does. The result is the same.
- Simulate: the **Ground** of a study follows the terrain when the project has one, within the circle of the compass; it was a flat disc that could lie under the terrain, beside a **Terrain** switch of its own, which is gone. Points are spaced evenly in plan. Before, a smooth, finely meshed terrain was refused ("No test points were sampled"), finely meshed parts counted more in the mean, and the size of the terrain file changed the figures. Studies that measured the ground or the terrain of a project with a terrain need a new run; one that had Terrain on has Ground on now.
- Simulate: studies of sun and sky on the ground exclude the ground inside the neighboring buildings, which counted as points without sun and lowered the mean and the lowest 10 %. This changes their results where the ground is sampled; earlier results of sun and sky studies with a context show as out of date until they run again.
- After an update the browser could show the previous version of the app until the page was reloaded. It now checks for a newer page each time.
- Massing: a floor whose modules are too narrow to draw a floor plate is no longer counted as a storey, nor in the height, in the massing, its alternatives and what fits in the envelope. A stored massing with a wrong count shows as out of date until it is built again.
- **A study of the envelope's faces no longer leaves strips of facade uncoloured.** A face past the maximum volume was told by moving each point a voxel along its normal; beside a slanted face of the maximum volume, grid-aligned facades still landed outside and were dropped (541 of 1,723 m² on the example "New building among neighbors"). The test is now the true distance, up to a voxel's diagonal. Results sampled by the earlier rule are out of date (`fingerprints.face_clip`).
- **The study settings no longer cover Simulate's legend.** The legend moves right of the studies panel and an open study popover when they reach under it (the viewer publishes what they cover as `--viewer-covered-left`).
- **Develop's Envelope row and Buildable form agree without rules.** The envelope's floor area summed its modules on the grid while the form's was measured on the plates as drawn, so the form read a few m² larger than the envelope it fills (921 and 924 m² in the example). Both are measured on the drawn plates now (`capacity_m2`).
- **A refused ground surface drawing keeps its points.** A test surface drawn on the ground, or a hole drawn in one, that the
  service refused lost its clicked points at once, as a refused site did before. The points stay now, with the reason shown, so
  the outline can be closed again after the cause is dealt with.
- **Rules per site: the cut floors of each storey are each site's own.** The floors the envelope cuts (`outside.obj` and the
  storeys' cut floor area) were drawn from the cut modules of all sites together, so where two sites adjoin they joined across
  the line between them and held more than the sites' cut figures (up to 20 m2 in a sweep of two-site forms). They are drawn for
  each site alone now, as the room and the floors received are.
- **Rules per site: the plates are each site's own.** The plates were labelled on the sites' modules together, so two adjoining
  sites shared plates: pieces a site alone leaves out as narrower than a module were drawn where the next site widened them
  (the plates held up to 611 m2 more than the sites' figures added up to in a sweep of two-site forms, and a site's plates
  passed its floor area ratio by up to 241 m2), and a second narrow-part pass dropped modules a site's own pass had kept (up
  to 162 m2 less). Each site's plates are now drawn as the site has them alone. Sites split along the module grid of a footprint
  aligned with it are unchanged.
- **The open Sun tool kept the old North**: changing **North direction** in Inputs while the Sun tool was open left its sun path and
  shadows turned by the old value until the date changed or the tool was reopened. The sun is now read again when the saved North changes.
- **The run report stayed over the view in Inputs**: opened in Envelope's Result step, the report panel was still drawn over the 3D view
  after switching to Inputs, where the drawing tools work. It is hidden there now and back on return to Envelope.
- **A coordinate pair pasted into a Latitude being typed**: the field kept showing the digits typed before the paste, and typing on
  overwrote the pasted latitude. The field now shows the pasted value.
- **Develop did not say that a save failed**: after a save of a Develop setting failed (for example while a run from another tab was
  going), the panel showed nothing and **Build massing** did nothing when pressed. The panel now shows "The last change to the settings
  was not saved" with **Save again**, as Inputs, Envelope and Outputs do.
- **Envelope's Result step counted a warning it did not show**: after a massing built in Develop ended with a warning, the Result step's
  row in Envelope read "1 warning" and showed none. The warning is shown under **Build massing** in Develop only, and no longer counted there.
- **Build massing blamed changed settings on a project never analysed**: Develop's **Build massing** waited with "Settings changed: run
  the analysis again before building" before any analysis had run. It now says "Run the analysis before building", as the build in Criteria does.
- **"Go to Grid module" did nothing**: the link under a massing warning (no storey fits the envelope), and a link to any other Develop
  setting, changed nothing. It now opens Develop from any mode, the step and the Floors fold that hold the setting, and puts the cursor in its field.
- **No sun path for a site across the date line from its clock**: with a typed location such as Samoa (172Β° W on UTC+13) or Tonga, the
  request for the sun path of a Sun hours period failed and no path was drawn. The day's arc is now drawn for such a site too (without
  its two ends laid on the horizon).
- **A renamed site lost its Develop rules, and a new site took a deleted one's**: the rules of each site are stored by its name, and
  nothing followed a change of the sites. Renaming a site now moves its FAR, coverage, height limit and transfer tick to the new name,
  and deleting a site drops them, so the next "Site 2" starts from the shared values. Undoing the deletion brings its rules back.
- **Backdrop's Distant features row ticked with no band drawn**: after hiding and showing the band on a Views criterion, the row stayed
  ticked on a criterion whose band is drawn only on request, with nothing drawn. The row is now unticked until its band is drawn, and ticking it asks for the band.
- **Pick ignored the drawn context blocks**: a click on a block picked nothing, and a project with blocks and no context file offered no
  **Pick**. The picker now works on the files and the blocks together, as the view draws them and as the service already looked them up.
- **Repeated criterion colours**: a criterion's colour came from its id, which is never reused, so criterion 10 of a five-criterion chain
  had criterion 2's colour. A new criterion or study now takes the first palette colour none of the others has. Existing colours stay.
- **A view target was listed as unused**: a surface set a Views criterion looks at as a view target was drawn under "Test surfaces no criterion
  uses" in Layers. It counts as used now; the View targets layer draws it.
- **An undone change kept the criteria and studies out of date**: drawing a context block and undoing it, or adding a file and
  removing it again, left every criterion and every study that reads the file Out of date, though the inputs were back as the run
  read them. The service now records what the input files held at each run and study and compares that, not a count of changes
  (criteria) or each file's time (studies).
- **An out-of-date massing was drawn at full strength in Develop**: after a change to the envelope or the massing settings,
  the massing and its room, received floors and cut by the envelope showed as if current. They are now dimmed under the Out of date
  stamp, as in Carve.
- **The compass sat off centre**: its ring and needle were 1 px right and 1 px down of the round button's centre, and the needle,
  a dark head with a faint tail, read as off centre whichever way it pointed. Both now sit on the centre, and the south half of the
  needle is the same shape as the north half, lighter.
- **A grey band under the app in Carve**: opening a criterion's sections (Carving rule, Details) could make the page taller than the
  window and scroll it, with a grey band below. Hidden content in the step list and in Inspect's files panel now stays inside them.
- **`usc preprocessing --dry-run` with a DXF maximum volume**: the grid estimate reads the maximum volume as a run does (a DXF's
  faces in metres from its units, a GLB turned to Z-up), instead of with trimesh alone, which read a DXF as curves and failed
  with a traceback. A file without triangles now gives the same `Error:` line as a run. OBJ, PLY and STL estimates are unchanged.
- **Develop, height limit alone**: when the height limit is what stops the massing (no FAR, and no coverage cap that trims), the
  massing now names it as the binding limit (`binding: "height_limit"` in `plates.json`) and Develop shows "Limited by height
  limit"; before, no limit was named. With rules per site, a site whose own height limit stops it names it in its row.
- **Massing trimmed to FAR or coverage**: with `plate_stacking: supported`, a module whose module below was dropped after
  trimming (left narrower than the grid module once a stack beside it was removed) is now dropped too, instead of floating over
  the empty floor. It showed on a terrain, where the modules beside it stand on the ground; a module on the ground stays.
  The same rule now also applies to each site's own floors when the rules are per site, so a module there with nothing under it
  is dropped too, with or without FAR and coverage.
- **Chains run from a later stage**: a chain run from thresholding or exporting (`usc run -c chain.yaml --start-from
  thresholding`), or with a `trace` that leaves criteria out, checks the manifest of every existing criterion folder it reads
  before it runs anything. A missing folder or an unreadable or outdated manifest now stops the run with the same
  `StageChainError` before the earlier criteria are thresholded again; `chain.json` and the earlier results stay as they were.
- **Simulate, study surfaces with no test point**: a study that samples its geometry's faces and whose other surfaces give no
  test point (a surface that is not one flat face is skipped) now runs on the geometry's points and says so in a warning,
  instead of being refused. An unexpected error while sampling the geometry's faces is now reported, not taken for "no points".
- **`usc archetype` operation keys**: `-s` and `--from` accept `operation`, `vent_above` and `vent_ach` and write them to the
  file, checked as `simulate-weights` checks them, instead of refusing them as unknown keys.
- **Site area after sites**: when the maximum volume goes back from the drawn sites to mesh files, the sites' area no longer stays
  as a typed "Custom site area" that FAR and coverage are read against; the site area follows the footprint again. A site area
  typed on mesh files stays.
- **Drawn context blocks**: the height field takes the focus only once, right after a block is drawn, not again when its name or
  height is changed later. A height typed with Enter and left by clicking away is stored once, so one Undo takes it back. The
  closed Site step counts the drawn blocks beside the context files. A joined context that cannot be replaced (another program
  holds it) answers a sentence saying to close it and save again, instead of "Internal Server Error".
- **Inspect, surfaces facing into the context**: the check now reads a context replaced in the project folder, not the
  previously joined one, and a GPU failure during it answers "try again" instead of a server error.
- **Massing under a low height limit**: with FAR or coverage set and a height limit under the ground floor, the build
  stopped on an error ("argmax of an empty sequence"); it now builds nothing and reports the whole floor area FAR permits as short.
- **Run summary of older runs**: a project whose run was written by an earlier version (its carving diagnostic has no
  `voxels_at_start`) no longer fails to load its results with a server error.
- **GLB files**: a GLB is read and written with Y up, as glTF specifies. A GLB exported from Blender or Rhino no longer
  loads lying on its side, and GLB results open upright in other programs.

### Added

- **The site's location (`latitude`, `longitude`, `time_zone`)**: three optional settings, all three or none (time zone in hours
  from UTC, standard time, -12 to 14 in quarter hours), that place the site. With them the sun (Sun hours, Simulate's sun hours,
  the Sun tool, the run summary's sunrise and sunset) and the sky (Solar energy, Solar heating, the typical building's weights)
  are computed there, and the weather file gives only the weather. With none, every result is what it was. The typed location
  takes the weather file's elevation when the project has a file. Sun hours and Simulate's sun hours run with a typed location
  and no weather file; Solar energy and Solar heating still need the file. In the app, Settings has a Location group:
  Latitude, Longitude, a Time zone estimated from the longitude (with a note to check it), the weather file with its
  distance from the site (a warning above 50 km), a switch "Use the weather file's location", a warning when the time zone
  differs from the file's, and North. Pasting "lat, lon" into Latitude fills both. The Settings button's tooltip begins with
  the location, a Sun hours run with neither a location nor a file says "Set the location in Settings to run Sun hours", and
  the southern-hemisphere notice follows the site's latitude. Removing the weather file while the location comes from it
  keeps that location as typed values. The Grasshopper components do not have the new settings.
- **View mode (`view`)**: keeps the view from the test surfaces toward regions you mark, such as the sea or a ridge. A region
  is an outline of bearing and altitude (`outline`, or `outlines` for several) in a config file; in the app it is a view
  feature. It has two threshold rules. The default, `view_from_height` (`view_from_height_m`, metres above
  the lowest test point, default 0), keeps every sight line of every test point at or above the height; the points below are
  not counted. It applies no score smoothing. The alternative, `view_kept` (default
  0.75), carves the least that keeps that share of the view an empty site leaves: one trace gives the view kept at every
  candidate cutoff, so there is no search, and the results show the share asked and the share reached. A view criterion
  applies no slope limit unless one is set, under either rule. Both rules report a curve of the view and the volume kept
  (`view.curve`). A region below the horizon takes `starts_at_m` and `level_m`, and the terrain stops rays. The run report
  gives the view kept in all, per region and by height, the test points with no view left and, under the height rule, the
  counted points. On the brownfield scene the height rule from 12 m keeps 54.4 % of the volume and 89.5 % of the view, and
  the share rule asking 75 % keeps 68.2 % and reaches 75.1 %; the carving step takes 2 to 3 s. The view kept on voxels differed by 0.0003 from the same measure on meshes on the test scene. In the app it is a
  seventh mode tile. Distant features belong to the project and are painted in the window Distant features (from Draw features in
  the criterion or the toolbar button): squares 2 degrees on a side, from 30 degrees below to 46 above the horizon, each drawn
  where a sight line from the eye meets a band around the model (the wall of a cylinder, its lower rows below the ground
  with a low eye), with the tools Look around, Paint, Erase, Box and By numbers and the tick box Include below the horizon (off
  unless a feature has squares there; turning it off takes those squares, one step of undo), which act where the pointer's line
  leaves the band and change only the selected feature (features do not overlap), undo and redo, a light grid and grey
  picture of what the middle of the site sees shown near the pointer, the compass ring on the ground, and the height the band
  is drawn for (by default the middle height of the test surfaces). A feature has a name, a colour and squares, and is taken
  as far away: every painted square counts from every test point unless the context or the terrain blocks it. A criterion
  ticks the features it keeps in view under Features to keep in
  view, and a change to a picked feature's squares puts it out of date, a rename or a colour does not. A
  criterion's view is weighted by solid angle over its picked features, so a small landmark belongs in a criterion of its
  own. The main view shows the band of the project's features, those not picked fainter, and after a run a switch, Features or Still seen, shades each
  square by how much of its direction the test points still see. The carving step offers Whole view and Share of the view. Under Whole view every test point counts unless a height is set under More
  carving settings (Count test points from); a height above 0 is said in the main view with the points it counts, and the
  3D view draws the test surfaces below it grey. The results show the view kept in all,
  per feature and by height, the chart How the view and the volume change, and the share before carving. See
  [Modes](docs/modes.md#view) and [the app's guide](docs/ui.md#a-views-criterion).
- **Views that existing buildings already hide**: `protect_hidden_views` (off by default), a setting of a view criterion.
  On, the context hides no sight line of that criterion; the terrain and `starts_at_m` still do. The view kept is then
  counted against the view with no building in the way. In the app it is the switch Protect hidden views. See
  [Modes](docs/modes.md#view).
- **Surfaces facing into the context**: in Inspect, a button finds the test surfaces of a file that lie on the context and face
  into it (their points are always shaded), draws them and stages their turns. It runs only when pressed.
- **Preparing geometry**: a docs page on what a file should look like before it is imported.
- **Develop workspace**: between Carve and Simulate, it trims the building massing to a floor area ratio, a plot coverage and
  a height limit, from vertical to spread, keeping the frontage or the interior, inside the carved envelope, and says what the
  rules permit, what the envelope holds and which limit binds. The plot area comes from drawn sites or is typed.
- **FAR beyond the envelope**: when the form is short of FAR, Develop draws in red the floors it would need beyond the carved
  envelope to reach FAR, within coverage and the height limit, and says their floor area (the shortfall). The room the form
  could still take in the envelope within coverage is drawn in green. The massing writes them to `outside.obj` and `room.obj`,
  and the panel's key gives the numbers.
- **Plot area**: without a typed value, FAR and coverage are read against the maximum volume's footprint; Develop offers a
  switch to type another value.
- **Develop panel**: in steps as Carve's (Rules, Massing), with Build massing pinned under them; FAR, coverage and height limit
  are plain number fields; the results are one table, and the view's legend names the three colours.
- **Rules per site**: with drawn sites, Develop applies FAR, coverage and height limit to all sites as one plot or to each site
  on its own area, with its own values (an All sites row types one value into every site); the results add a row per site.
- **Develop figures**: the table adds what the envelope holds within the rules and gives each floor area as FAR; a FAR meter
  draws the buildable form, the extra, the cut and the floors received against FAR, with the limit that keeps the form under it; the per-site table
  adds each site's extra and a block total, with bars of what the short sites miss, the extra of the others and what could
  move; the five steps from vertical to spread development are drawn as blocks with the same rules, with their floor area,
  storeys and coverage; the storeys as a section. Floor areas
  read as a share of what FAR permits by default, or as FAR or m² (a switch kept per browser). The massing build shows its
  progress, and a build longer than 30 s is noted by the button, as is a massing the settings have changed since.
- **Empty sites**: with the rules over all sites as one plot, Develop names a site the form leaves without a floor (the other
  sites took up the coverage or FAR first) and says what to change: rules per site, or the nearest step of vertical vs spread
  that leaves no site empty (`development.empty_sites`).
- **Transfer between sites**: with rules per site, a choice in the massing step moves what the sites short of FAR miss onto the
  extra of the sites that receive (all by default), drawn in orange (`received.obj`).

### Changed

- **Interface words**: one name per thing: maximum volume (not max volume), cutoff (not threshold or cut), carved voxels, flip
  (not turn), massing (not building massing), the five steps Most vertical, Vertical, Between, Spread, Most spread; a label
  inside a sentence keeps its acronyms ("floor area ratio (FAR)", was "(far)").
- **Sites table in a narrow panel**: each site's FAR (or permitted m²) under its name instead of a column of its own; a share
  keeps its % sign on the same line (no-break space). The unused silhouette widget of vertical vs spread is removed.
- **Vertical vs spread picked in Massing**: the five options are the picker; a click builds that option, and the massing
  reuses the other four from the build before (a brownfield of four sites 1.7 s instead of 4.2 s; `development.compared_key`). Rules hold
  only the regulations; Keep moved to Massing.
- **Develop, less repeated**: with a FAR the extra, cut and received are the meter's parts, not table rows; the five options
  show GFA under each block, storeys and coverage in its tooltip; Storeys starts folded.
- **Site, not plot; FAR**: Site area, Site coverage, % of site, All sites together; the floor area ratio is named FAR; about
  40 phrases reworded (help texts, hints, statuses), e.g. "Updates after", "Removes 30 % of the remaining volume", "Lower weight
  near edges".
- **Massing moved to Develop**: Carve's third step builds the envelope only, and its pinned button is **Build envelope**; new
  projects start with a 10 m grid module.
- **Files USC cannot read**: an upload in a format such as Rhino, SketchUp, IFC, DWG, STEP or a GIS format is refused with
  a message that names the format and says what to export instead.

## [0.12.3] - 2026-11-18

### Highlights

- **RTX 50-series cards**: the setup installs the PyTorch build that runs on them (CUDA 13.0, NVIDIA driver 580 or newer),
  and the app uses the CPU with a message, instead of failing, on a GPU its PyTorch has no code for.

### Fixed

- **RTX 50-series cards**: the PyTorch build the setup installed (CUDA 12.6) has no code for them (compute capability 12.0),
  so the app chose the GPU and failed at its first computation. The setup now installs the CUDA 13.0 build for GPUs of
  compute capability 10 or higher (NVIDIA driver 580 or newer), and runs a small computation on the GPU before it finishes.
  The app uses the CPU, with a message, when it finds a GPU its PyTorch has no code for.

## [0.12.2] - 2026-11-16

### Highlights

- **Solar energy and Solar heating work on every computer**: 0.12.0 and 0.12.1 needed a Radiance installation (Ladybug
  Tools) and stopped without one. Radiance's gendaymtx now comes with the packages; results are unchanged.

### Fixed

- **Solar energy and Solar heating on a computer without Radiance**: they stopped with "No Radiance installation was found",
  because the sky matrix ran Radiance's gendaymtx from an installed Ladybug Tools. It now runs the gendaymtx of the
  `pyradiance` package (BSD licence), installed with the other packages and checked against its hash. The weights are equal
  to the last digit to those of Ladybug Tools' Radiance. The setup now computes a small sky before it finishes, so a missing
  piece shows during setup.
- With a newer Radiance (version 6), Ladybug's reading of the sky matrix put each value in the next patch, which moved the
  sun 12 to 30° in azimuth. The output is now read up to the end of its header, whatever its length.

## [0.12.1] - 2026-11-16

### Highlights

- **CUDA with current NVIDIA drivers**: from driver 610 the Windows setup of 0.12.0 installed the CPU build of PyTorch. Run
  `setup-urbansolarcarver.bat` of this release in your folder again to switch to the CUDA build.
- **Install on Linux** from `UrbanSolarCarver-linux.tar.gz`, the same way as on Windows. It is new; please report problems.
- **Small downloads**: each release has an app zip (Windows) and an app archive (Linux) of about 1.3 MB.

### Install

- **Install on Linux from a release archive**: `UrbanSolarCarver-linux.tar.gz` holds `setup-urbansolarcarver.sh`, which
  works as the Windows setup does: a pinned uv, uv's own Python and hash-checked packages, everything in the folder, no root
  rights. It offers an entry in the applications menu. The CUDA build of PyTorch brings NVIDIA's libraries from pypi.org,
  checked against the new `install/requirements-linux-cuda-hashed.txt`. `start-urbansolarcarver.sh` no longer installs on its
  first run; it asks for the setup, as the Windows launcher does.
- **A small app zip for each release**: `UrbanSolarCarver-windows.zip` (about 1.3 MB) holds only what the Windows setup and
  the app need. The installation guide links to it in the latest release. `tools/build_app_zip.py` builds it from a tag; the
  release's source zip, which Zenodo archives, keeps every file.
- Notebook outputs no longer show the folder paths of the computer they were run on.
- **Fixed**: with NVIDIA driver 610 or newer the setup installed the CPU build of PyTorch. That driver's `nvidia-smi` prints
  "CUDA UMD Version" where older ones printed "CUDA Version"; both are read now.

## [0.12.0] - 2026-11-16

### Highlights

- **Install on Windows from a release zip**: extract it, run `setup-urbansolarcarver.bat`, then `start-urbansolarcarver.bat`.
  No Python, git or administrator rights needed; everything stays in the folder.
- **Sites as the input**: draw or import plots with a base and a max height, with holes and rectangles; draw context blocks
  and test surfaces on the ground, or pick test surfaces on the context. A new project starts with a short setup.
- **Simulate the resulting volumes**: a study accounts for the max volume, the envelope or the massing, and keeps its test
  points between runs.
- **Inspect checks the inputs before a run**: which way each test surface faces, the surfaces a run would leave out, and a
  prompt to check after the first test surface file.
- **Combined result** of the criteria, with the volume above a base height, and a corrected histogram for later criteria.

### Install

- **Install on Windows from the repository zip.** Unzip, double-click `setup-urbansolarcarver.bat`, then
  `start-urbansolarcarver.bat`: no Python, git or administrator rights needed. The setup downloads a pinned uv (its SHA-256 is in
  the script), uv's own Python 3.14, and the packages, each checked against `install/requirements-lock-hashed.txt` (new, written by
  `tools/write_lockfile.py --hashes`). Everything stays in the folder (`.runtime`, `.venv`); nothing on PATH or in the registry.
  The suggested folder is `%LOCALAPPDATA%\Programs\UrbanSolarCarver`, and the setup offers a desktop shortcut (default N).
  Before downloading it stops, saying why, when it was run from inside the zip, in a OneDrive folder, on a path too long for
  PyTorch, or with too little free disk space (about 7 GB with CUDA, 1.5 GB for the CPU build).
- **The Windows launcher runs only on the folder's environment.** Without `.venv` it says to run the setup; it no longer installs
  with a system Python or falls back to `~/.usc-venv`. Warp's compiled kernels go to `.runtime\cache\warp`.
- `setup_env.py` and the two lockfiles moved from the repository root to `install/`: run `python install/setup_env.py`.
- `setup_env.py --self-contained` (what the setup runs) keeps the venv and every cache in the folder, checks every package
  against its hash, and stops with a request to move the folder when its path is too long; the other routes are unchanged.

### Site

- **Draw test surfaces on the ground.** **Draw** in the Test surfaces box draws a flat surface on the ground (a square, a courtyard,
  a street) with the site editor, saved at once as a set; **Edit outline** edits it, with holes, and typing an elevation moves the
  whole surface. A set is still used by nothing until a criterion or study switches it on.
- **Rectangles in the site editor.** While a site, a hole or a context block is drawn, the bar offers **Polygon**, **Rectangle**
  (two opposite corners, sides along x and y) and **Tilted rectangle** (a first side from two clicks, then a click for the width).
  The pointer previews the rectangle with its size; clicks snap as in a polygon, and Shift holds the tilted side to 15° steps.
- **The same words in every box**: Add files is now **Import**, as in the Sites box; the Context box has **Draw** and **Import**, in the Sites box's order; the
  Test surfaces box has **Pick** (it said From context) and **Import**.
- **Draw context blocks.** Draw in the Context box draws an outline in the 3D view with the site editor and extrudes it
  to a height; blocks are listed beside the context files and joined into the context without changing any context file.
  Overlapping blocks are refused; touching ones are fine. The block rows follow the Sites table: a double click on the name renames,
  the height is a column, and a ⋯ menu holds Edit, Draw hole, Place on terrain and Remove. A click on a block in the 3D view edits
  it, also in projects whose maximum volume comes from files; where a site and a block are both under the click, the smaller one is
  edited.
- **The Sites table and the block rows scroll past five rows**, under a fixed column heading, and a row that starts being edited
  scrolls into view.

### Inspect

- **A prompt to check face directions after the first test surface file.** Under the Site step's Test surfaces box: **Open Inspect**
  opens Inspect with the file selected, **Not now** closes it. It is shown once per project (`project.json`
  `inspect_prompt_answered`, set by `POST /projects/{name}/inspect-prompt-answered`).
- **Surfaces a run leaves out, before the run.** A test surface file's summary in Inspect says how many of its surfaces are not
  flat or have no area, as in "3 of 43 surfaces are not flat: a run leaves them out.", and draws them in the error colour. It uses
  the run's own rule; a surface too small for the grid is still reported after the run, by the Skipped test surfaces layer.
- **Reading the files…** shows in the Geometries panel while Inspect reads the files the first time, so a large context file no
  longer leaves the panel empty for seconds.

### Settings

- **A rough time under Voxel size**: after a run, how long its scoring took on this computer, and at another voxel size an
  estimate scaled by the number of voxels.

### Simulate

- **Quicker results after a run.** A study that keeps its test points between runs now sends only the new values to the app,
  not its patches again: on Allatini (1.5 million points) 11.7 MB in place of 82.2 MB.

### Fixes

- **The histogram of a later criterion drew a carved part in its first bar.** In a chain, its score layer took every voxel of the
  maximum volume, so the voxels earlier criteria had removed counted as carved, with a score of 0 after score smoothing. They are
  now left out: a criterion's histogram, score points and "keeps about" preview cover only the voxels the criterion before it kept.
- **The 3D view froze once a set was drawn on the ground or picked on the context.** Their files keep double-precision corners
  (since the fix that keeps touching picked pieces apart), and the view handed those to WebGL as they were, so every frame failed:
  the scene stopped while only the editor outlines moved. The view now shifts them to its local origin and draws them as float32.
- **Inspect does not flip picked or drawn sets.** A set picked on the context is built again from its picks when the context
  changes, so a flip saved in Inspect was lost without a word. Its Flip buttons are now off, and the row says to pick the face again
  from the other side; a set drawn on the ground says it faces up.
- **Picked pieces that touch stay apart.** Two pieces of a picked set that shared an edge (two walls at a corner, a wall and
  its canopy) were read by the engine as one surface: the sampling skipped it as non-planar, so the criterion protected neither, and
  on single-sheet context one piece could turn to agree with the other. Each piece now keeps corners of its own with its normal.
  Picked sets stored before are built again once when the project is opened, which puts the criteria that use them out of date.
- **Rename and Reset ask about turns not saved in Inspect** first, as leaving Inspect does: both open the project afresh, which
  dropped them.
- **A broken file no longer blocks Save and Restore in Inspect**: a context or terrain file that cannot be read only refuses a save
  of that file.
- **Two criteria named after the same mode** read apart in the Criteria summary: by their whole name, numbered if that is shared too.
- **A criterion card no longer stays on "Running"** when the run summary cannot be read after a run (it waited for a summary that
  differed, and the first run's stays empty).
- **Envelope and massing shows the base volume**, so the built mass reads against the base level.
- **The install guide gives the Python versions the installer accepts**: 3.12 or newer (it said 3.10), and 3.12 to 3.14 for the
  tested versions. A new section says how long a run takes without an NVIDIA GPU, with the bundled examples timed on both.
- **A copy of a copy is "*name* copy 2"**, not "*name* copy copy", for criteria and studies; a second copy of the same one counts on.
- **Simulation warnings name their study**, as the progress does, since one run can simulate several studies.
- **Leaving Inspect during a restore** says "A restore is under way.", not that a save is.
- **The eighth criterion colour** is a dark red (`#8B2F3C`) instead of a grey close to the context's. A criterion keeps the colour
  it was given, so only new criteria take it.
- The workspace tests no longer print "document is not defined" after they finish: one test opened three workspaces without
  closing the first two.

### Criteria

- **Combined result.** The line under the criteria cards reads "Combined result: kept 26 % of the maximum volume" and, with a base
  height, adds the volume of it above the base height (then also with one criterion, as "Result: ..."). A criterion's card gives
  only the share of the obstruction it removes; the base volumes and the note about a base holding much obstruction are gone.
- The top bar shows the app symbol before "Urban Solar Carver", now written as three words. The test surfaces hint ends with
  "Flat surfaces only." The Settings window no longer opens with "These settings apply to every criterion…", and what the
  carving switch does moved into its info "i".
- **The Site step's boxes describe what they expect only while empty.** Once a box lists files (or sites), its description goes.
  Shorter texts for Context ("Existing urban context, such as current buildings and trees that stay in place."), Test surfaces
  and Sites ("Plots to generate maximum developable volumes.").
- **The criterion that holds the run is easy to find.** When Run analysis waits for another criterion's test surfaces, **Open *name*** beside
  the reason shows that criterion with its Test surfaces open, and its card's status line carries a warning sign.

### Inputs

- **Holes in sites.** A site may have holes, closed outlines strictly inside it (a courtyard): the maximum volume and the base
  volume leave them out from the ground to the top. **Draw hole** in a site's editor draws a hole, and an outline nested inside
  another in an imported DXF or OBJ file becomes its hole; holes are edited with the outline and have Delete hole. Sites may no
  longer overlap or lie inside one another: such a change is refused, and an import leaves the overlapping outline out. Overlaps
  a project already has are warned about, and a site lying inside another has Make a hole of.
  Engine: `Site.holes` in `sites.py`.
- **Site step wording.** Every box says in a line what geometry it expects, filled or empty. "Existing surroundings" is
  now **Context** everywhere in the app (the box, From context, the Settings group, the layer). A file row shows its name
  only; its triangle count and, for a test surface set, who uses it are in the remove button's tooltip. The drop line
  reads "You can also drag files onto this box.", and the Sites box no longer repeats the heights set for all sites.
  The boxes come in the order Context, Test surfaces, Terrain, Sites, so the context and the test surfaces picked on it
  come before the site is drawn.
- **No building massing legend.** The 3D view no longer shows the "Building massing, by storey" legend with its
  numbered storey swatches; the massing keeps its storey colours.
- **A removed file is kept.** Removing a file in the Site step (maximum volume, surroundings, terrain, weather, test
  surfaces) takes it out of the project and its calculations; the stored copy moves to `inputs/removed/<role>/` in the
  project folder instead of being deleted, so a removal by mistake is undone by adding the file again. Right after a removal the box offers **Undo**; under the
  boxes, a line says how many removed files are kept, with **Show** to open the folder.
- **A site as the input.** A project makes its maximum volume from mesh files or from **sites**, chosen with two tiles in
  Inputs: closed outlines drawn in the 3D view, each with its own height. The vertices carry the ground's elevation (typed
  after drawing); the ground inside is a smooth membrane on the boundary, and the top is flat at the lowest vertex plus the
  height. Drawing snaps to the first point and to other sites, Shift holds 15 degree steps; vertices are dragged, added on an
  edge and removed; Ctrl+Z undoes. The engine module `sites.py` builds the volume; carving is unchanged.
- Service: `GET`/`PUT /projects/{name}/sites`, `PUT /projects/{name}/max-volume-source`, `GET /projects/{name}/max-volume`.
- **Base height and max height.** A base height keeps everything below it: no criterion carves there, and the carving decides
  only the volume between the base and the max height, so a result reads as what can be built above the current or
  permissible height. In Settings › Heights each height is Global or set per site (a new project starts Global, base 0 m, max 50 m); a mesh maximum volume takes a
  base height as one level above its lowest point. A criterion's card gives the volume kept and the volume built above it. A
  base height change re-runs the carving only.
- Simulate: a study can account for the **Base volume** while the project has a base height (`CheckSettings.geometry`
  `base_volume`, the request's `base_volume_path`).
- 3D view: panning moves the picture and no longer the orbit point, which stays at the compass ring's centre.
- **Test surfaces are sets of the project, in the Site step.** The Site step's **Test surfaces** box lists every set (a file added,
  or faces picked on the surroundings) with the criteria and studies that use it; a criterion's Test surfaces section is one switch
  per set, which replaces its own upload and "Use a file from another criterion". A set stays until it is removed from the box, and
  one in use cannot be removed (`POST`/`DELETE /projects/{name}/inputs/test_surfaces`, `InputFileInfo.used_by`). Run reasons read
  "Choose test surfaces for *name*".
- **Test surfaces picked on the surroundings.** **From surroundings** in the Site step's Test surfaces box picks whole flat faces of
  the surroundings in the view and stores them as a set (`POST /projects/{name}/surface-sets/picked`), turned to face the side they
  were clicked from. Picked sets keep their picks (**Edit picks**) and are built again when the surroundings change. Every set is
  shown by a name, which **Rename** changes (`PUT .../surface-sets/{file}/name`).
- **Update the carving as I change its settings** moved from each criterion's Carving rule to Settings > Carving, kept in
  the project (`project.json` `carving_updates_itself`, `PUT /projects/{name}/carving-updates`) instead of the browser. The
  view's Out of date stamp in Carve has the run that brings the results up to date (Update carving or Run analysis); it never
  runs studies.
- **Rays per sky patch is a project setting**, in Settings under More detail settings, shared by every criterion and the
  studies (engine: `chain_config.SHARED_MODE_SETTINGS`; a chain file sets it at the top level). A project that kept it per
  criterion takes the value of its first criterion that is on.
- Simulate: a study on the base volume of a project whose base height was set back to 0 says it waits ("Set a base height in
  Settings") at once, also when the change was made in Settings while Simulate was open, and its Account for choice says so.
- **Inputs is now the Site step**, and holds the site's geometry only: the weather file moved to Settings, in a **Location**
  group with North direction. A missing weather file says "Add a weather file in Settings to run ..." with **Open settings**.
  The Settings button's tooltip names the weather file's location.
- **Set up the project.** Create project opens a three-page setup window: Location (weather file and north), the site's way in
  (Sites or Maximum volume) and Heights. Start opens the Site step, drawing the first site after Sites; Skip setup closes it.
- **Importing sites.** **Import** in the Sites box reads the closed polylines of a DXF or OBJ file (2D or 3D, in blocks,
  in the drawing's units) as sites. Elevations are taken relative to the file's lowest vertex and placed at the level drawn
  sites start at, so survey elevations do not move the model. A window shows what was found and left out before anything is
  added. An imported site keeps its original outline (**Restore original**). **Place on terrain** sets a site's vertices to
  the terrain's height below them. The draw button reads **Draw**. Engine: `outlines.py` (new dependency `ezdxf`). Service:
  `POST /projects/{name}/outlines`, `POST /projects/{name}/terrain-heights`, `SiteJson.original`.
- **DXF mesh inputs.** Every mesh input (maximum volume, surroundings, terrain, test and study surfaces) takes DXF files:
  `3DFACE`, polyface and polygon-mesh polylines and `MESH` entities, in the drawing's units (`io.load_mesh`).
- Input boxes: the action (Add files, Replace, Draw) is at the right of the title in every box, empty or not; "Optional"
  is a muted line under the title in place of "(optional)" and "Required". The box of drawn sites is titled **Sites**.
- Engine: `kept_volume_path`, a shared setting read by thresholding: the voxels inside the mesh are kept, and the threshold
  and `carve_fraction` act on the other voxels. Service: `PUT /projects/{name}/heights`.

### Simulate

- **Simulate the resulting volumes.** A study accounts for one geometry (**Account for**: nothing, the max volume, the
  envelope or the massing) and can simulate its own facades and roofs, beside the context, the ground and its files, so
  you see how much sun or sky the new building gets. Faces that face down or that another part covers (the top of a floor
  under the next) are left out; a smoothed envelope is sampled triangle by triangle.
- The result card gives the building's points a block of their own, with a table by facing (roofs, north, east, south,
  west) in a fold; the card minimises to its title.
- Each study traces its geometry and the no-build case, not every geometry: the **Geometry bar** and **Difference** are
  gone. Make two studies (**Duplicate study**) to compare two geometries. A study no longer goes out of date when another
  geometry is rebuilt.
- The **ground** a study samples is a disc on the compass circle, not a square around the max volume.
- A study has its own test point **spacing** (More settings), following Carve's until you type one.
- The study's surfaces are one list of switches: its geometry, **Context**, **Terrain** or **Ground**, and each of the
  project's test surface files. A study no longer takes uploads of its own, and switching a file off or deleting a study
  leaves the file in the project.
- By value the colours end by default at the 99th percentile of the values, not the highest one.
- An out-of-date study is drawn in grey, not in muted colours.
- **Faster studies.** A study keeps its test points between runs while its surfaces and spacing are the same (a one-day sun
  hours run on 1.5 million points: 7.5 s to 0.6 s), and writes its values uncompressed. Sun hours have a **Quick count**:
  the sun on every n-th day, at most about 240 positions (seven months in about a second).
- **The sun tool** moved from Simulate's Sun panel to a button in the view's toolbar, in Carve, Simulate and Inspect. It
  shows the sun path and the shadows at a time; the view's count of hours in shade is gone (a Sun hours study replaces it).

### Carve

- **Settings** in the top bar opens the project settings: north, Account for context blocking, the voxel size with its
  grid, and the rays per batch. The **Site and grid** step is gone, so Carve has four steps. The button shows a red **!**
  while one of these settings is to fix, and Run analysis (in Criteria) names Settings with an **Open settings** button.
- Without surroundings or terrain, Account for context blocking is shown greyed out with what to add, not hidden.

### Fixed

- The orbit point stays in the middle of the free part of the view when the window is resized or a panel opens, closes or
  changes size (another workspace). It used to keep the place it had at the last framing, so the camera seemed to turn
  about a point off centre, by up to half the panel's width.

## [0.11.0] - 2026-11-07

### Highlights

- **North turns the sky of irradiance and Solar heating.** In 0.10.0 a North other than 0 left their sky unturned.
- **Python 3.12 or newer, with new packages**: torch 2.14.1, Warp 1.19, numpy 2.5, trimesh 5.2, tested on Python 3.14.
  The results of the examples are unchanged. `setup_env.py` now installs these tested versions by default.
- **Scores count the angle of incidence** in irradiance and Solar heating, and the typical building's room **runs free**
  (no heating or cooling; the sun counts by the degree-hours it removes below a comfort band).
- **App**: the mode is chosen once per criterion, warnings in plain words with a link to their setting, skipped test
  surfaces drawn in the 3D view, typed dates in the analysis period, the camera orbits the compass ring's centre,
  Inspect's panel is named Geometries, and many smaller fixes.

### Upgrading from 0.10.0

- Python 3.10 and 3.11 are no longer supported: install Python 3.12 or newer and run `setup_env.py` again.
- Irradiance and Solar heating scores fall to about 58 to 67 % of before, so a numeric threshold of these modes carves
  less; a carve fraction is barely affected. Typical building weights are calculated again on the next run.
- Projects whose North is not 0 that used irradiance or Solar heating are not marked out of date: run them again.
- Projects made with development builds before 0.10.0 no longer open as chains; recreate them.
- Grasshopper: USC_ZoneOperation has three new inputs (`free_running`, `vent_above`, `vent_ach`); run USC_SyncCanvas.

The full list of changes is in the CHANGELOG at the v0.11.0 tag:
https://github.com/avarth/UrbanSolarCarver/blob/v0.11.0/CHANGELOG.md

### Added

- **Skipped test surfaces** in the 3D view: the Layers menu draws the surfaces a run left out and says why ("8 of 43
  surfaces not protected: 8 not flat"); `GET .../run/skipped-surfaces`.
- **Windows with an altitude** in an explicit archetype (90 for a skylight); weights file schema version 2.
- **Progress of Calculate** in the typical building window, and in a run that calculates the weights first.
- **The model of the simulated weights** in the docs: the 5R1C equations, the archetype rules, the attribution and the
  weights file's format.
- **`setup_env.py` installs the tested versions** from `requirements-lock.txt` (`--latest` takes the newest).
- For developers: import rules checked by import-linter and dependency-cruiser, drawn by `tools/draw_maps.py`; ESLint for
  the app; Ruff in the tests; `tools/check_references.py` and `tools/repo_state.py`.

### Changed

- **Python 3.12 or newer, and new package versions**: torch 2.14.1, Warp 1.19, numpy 2.5, trimesh 5.2, tested on
  Python 3.14. The results of the examples are unchanged.
- **The typical building runs free**: no heating or cooling; the sun counts by the degree-hours it removes below a
  comfort band (benefit) and adds above it (harm), with windows opened for natural ventilation. `conditioned` stays the
  engine's default. Grasshopper's USC_Archetype and USC_ZoneOperation follow.
- **Irradiance and benefit rays count the angle of incidence** to their test surface, as Simulate does. Scores fall to
  about 58 to 67 % of before, so a numeric threshold carves less.
- **One averaged room values the sun for every facade**: the rooms per facade direction are removed.
- **The app**:
  - the mode is chosen once: a new project shows the mode tiles when Criteria opens, and a criterion's Mode section is gone;
  - Solar time-based is named Sun hours and Solar usefulness Solar heating (engine names unchanged); Bliss constant,
    Detailed statistics and Drop mesh fragments left the app, the engine keeps them;
  - warnings of a run in plain words with a link to their setting, the engine's wording folded under them;
  - the balance temperature has one handle while summer overheating is not subtracted;
  - dates and hours of the analysis period can be typed in their bubbles, and the period counts its days and hours;
  - one orbit about the compass ring's centre in every workspace;
  - Inspect's panel is named Geometries, and saving turned surfaces says which criteria went out of date;
  - fewer numbers on the carving; the last run's time in the top bar; clearer labels and help.
- The simulated weights take about 4 s instead of 7 s, with the same numbers.

### Removed

- Support for projects of development builds before 0.10.0.
- The service routes `POST /projects/{name}/carve-further` and `PUT /projects/{name}/config`, the `criterion` query of
  `GET /projects/{name}`, and test surfaces as a project input (they go to a criterion or a study).
- The settings `score_rule` and a typical building's `by_direction`, now refused on read.

### Fixed

- **North now turns the sky of irradiance and benefit**: every `north_deg` used to get the sky of north 0. Run projects
  with a North other than 0 again.
- A NaN score no longer carves its neighbours through the score smoothing.
- A cancelled or failed run keeps the criteria it finished.
- Flat test surfaces with sliver triangles are sampled.
- A result file that is gone, or cannot be read, says so and makes its stage missing, in place of an empty layer or a
  stuck project.
- Simulate: patches drawn in the wrong place on some turned panels, stripes with the test surfaces shown, legend ends
  that could meet, a colour range kept after the study settings changed.
- A chain run of preprocessing alone that leaves the last criterion out no longer fails; a criterion turned back on
  shows its result again; `carve_above_applied` is false with nothing left to decide.
- The New building example's roofs no longer have a bottom.
- The Criteria bar offers only the run the project needs; the browser tab has an icon.

## [0.10.0] - 2026-10-30

### Highlights

- **Browser app** (`usc ui`): projects with their inputs, a Carve workspace (criteria, carving rule with a histogram,
  envelope and building massing, export), a Simulate workspace (studies of sun hours, irradiance, daylight and useful
  solar gains on any test surfaces, the sky dome, a Sun panel with sun paths, shadows and hours in shade) and an Inspect
  workspace (input files, face normals, turning faces). Light and dark themes.
- **Chained carvings**: several criteria, each with its own test surfaces and mode, carved one after another.
- **Context and terrain**: existing surroundings and the ground block sun and sky in every mode and client.
- **Energy-weighted Solar usefulness**: hours weighted by what their sun saves a typical building in heating, from a
  simple hourly model of one room; a library of typical buildings with example buildings.
- **Building massing** on floor plates, also on sloped ground.
- **Sky sampling**: several jittered rays per sky patch (`rays_per_patch`), removing banding far from the test surfaces.
- **Time basis** for time-based mode: standard, daylight saving or solar time.
- **Test point access evaluation** in the Python API; cold period preset from the weather file; scores in kWh or m².

The full list of changes is in the CHANGELOG at the v0.10.0 tag:
https://github.com/avarth/UrbanSolarCarver/blob/v0.10.0/CHANGELOG.md

### Added

- **Browser app** (`usc ui`; `--port`, `--projects-folder`, `--no-browser`, `--device`), the optional `ui` extra that
  `setup_env.py` installs unless `--no-ui` is given; `start-urbansolarcarver.bat` and `.sh` start it. The service
  listens on `127.0.0.1` with a per-launch token. A project is a folder under `~/UrbanSolarCarver/projects` (by
  default) with `inputs/`, `project.json`, `run/` and a `config.yaml` that `usc run -c` runs. Typical buildings are kept
  in `~/.urbansolarcarver/typical_buildings/`. See [Browser UI](docs/ui.md).
- **Chained carvings.** A config with a `criteria:` list carves criteria one after the other on one grid, each with its
  own mode, test surfaces, mode settings and carving rule; each decides only among the voxels the one before kept.
  - `usc run -c chain.yaml` and `run_chain(chain, out_dir, produce, start_from, context)` write
    `<out>/criteria/<id>/preprocessing` and `.../thresholding`, then `<out>/exporting` and `<out>/massing`.
    `load_config` refuses a chain file; `load_chain` and `ChainConfig` are in `chain_config.py`.
  - One step at a time: `thresholding(..., after=...)`, `usc thresholding --after <folder or manifest>`, and the `after`
    input of USC_ThresholdStage.
- **Context and terrain** (`context_path`, `terrain_path`): context removes the voxel columns it overlaps, terrain the
  voxels below the ground, and rays that hit either are dropped before scoring (`context_blocks_rays`, default on).
  Also on USC_Preprocess, USC_RunPipeline and USC_RaySettings.
- **Floor-plate massing**, stage 4 (`usc massing`, USC_Massing, USC_MassingSettings): floors of square modules
  (`ground_floor_height` 5 m, `floor_height` 3 m, `min_plate_dimension` 3 m, `plate_tolerance` 0.2, `plate_stacking`),
  written as `plates.json`, `plates.obj` and the plates in `final_mesh_format`.
- **Simulated weights for benefit mode.** `usc simulate-weights` and `generate_simulated_weights` run an ISO 13790
  simple hourly (5R1C) model of an archetype (`usc archetype`, `configs/archetype_example.yaml`) and write
  `simulated_weights.json` with hourly `benefit[t]` and `harm[t]`. Benefit mode reads it with `simulated_weights_path`
  in place of the balance rule. Grasshopper: USC_Archetype, five USC_Zone* feeders, USC_SimulateWeights. Tutorial 5.
- **New settings.** `rays_per_patch` (1, 4, 9 or 16) in the weighted modes. `time_basis: standard | daylight_saving |
  solar` for `time-based`. `edge_taper` (weighted modes) and `min_sky_elevation_deg` (`radiative_cooling`). `threshold`
  also takes `{method, value}` (`carve_fraction`, `headtail`, `cutoff`), `analysis_period` one Ladybug mapping.
- **Python API.** `run_pipeline(config, out_dir, produce=("exporting",), start_from="preprocessing", context=None)`
  returns a `PipelineResult`; `build_config(values)`; errors derived from `UrbanSolarCarverError` (`ConfigError`,
  `InputError`, `StageChainError`, `RunCancelled`); a `RunContext` with progress, `cancel()` and issues that replace
  `warnings.warn`; `test_point_access_evaluation`, `urbansolarcarver.cold_period` and `urbansolarcarver.grid_planning`.
- **CLI and daemon.** `usc run --produce` and `--start-from`, `usc warmup [-d cpu|cuda]`, the daemon's `run` and
  `simulate_weights` requests, a session cache kept between daemon commands (1 GiB). Thresholding writes
  `scores_compared_with_cutoff.npy`. A Golden, CO EPW ships in `examples/weather/`; USC_SyncCanvas updates a canvas.

### Changed

- **Weighted-mode scores are in physical units (results change).** `irradiance` and `benefit` in kWh (they were
  labelled Wh/m²), `daylight` and `radiative_cooling` in m² of hidden sky, `time-based` in m²·h (it was a ray count).
  A numeric `threshold` must be chosen again: at 0.5 m spacing an earlier `irradiance` score is 4 times the new one,
  `daylight` about 17 times. `carve_fraction` and `headtail` do not depend on the scale.
- **New defaults (results change).** `grid_step` unset samples at half the voxel size (was 1.0 m; a run takes about
  twice as long). `rays_per_patch` 4 (`1` gives earlier scores). `sun_steps_per_hour` 12 (the sun was sampled hourly).
  `ray_length` 3000 m (was 300 m). `carve_above` `true` (was `false`). `balance_temperature` 15 °C (was 20).
- **Thresholding (results change).** Rules and retention count occupied voxels only (empty cells held 60-80 % of the
  score mass). `carve_fraction` counts what `carve_above` removes: 0.4 before is about 0.55 now. `carve_above` ignores
  empty cells and no longer refills short runs. The new `max_slope_deg` (75 degrees in the weighted modes, `90` off) caps
  each column's rise over its neighbours.
- **Ray rules (results change, all modes).** A voxel obstructs a test surface only when wholly in front of it, and a
  surface no longer counts the boundary voxels of its own mass. `tilted_plane` removes all mass above the plane, not a
  band, and turns the plane around convex corners. On the CPU the same Warp kernel as on CUDA runs (the old marcher
  skipped up to about 37 % of voxels; `full_blocks` daylight 101 s to 5.8 s, score +61 %).
- **Benefit mode (results change).** The weights are the irradiance of the hours below `balance_temperature -
  balance_offset` (they were Ladybug's benefit minus harm, clipped at zero); `include_harm: true` subtracts hot hours.
  `balance_offset` must be `>= 0`.
- **Stage chain.** Manifests carry `run_id` and `upstream_run_id` in place of `hash` and `upstream_hash`; a stage whose
  upstream is missing or from another run raises `StageChainError`. `PreprocessingResult.hash` and
  `ThresholdingResult.hash` are `run_id`, `ThresholdingResult.upstream` is `upstream_run_id`. Manifest paths are
  relative, so run folders can be moved. A stage deletes its old outputs first; a config whose `mode` differs from the
  run's raises `StageChainError`.
- **Errors and modules.** Some `FileNotFoundError` and `RuntimeError` are now `InputError`, `StageChainError` or
  `ConfigError` (`ValueError` subclasses); `load_mesh` raises `InputError`. `grid.py` is split into
  `surface_sampling.py`, `voxelization.py` and `meshing.py`, `raytracer.py` into `warp_kernels.py` and
  `ray_tracing.py`.
- **Diagnostics keys.** `voxels_carved` is `voxels_retained`, `voxels_total` is `voxels_occupied`,
  `normalized_score_stats` is `occupied_score_stats`, `upstream_hash` is `upstream_run_id`; `threshold_method` reports
  `cutoff` for `numeric`. The `diagnostics` flag, unused before, now adds the detailed score statistics (median, standard
  deviation, percentiles).
- **Relative paths** in a YAML resolve against its folder, not the working directory (USC_Config: the `.gh` file).
- **Grasshopper.** Stage components send the daemon's `run` command and read their upstream from `<out_dir>/<stage>`;
  issues show as warnings; daemon calls time out; geometry passes in double precision; all `.ghuser` files are rebuilt.
- **Speed.** Full pipeline on a 306³ grid (daylight, CPU) 112 s to about 34 s; sky weights and EPW files are cached.

### Removed

- `ground_reflectance` (it never affected results; a config with it fails validation), `configs/user_config.yaml` and
  the dotted `a.b=c` override form.
- The `cuda` extra, the daemon's `--authkey` option and USC_RunPipeline's subprocess fallback.
- The fixed-step fallback tracer: without a working Warp the carvers raise `WarpBackendUnavailableError`.

### Fixed

- **Georeferenced coordinates** keep float64 precision through preprocessing, PLY and GLB export (float32 rounded to
  about 0.5 m at UTM northings).
- **`north_deg`** is honoured by `time-based` and `tilted_plane`.
- **Carving and export.** `headtail` follows Jiang (2013) (its stop rule was inverted); `carve_above` set on USC_Threshold
  had no effect; the trimesh voxelizer placed the grid half a voxel off; the smoothed mesher no longer
  binarizes the SDF or shrinks the mesh.
- **Runs.** Two sky matrices of one weather file no longer read each other's file; a client can no longer stop the
  daemon; the grid size limit is checked before allocation; `setup_env.py` maps CUDA 13 drivers to CUDA wheels.

### Upgrading from 0.9.0

- **Re-run every run folder from preprocessing.** 0.9.0 manifests have no `run_id`, and thresholding, exporting and
  massing refuse them with a `StageChainError` naming the stage to re-run.
- **Expect different results** in every mode. Choose numeric thresholds of the weighted modes again; raise
  `carve_fraction` for a result like 0.9.0's. Set `rays_per_patch: 1` to compare scores, `carve_above: false` to keep
  floating mass.
- **Configs:** remove `ground_reflectance` and dotted overrides; check relative paths and `balance_temperature`.
- **Python:** `result.export_path` is `result.exporting.export_path`; `.hash` is `run_id`; imports from
  `urbansolarcarver.grid` and `urbansolarcarver.raytracer` move; rename the diagnostics keys you read.
- **Install:** drop the `cuda` extra; add `ui` for the browser app; refresh an editable install with
  `pip install -e . --no-deps`.
- **Grasshopper:** restart the daemon (an old one answers "Unknown command: 'run'"), then run USC_SyncCanvas.

## [0.9.0] - 2026-04-02

First public beta release.

### Added

- **3-stage pipeline**: preprocessing (voxelise, ray-cast) → thresholding (score ranking, carve fraction) → exporting (mesh reconstruction)
- **6 analysis modes**: time-based, irradiance, benefit (heating/cooling), daylight (CIE overcast), tilted-plane, radiative-cooling (experimental)
- **GPU acceleration**: NVIDIA Warp ray tracer with automatic CPU fallback
- **Thresholding strategies**: `carve_fraction` (direct), `headtail` (automatic heavy-tail detection), numeric threshold
- **Score smoothing**: optional Gaussian smoothing with auto-default sigma (1.1× voxel size)
- **Carve-above column post-processing**: remove structurally implausible floating mass above carved zones, with configurable `min_consecutive` sensitivity threshold
- **Connected-component filtering**: `min_voxels` parameter removes small isolated fragments
- **Multi-format mesh export**: PLY, OBJ, STL, GLB output via trimesh
- **Run report**: automatic `run_report.md` summarising every pipeline run
- **Diagnostic outputs**: score histograms, sky-patch hemisphere plots, config snapshots, step timings
- **CLI** with two entry points (`usc`, `urbansolarcarver`): `run`, `validate`, `info`, `list-modes` commands
- **Python API**: `preprocess()`, `threshold()`, `export()` for decomposed workflows
- **Grasshopper integration**: 17 GHPython components for Rhino 8
- **Configuration**: single YAML file with Pydantic v2 validation (`extra='forbid'`)
- **Memory guard**: rejects grids exceeding 500 million voxels
- **Mode registry**: single source of truth for mode definitions and parameter requirements
- **5 tutorial notebooks**: quick start, mode comparison, threshold tuning, Grasshopper bridge, advanced post-processing
- **Reference YAML**: fully commented `REFERENCE_all_options.yaml` with all configuration fields

### Notes

- `radiative_cooling` mode is marked experimental (clear-sky only, horizontal surfaces)
- GPU (`[cuda]` extra) is recommended for grids above ~100³ but not required
- Requires Python >= 3.9
