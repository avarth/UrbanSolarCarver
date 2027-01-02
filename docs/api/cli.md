# CLI

Command-line interface built with Typer, installed as `urbansolarcarver` and its short alias `usc`. Runs what the Python API runs, from a YAML config, a chain file or the `config.yaml` of a project made in the browser app: all criteria, exporting and massing. It also runs a project's Simulate studies, checks configs, lists the settings, builds simulated weights and opens the browser app. Setting up studies, drawing and the project report are in the browser app only.

```bash
# Run the whole pipeline
urbansolarcarver run -c config.yaml

# Produce the floor plates too, or reuse the scores and re-threshold
urbansolarcarver run -c config.yaml --produce exporting --produce massing
urbansolarcarver run -c config.yaml --start-from thresholding -o performance_kept=0.8

# Run pipeline stages
urbansolarcarver preprocessing -c config.yaml
urbansolarcarver thresholding  -c config.yaml -f outputs/preprocessing/manifest.json
urbansolarcarver exporting     -c config.yaml -f outputs/thresholding/manifest.json

# Rebuild a project's envelope and massing, then run its Simulate studies
urbansolarcarver run -c my_project/config.yaml --produce exporting --produce massing
urbansolarcarver simulate my_project
urbansolarcarver simulate my_project --study "Daylight of the houses, after"

# Override any config value on the fly
urbansolarcarver preprocessing -c config.yaml -o voxel_size=0.5 -o mode=irradiance

# Check a config without running anything
urbansolarcarver validate -c config.yaml

# Build and validate a building archetype (prints derived areas)
urbansolarcarver archetype -o my_building.yaml -s width=12 -s wwr_south=0.4 -s mass_class=heavy

# Generate simulated benefit weights (writes simulated_weights.json + .png preview)
urbansolarcarver simulate-weights -e weather.epw -a my_building.yaml

# List the config parameters (optionally --mode benefit or --search threshold)
urbansolarcarver schema

# Precompile the Warp kernels
urbansolarcarver warmup

# Open the browser app
urbansolarcarver ui
```

Without `-f`, `thresholding`, `exporting` and `massing` look for the previous stage's `manifest.json` under the config's `out_dir`.

`run` takes `--produce` (repeatable; `preprocessing`, `thresholding`, `exporting` or `massing`; default `exporting`) and runs the stages those need. `--start-from` (default `preprocessing`) skips the stages before it and reads their output from `<out>/<stage>`.

`run` and `thresholding` print the performance a criterion keeps on its test surfaces, as a share of the empty site, beside the share required, and say so when it is already reached and nothing had to be carved. A chain has one line per criterion. Views, sun hours and the angle rule are not measured this way and print none.

`simulate` takes the folder of a project made in the browser app and runs the studies that have no result or one out of date, with the same settings and the same results as the app's **Simulate**. It then prints the figures of every study's result card: the mean with nothing on the site, with the maximum volume and with what the study has on the site, and the reduction against the empty site. `--study` (repeatable) takes a study's name or number. A study on the envelope or the massing uses the one in the project's `run` folder, even when the settings have changed since it was built. Results go to `simulate/<number>` in the project, where the app reads them. The command exits with 1 when a study has no result to show, and says why. It needs the `ui` extra. Do not run it while the app is running something in the same project.

To run many variants in one process, without loading the engine each time, call `run_pipeline` or `run_chain` in Python inside one `with CarverSession():` (see [Session](session.md)).

Issues noticed during a command (settings the mode ignores, nothing carved, ...) print after the result under `Issues:` as `stage: code: message`, and for a criterion of a chain as `criterion <id> (<stage>): code: message`. An issue about the settings has no stage. A package error (an invalid config, an unusable input file, a missing or stale upstream output) prints `Error: <message>` and exits with 1, without a traceback.

::: urbansolarcarver.carver_cli
