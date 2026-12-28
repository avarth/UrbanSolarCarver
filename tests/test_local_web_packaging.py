"""What the package carries for the local web app: the example projects, which must stay copies of examples/, the built front-end, which must match app/, and the settings form's presentation file, which must match the engine's config."""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from urbansolarcarver.local_web_service.project_pictures import EXAMPLE_PICTURE_FILE_NAME
from urbansolarcarver.local_web_service.projects import SERVICE_OWNED_SETTINGS
from urbansolarcarver.mode_registry import MODES
from urbansolarcarver.pydantic_schemas import UserConfig
from urbansolarcarver.stage_settings import (
    ExportingSettings, MassingSettings, PreprocessingSettings, RunOptions, ThresholdingSettings,
)

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_FOLDER = REPOSITORY_ROOT / "src" / "urbansolarcarver"
EXAMPLE_PROJECTS_FOLDER = PACKAGE_FOLDER / "example_projects"
WEATHER_FILE_NAME = "USA_CO_Golden-NREL.724666_TMY3.epw"
MAXIMUM_EXAMPLE_PROJECTS_BYTES = 3_000_000
APP_FOLDER = REPOSITORY_ROOT / "app"
BUILD_INFO_PATH = PACKAGE_FOLDER / "ui_static" / "build_info.json"


def source_of(packaged_file: Path) -> Path:
    """The file under examples/ that a file under example_projects/ must be a copy of."""
    relative_path = packaged_file.relative_to(EXAMPLE_PROJECTS_FOLDER)
    if relative_path.parts[0] == "weather":
        return REPOSITORY_ROOT / "examples" / relative_path
    return REPOSITORY_ROOT / "examples" / "test_inputs" / relative_path


def packaged_files():
    return [path for path in EXAMPLE_PROJECTS_FOLDER.rglob("*") if path.is_file() and path.name not in ("examples.json", EXAMPLE_PICTURE_FILE_NAME)]


def test_packaged_examples_match_the_examples_folder():
    assert packaged_files()
    for packaged in packaged_files():
        source = source_of(packaged)
        assert packaged.read_bytes() == source.read_bytes(), f"{packaged} differs from {source}: copy it again"


def test_packaged_examples_are_under_three_megabytes():
    total_bytes = sum(path.stat().st_size for path in EXAMPLE_PROJECTS_FOLDER.rglob("*") if path.is_file())
    assert total_bytes < MAXIMUM_EXAMPLE_PROJECTS_BYTES


def test_examples_json_lists_exactly_the_packaged_files():
    entries = json.loads((EXAMPLE_PROJECTS_FOLDER / "examples.json").read_text(encoding="utf-8"))
    assert [entry["name"] for entry in entries] == ["new_urban_block", "apartment_infill", "brownfield_regeneration", "sloping_corner_plot", "townhouse_gap_plot", "tower_by_a_park",
                                                             "densification_scenario", "hillside_above_a_bay"]
    listed_files = set()
    for entry in entries:
        assert entry["title"] and entry["description"].endswith(".") and entry["mode"]
        assert bool(entry.get("max_volume")) != bool(entry.get("drawn_sites")), entry["name"]     # the maximum volume has one source
        listed_files.update(EXAMPLE_PROJECTS_FOLDER / entry["name"] / file_name for file_name in (*entry.get("max_volume", []), *entry["test_surfaces"], *entry.get("context", []), *entry.get("terrain", []),
                                                                                                *(file_name for criterion in entry.get("more_criteria", []) for file_name in criterion["test_surfaces"])))
        if entry["weather"]:
            listed_files.add(EXAMPLE_PROJECTS_FOLDER / "weather" / WEATHER_FILE_NAME)
    assert listed_files == set(packaged_files())


def test_the_package_data_setting_includes_the_example_projects():
    pyproject_text = (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    package_data_section = pyproject_text.split("[tool.setuptools.package-data]")[1].split("\n[")[0]
    assert '"example_projects/**/*"' in package_data_section


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_no_packaged_example_file_is_ignored_by_git():
    """A rule such as the one for *.epw files would leave a file out of a commit, and so out of a clone and a wheel."""
    files = [str(path.relative_to(REPOSITORY_ROOT)) for path in EXAMPLE_PROJECTS_FOLDER.rglob("*") if path.is_file()]
    result = subprocess.run(["git", "check-ignore", *files], cwd=REPOSITORY_ROOT, capture_output=True, text=True)
    assert result.returncode == 1 and result.stdout == "", f"git ignores: {result.stdout}"    # 1 means no file matched


def app_source_sha256(app_folder: Path) -> str:
    """The hash that app/scripts/write_build_info.mjs records: package.json, package-lock.json, index.html, vite.config.ts,
    tsconfig.json and every file under src/, leaving out node_modules folders (a cache vitest or vite leaves after a run
    started from app/src).

    Files are taken in the order of their paths relative to app/ (written with "/"); each adds its relative path,
    a newline, and its bytes with every CRLF turned into LF, so a Windows checkout gives the same hash as a Linux one.
    """
    source_files = [*(app_folder / name for name in ("package.json", "package-lock.json", "index.html", "vite.config.ts", "tsconfig.json")),
                    *(path for path in (app_folder / "src").rglob("*")
                      if path.is_file() and "node_modules" not in path.relative_to(app_folder).parts)]
    relative_paths = sorted(path.relative_to(app_folder).as_posix() for path in source_files)
    digest = hashlib.sha256()
    for relative_path in relative_paths:
        digest.update((relative_path + "\n").encode("utf-8"))
        digest.update((app_folder / relative_path).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def test_the_source_hash_leaves_out_a_node_modules_folder_under_src(tmp_path):
    for name in ("package.json", "package-lock.json", "index.html", "vite.config.ts", "tsconfig.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.ts").write_text("export {};", encoding="utf-8")
    before = app_source_sha256(tmp_path)
    cache = tmp_path / "src" / "node_modules" / ".vite" / "vitest"
    cache.mkdir(parents=True)
    (cache / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55", encoding="utf-8")
    assert app_source_sha256(tmp_path) == before
    (tmp_path / "src" / "other.ts").write_text("export {};", encoding="utf-8")
    assert app_source_sha256(tmp_path) != before


def test_front_end_build_matches_its_sources():
    recorded = json.loads(BUILD_INFO_PATH.read_text(encoding="utf-8"))["app_source_sha256"]
    assert recorded == app_source_sha256(APP_FOLDER), "app/ changed without a rebuild: run `cd app && npm run build` and commit ui_static/"


# ---- The settings form: setting_presentation.json against the engine's config and stages (UX 7) ----

SETTING_PRESENTATION_PATH = APP_FOLDER / "src" / "settings_form" / "setting_presentation.json"
STEP_STAGES = {"settings": {*PreprocessingSettings.model_fields, *RunOptions.model_fields},
               "carving": set(ThresholdingSettings.model_fields),
               "envelope_and_massing": set(ExportingSettings.model_fields) - {"final_mesh_format"},
               "develop": set(MassingSettings.model_fields) - {"final_mesh_format"},     # the Develop workspace's panel
               "export": {"final_mesh_format"}}
# Set by the service (every file path, the context and terrain ones included, and the device), chosen in the Mode step, replaced by
# the in-app charts, or left for milestone 2: never in the form. The sample spacing is the engine's (half the voxel size, which the
# service leaves to it), the grid margin is hidden for now, and the ray length is the engine's (rays stop at the edge of the grid,
# so its 3000 m default costs nothing). The Bliss constant, the detailed statistics and the fragment size keep their defaults: configuration files set them.
# The performance readout is always on in the app: a configuration file switches it off.
# rules_per_site and site_rules are drawn by the Develop panel itself (develop/SiteRules.tsx), not by the settings form
NOT_IN_THE_FORM = {*SERVICE_OWNED_SETTINGS, "mode", "diagnostic_plots", "grid_step", "margin_frac", "ray_length", "bliss_k", "diagnostics", "min_face_count",
                   "performance_readout",
                   "rules_per_site", "site_rules", "transfer_shortfall"}


def presented_settings() -> dict:
    return json.loads(SETTING_PRESENTATION_PATH.read_text(encoding="utf-8"))["settings"]


def test_every_shown_setting_is_presented_exactly_once():
    assert set(presented_settings()) == set(UserConfig.model_fields) - NOT_IN_THE_FORM


def test_each_step_holds_only_settings_of_its_stage():
    for name, entry in presented_settings().items():
        assert name in STEP_STAGES[entry["step"]], (name, entry["step"])


def test_mode_lists_name_engine_modes():
    for name, entry in presented_settings().items():
        for key in ("modes", "essential", "label_for_modes", "unit_for_modes", "help_for_modes"):
            if isinstance(entry.get(key), (list, dict)):
                assert set(entry[key]) <= set(MODES), (name, key)


def decimal_bounds_of(name: str) -> dict | None:
    """The engine's bounds of a decimal setting (the number member of an optional one), or None for any other setting: a count
    (integer), a switch, a choice, a list."""
    schema = UserConfig.model_json_schema()["properties"][name]
    members = schema.get("anyOf", [schema])
    decimal = next((member for member in members if member.get("type") == "number"), None)
    if decimal is None or any(member.get("type") in ("integer", "array") for member in members):
        return None
    return {key: decimal[key] for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum") if key in decimal}


# Develop's plot rules are typed numbers (user, 2026-11-21): a slider suggests a range of values they do not have;
# view_from_height_m has no top in the schema: the carving step draws its slider from the highest test point of the last run;
# the site's latitude, longitude and time zone are typed or pasted from a map to four decimals, which a slider cannot give
TYPED_WITHOUT_A_SLIDER = {"floor_area_ratio", "site_coverage", "height_limit", "plot_area", "view_from_height_m", "latitude", "longitude", "time_zone"}


def test_every_decimal_setting_with_an_engine_range_has_a_slider():
    """R2 4.1: every decimal setting the engine bounds is entered with a slider, but Develop's plot rules; counts and switches keep
    their controls."""
    settings = presented_settings()
    ranged = [name for name in settings if decimal_bounds_of(name)]
    assert ranged and [name for name in ranged if "slider" not in settings[name] and name not in TYPED_WITHOUT_A_SLIDER] == []
    assert all("slider" not in settings[name] for name in TYPED_WITHOUT_A_SLIDER)
    assert [name for name in settings if "slider" in settings[name] and decimal_bounds_of(name) is None] == []


def test_the_automatic_values_the_form_reads_are_in_the_engine_descriptions():
    """An empty slope limit or score smoothing slider starts at the value the engine uses, which the front end reads from these
    descriptions (SettingField.tsx: SLOPE_LIMIT_OFF_IN_DESCRIPTION, AUTOMATIC_SMOOTHING_IN_DESCRIPTION): a change of their
    wording must change those patterns too. AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION is checked, for every mode, in
    test_schemas.py (TestSlopeLimit)."""
    properties = UserConfig.model_json_schema()["properties"]
    slope, smoothing = properties["max_slope_deg"]["description"], properties["score_smoothing"]["description"]
    off = re.search(r"(\d+(?:\.\d+)?): off\b", slope)
    assert off and float(off[1]) == 90.0 == properties["max_slope_deg"]["anyOf"][0]["maximum"]
    assert re.search(r"auto: (\d+(?:\.\d+)?) × voxel_size", smoothing)[1] == "1.1"


def test_each_slider_lies_within_the_engine_limits():
    """The slider is the range people normally use: inside what the engine accepts, low below high, a whole number of steps
    from one end to the other. balance_offset's slider is there for the test above only: both handles of the balance slider run on
    balance_temperature's track."""
    for name, entry in presented_settings().items():
        if "slider" not in entry:
            continue
        slider, bounds = entry["slider"], decimal_bounds_of(name)
        assert set(slider) == {"low", "high", "step"}, name
        assert slider["low"] < slider["high"] and 0 < slider["step"] <= slider["high"] - slider["low"], name
        steps = (slider["high"] - slider["low"]) / slider["step"]
        assert abs(steps - round(steps)) < 1e-9, (name, steps)
        for end in (slider["low"], slider["high"]):
            assert end >= bounds.get("minimum", end) and end <= bounds.get("maximum", end), name
            assert end > bounds.get("exclusiveMinimum", end - 1) and end < bounds.get("exclusiveMaximum", end + 1), name


# ---- The Mode step: mode_tiles.json against the engine's modes (UX 5.3) ----

MODE_TILES_PATH = APP_FOLDER / "src" / "mode_tiles.json"


def test_mode_tiles_have_the_names_and_order_of_round_2():
    """R2 3: the 3 x 2 grid reads left to right in this order, with these names."""
    tiles = json.loads(MODE_TILES_PATH.read_text(encoding="utf-8"))
    assert [(t["plain_name"], t["engine_name"]) for t in tiles] == [
        ("Angle rule", "tilted_plane"),
        ("Sun hours", "time-based"),
        ("Solar energy", "irradiance"),
        ("Solar heating", "benefit"),
        ("Daylight", "daylight"),
        ("Views", "view"),
        ("Night cooling", "radiative_cooling"),
    ]


@pytest.mark.parametrize("retired_name", ["Sun at set hours", "Solar heat when cold", "Solar time-based", "Solar usefulness", "Bay width", "Allowed overhang"])
def test_retired_names_are_gone_from_the_app_sources(retired_name):
    """R2 3, 6: "Sun hours", "Solar heating", "Grid module" and "Permitted volume exceedance" replace the names of
    milestone 1 everywhere in the interface."""
    sources = [path for path in (APP_FOLDER / "src").rglob("*") if path.is_file() and path.suffix in {".ts", ".tsx", ".json", ".css"}]
    assert APP_FOLDER / "src" / "messages.ts" in sources and MODE_TILES_PATH in sources
    assert [path.name for path in sources if retired_name in text_with_line_breaks_collapsed(path)] == []


def text_with_line_breaks_collapsed(source: Path) -> str:
    """The text of a source file with each line break, and the comment marker (//, /*, *) that starts the next line, read as one
    space, and every run of white space as one space: a name wrapped across two lines of a comment reads as it does on one line."""
    text = re.sub(r"\n[ \t]*(?:/\*+|//+|\*(?!/))?", " ", source.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", text)
