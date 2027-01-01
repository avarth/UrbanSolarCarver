"""Settings of a run and of a study, and how they are read and checked.

- load_config.py: read a YAML config, apply overrides and check it.
- pydantic_schemas.py: every setting of a run with its type, limits and default,
  and the manifests of the stages.
- chain_config.py: read a config with several criteria.
- stage_settings.py: the settings that each stage reads.
- check_settings.py: the metrics and settings of a study in Simulate.
- mode_registry.py: the inputs, units and settings of each carving mode.
- archetype_defaults.py: default values of the room in the simulated weights.
- grid_planning.py: the size of the voxel grid, before memory is taken for it.
- site_location.py: a location that the user typed for the site.
- view_regions.py: view regions, divided into small cells.
- weather_file.py: read an EPW weather file, and keep it for later calls.
"""
