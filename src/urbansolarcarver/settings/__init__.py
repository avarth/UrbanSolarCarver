"""The settings of a run: what they are, how they are read and checked.

- load_config.py: read a YAML config, apply changes and check it.
- pydantic_schemas.py: every setting with its type, limits and default, and the
  manifests of the stages.
- chain_config.py: a config with several criteria that are carved in sequence.
- stage_settings.py: the settings that each stage reads.
- check_settings.py: the settings and metrics of a Simulate study.
- mode_registry.py: the inputs, units and settings of each carving mode.
- archetype_defaults.py: the default values of the typical building.
- grid_planning.py: the size of the voxel grid, before memory is taken for it.
- site_location.py: a latitude, longitude and time zone typed for the site.
- view_regions.py: painted regions of view, divided into small cells.
- weather_file.py: read an EPW weather file, once for each unchanged file.
"""
