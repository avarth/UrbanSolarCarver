"""Write the run report, a Markdown file with the settings and figures of a run.

The figures come from the files that the stages leave in their folders: the
manifest, `diagnostics/diagnostic.json` and, for the settings, the file
`diagnostics/config_snapshot.json` of preprocessing. For a chain, the names of
the criteria come from `criteria/chain.json`. Nothing is calculated again from
the geometry.

Contents
--------
- `write_run_report` removes an old report, decides where the new one goes, and
  has it written. Exporting and massing call it when they finish.
- `generate_run_report` puts the sections together.
- The functions that end with `_lines` return the lines of one part. Those that
  end with `_line`, `_text` or `_table` return a smaller piece.

Background
----------
The Background of thresholding.py explains criterion, chain, cutoff, slope
limit, empty site and performance. That of carving.py explains maximum volume,
view region, view target, view cell and sample. The report has the section
"Analysis" for preprocessing and "Carving" for thresholding. In this file, a
block is a dictionary inside `diagnostic.json`, such as `performance` or `view`.
"""
import logging
from pathlib import Path
from typing import Union

import json

from ..run_context import report_issue
from ..settings.check_settings import CHECK_METRICS
from ..settings.mode_registry import MODE_LABELS, MODES_NEEDING_EPW, labelled, rule_label
from ..settings.stage_settings import stage_folder
from ._performance_readout import _READING_TOLERANCE
from ._util import asked_percent, percent_below

log = logging.getLogger(__name__)

REPORT_FILE = "run_report.md"

# Stages that can have a section of their own after thresholding.
_REPORTED_LEAF_STAGES = ("exporting", "massing")


def write_run_report(stage: str, stage_out_path: Path, pre_dir: Path, thr_dir: Path,
                     thresholding_run_id: str):
    """Write `run_report.md` when exporting or massing finishes.

    The other of these two stages also gets a section, if its folder is beside
    the report, has the name of the stage, and holds results from the same
    thresholding run.

    Parameters
    ----------
    stage : str
        Stage that finishes, `exporting` or `massing`.
    stage_out_path : Path
        Its folder. If the folder has the name of the stage, the report goes to
        the folder above it, which is that of the run. Otherwise it goes to this
        folder.
    pre_dir, thr_dir : Path
        Folders of preprocessing and thresholding.
    thresholding_run_id : str
        The `run_id` of the thresholding in `thr_dir`. The other stage gets a
        section only if its manifest names the same run.

    Returns
    -------
    Path or None
        Path of the report. None if it could not be written, for example because
        another program has the old one open. An issue reports this, and the run
        goes on. An old report is deleted first, because its numbers may be out
        of date.
    """
    report_folder = stage_out_path.parent if stage_out_path.name == stage else stage_out_path
    report_file, old_report_stays = report_folder / REPORT_FILE, True
    try:
        report_file.unlink(missing_ok=True)
        old_report_stays = False
        leaf_stage_dirs = {name: _leaf_stage_dir(stage_folder(report_folder, name), thresholding_run_id)
                           for name in _REPORTED_LEAF_STAGES if name != stage}
        leaf_stage_dirs[stage] = stage_out_path
        return generate_run_report(report_folder, pre_dir, thr_dir,
                                   exporting_dir=leaf_stage_dirs["exporting"],
                                   massing_dir=leaf_stage_dirs["massing"])
    except Exception as exc:
        if not old_report_stays:
            remove_run_report(report_folder)  # A part of the new one can be there, for example if the disk is full.
        report_issue(
            "run_report_not_written",
            f"{stage}: the run report {report_file} could not be written ({exc}). The results of the run are "
            f"complete." + (" The file there describes an earlier run." if old_report_stays else "")
            + f" Close the report if another program has it open, and run {stage} again.",
            old_report_stays=old_report_stays)
        return None


def remove_run_report(run_folder: Path) -> None:
    """Delete the run report of an earlier run.

    If another program has it open, it stays and this is logged.
    """
    try:
        (Path(run_folder) / REPORT_FILE).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Could not delete the old run report: %s", exc)


def _context_lines(context: dict, of_last: str) -> list:
    """Return the part "Context and terrain", from the block `context`.

    `of_last` is added to the heading. It says that the part belongs to the last
    criterion of a chain.
    """
    used = [name for name, key in (("context", "context_used"), ("terrain", "terrain_used"),
                                   ("the nearby ground in front of a view region", "ground_rule_used")) if context.get(key)]
    named = ", ".join(used[:-1]) + " and " + used[-1] if len(used) > 1 else (used[0] if used else "none")
    lines = [f"### Context and terrain{of_last}\n", f"- **Used:** {named}"]
    if context.get("context_closed") is False:
        lines.append("- **Context mesh not closed:** the volume removed inside it may be wrong")
    lines.append(f"- **Voxels removed by context columns:** {context.get('voxels_removed_by_context', 0):,}")
    lines.append(f"- **Voxels removed below the ground:** {context.get('voxels_removed_below_ground', 0):,}")
    lines.append(f"- **Volume removed:** {context.get('volume_removed_m3', 0.0):,.1f} m³ "
                 f"({100 * context.get('share_of_max_volume_removed', 0.0):.1f}% of the maximum volume before this removal)")
    if context.get("context_blocks_rays") is False:
        lines.append("- **Account for context blocking:** off (the scores do not count what the context and the terrain block"
                     + ("; rays that hit the nearby ground in front of a view region are still dropped)"
                        if context.get("ground_rule_used") else ")"))
    total = context.get("rays_total", 0)
    if total:
        dropped = context.get("rays_dropped", 0)
        lines.append(f"- **Rays dropped:** {dropped:,} of {total:,} ({100 * dropped / total:.1f}%), "
                     f"{100 * context.get('weight_dropped_share', 0.0):.1f}% of the ray weight")
        lines.append(f"- **Test points with every ray blocked:** {context.get('test_points_fully_blocked', 0):,}")
    lines.append("")
    return lines


def _obstacle_lines(obstacles: dict, with_heading: bool) -> list:
    """Return the line about far obstacles, from the block `sky_obstacles`.

    Far obstacles, such as mountains, block sun and sky. The report calls them
    distant features.

    The line belongs to the part "Context and terrain". `with_heading` gives it
    a heading of its own, for a run without that part.
    """
    total = obstacles.get("rays_total", 0)
    dropped = obstacles.get("rays_dropped", 0)
    share = 100 * dropped / total if total else 0.0
    lines = ["### Distant features\n"] if with_heading else []
    lines.append(f"- **Rays dropped by distant features:** {dropped:,} of {total:,} rays ({share:.1f}%), "
                 f"{100 * obstacles.get('weight_dropped_share', 0.0):.1f}% of the ray weight")
    return lines


def _share(value) -> str:
    """Return a share from 0 to 1 as a percentage, or a dash for None."""
    return _DASH if value is None else f"{100 * value:.1f}%"


def _falls_short(block: dict) -> bool:
    """Return whether the performance is below the required one.

    Thresholding can still call it reached (see `_READING_TOLERANCE`).
    """
    return block.get("asked") is not None and block["performance"] < block["asked"] - 1e-6


def _reached_percent(block: dict) -> str:
    """Return the performance of a block in percent, without the percent sign.

    It has one decimal. If it is below the required performance, it has as many
    as needed to read below it (see `percent_below`).
    """
    if block.get("outcome") == "not_reached" or _falls_short(block):
        return percent_below(block["performance"], float(asked_percent(block["asked"])))
    return f"{100 * block['performance']:.1f}"


def _measure_text(value: float, unit: str) -> str:
    """Return a value with its unit.

    Examples are "33.9%" and "1,459.7 kWh/m²".
    """
    return f"{value:,.1f}%" if unit == "%" else f"{value:,.1f} {unit}"


def _performance_table(block: dict, after_another: bool) -> list:
    """Return the table of the performance, from the block `performance`.

    The rows are the empty site, the volume before this criterion carves, and
    the volume after it. Each gives the mean over the test points and its share
    of the value on the empty site.

    Parameters
    ----------
    block : dict
    after_another : bool
        Whether the criterion follows another one in a chain. If so, its volume
        before carving is what the previous criterion kept, and not the maximum
        volume.
    """
    measure = CHECK_METRICS[block["metric"]].label
    unit = block["unit"]
    started_with = "the volume from the previous criterion" if after_another else "the maximum volume"
    return [
        f"| Performance | {measure} on the test surfaces | Share of the empty site |",
        "|---|---|---|",
        f"| Empty site | {_measure_text(block['empty'], unit)} | 100% |",
        f"| With {started_with} | {_measure_text(block['before'], unit)} | {_share(block['performance_before'])} |",
        f"| With the carved volume | {_measure_text(block['now'], unit)} | {_reached_percent(block)}% |",
    ]


def _performance_required_line(block: dict) -> str | None:
    """Return the line with the required performance, or None without one.

    If the user gives a cutoff, no performance is required. The line also says
    if the cutoff carves nothing, or if the performance could not be reached.
    The slope limit can carve in both cases.
    """
    if block.get("asked") is None:
        return None
    required = f"- **Performance required:** {asked_percent(block['asked'])}% of the empty site"
    outcome = block.get("outcome")
    if outcome == "already_there":
        return f"{required}; the least carving gives that much, so no score is cut"
    if outcome == "not_reached":
        return f"{required}; no cut gives that much: {_reached_percent(block)}% is the most"
    if outcome == "reached" and _falls_short(block):
        return (f"{required}; {_reached_percent(block)}% is reached, and up to {asked_percent(_READING_TOLERANCE)} percentage "
                f"points less counts as reached")
    return required


def _performance_lines(diag: dict) -> list:
    """Return the table of the performance and the lines below it.

    Parameters
    ----------
    diag : dict
        The `diagnostic.json` of thresholding.

    Returns
    -------
    list of str
        Empty if the performance was not measured. Blank lines separate the
        table from the lists before and after it. The share that the slope limit
        took is left out if it rounds to 0.0%.
    """
    block = diag.get("performance")
    if not block:
        return []
    after_another = diag.get("after_run_id") is not None
    required = _performance_required_line(block)
    volume = f"- **Volume:** {_share(block['volume'])} of the maximum volume"
    slope_limit_share = _share(block.get("slope_limit_volume") or 0.0)
    if slope_limit_share != _share(0.0):
        volume += f"; the slope limit took {slope_limit_share} of the maximum volume"
    if after_another:
        volume += f"; {_share(block['volume_of_received'])} of what the earlier criteria left"
    return ["", *_performance_table(block, after_another), "", *([] if required is None else [required]), volume]


def _looks_at_targets(view: dict) -> bool:
    """Return whether a view criterion has view targets and not view regions."""
    return view.get("looks_at") == "targets"


def _view_kept_line(view: dict) -> str:
    """Return the line with the view kept after and before the carving."""
    label = "View kept of the target surface" if _looks_at_targets(view) else "View kept"
    return f"- **{label}:** {_share(view.get('view_kept'))} (at the start: {_share(view.get('view_kept_start'))})"


def _region_kept_line(view: dict, region: dict) -> str:
    """Return the line with the view kept of one view region or target."""
    label = f"View kept of {region.get('name')}" if _looks_at_targets(view) else f"View kept toward {region.get('name')}"
    return f"- **{label}:** {_share(region.get('view_kept'))} (at the start: {_share(region.get('view_kept_start'))})"


def _no_view_left_line(view: dict) -> str:
    """Return the line with the number of test points that have no view left.

    Only test points that have a view on an empty site count. Some of them may
    have had no view before the carving either.
    """
    left, having = view.get("points_without_view_left", 0), view.get("points_with_view", 0)
    if _looks_at_targets(view):
        return (f"- **Test points that see no target any more:** {left:,} of {having:,} that see one on an empty "
                f"site")
    return f"- **Test points with no view left:** {left:,} of {having:,} that have a view on an empty site"


def _view_lines(view: dict, method: str) -> list:
    """Return the lines about the view in the section "Carving".

    Parameters
    ----------
    view : dict
        The block `view` of thresholding (see `view_summary`).
    method : str
        Key of the carving rule, such as `view_kept`.
    """
    lines = [_view_kept_line(view)]
    for region in view.get("regions", []):
        lines.append(_region_kept_line(view, region))
    bands = view.get("by_height", [])
    if bands:
        lines.append("- **View kept by height above the lowest test point:** " + ", ".join(
            f"{band['from_m']:g} to {band['to_m']:g} m: {_share(band.get('view_kept'))}" for band in bands))
    lines.append(_no_view_left_line(view))
    lines.extend(_rule_lines(view, method))
    return lines


def _rule_lines(view: dict, method: str) -> list:
    """Return the line about the carving rule of a view criterion.

    Under `view_from_height` it gives the number of test points at or above the
    height that have a view on an empty site, and the view that they keep. Under
    `view_kept` it gives the share required and the share reached. The list is
    empty for a cutoff. It is also empty under `view_kept` if thresholding
    measured no curve, for example because no voxel can be carved.
    """
    counted = view.get("counted")
    if method == "view_from_height" and counted:
        kept = counted.get("view_kept")
        kept_text = f"{percent_below(kept, 100)}%" if kept is not None and kept < 1.0 - 1e-6 else _share(kept)
        return [f"- **Test points counted, from {counted['from_m']:g} m up:** {counted.get('points', 0):,} that "
                f"have a view on an empty site; they keep {kept_text} of it"]
    curve = view.get("curve")
    if method == "view_kept" and curve and curve.get("chosen") is not None:
        asked, kept = curve["chosen"], view.get("view_kept")
        falls_short = kept is not None and kept < asked - 1e-6
        reached = f"{percent_below(kept, float(asked_percent(asked)))}%" if falls_short else _share(kept)
        return [f"- **View required:** {asked_percent(asked)}%, reached {reached}"]
    return []


def _threshold_text(diag: dict, unit=None) -> str:
    """Return the cutoff of a thresholding run.

    It has four significant digits, or all digits before the decimal point.

    `unit` is the unit of the scores. Without it, only the number is returned.
    Under `view_from_height` the value is a height, and its unit is always m.
    """
    unit = "m" if diag.get("threshold_method") == "view_from_height" else unit
    value = diag.get("threshold_value", 0)
    # From 10,000 up, four digits would be written with an exponent.
    text = f"{value:,.0f}" if abs(value) >= 9999.5 else f"{value:.4g}"
    return text + (f" {unit}" if unit else "")


def _chain_view_lines(rows: list) -> list:
    """Return a part for each view criterion of a chain.

    Parameters
    ----------
    rows : list of dict
        The criteria (see `_chain_rows`). Those without a view are left out.
    """
    lines = []
    for position, row in enumerate(rows, start=1):
        view = row["diag"].get("view") if row["diag"] else None
        if not view:
            continue
        lines.append(f"### View of criterion {position}: {row['name']}\n")
        pre_view = row.get("pre_view")
        if pre_view:
            lines.extend(_view_setup_lines(pre_view))
        lines.append(_view_kept_line(view))
        lines.append(_no_view_left_line(view))
        lines.extend(_rule_lines(view, row["diag"].get("threshold_method")))
        regions = view.get("regions", [])
        if len(regions) > 1:
            for region in regions:
                lines.append(_region_kept_line(view, region))
        lines.append("")
    return lines


def _hidden_views_line(view: dict) -> str:
    """Return the line for `protect_hidden_views`, which says what still blocks.

    The terrain blocks nothing if `context_blocks_rays` is off. Files of older
    versions do not say what the run had. The terrain and, for view regions, the
    nearby ground are then named.
    """
    blocking = ["the terrain"] if view.get("context_blocks_rays", True) and view.get("terrain_used", True) else []
    if "targets" in view:
        blocking.append("the targets themselves")
    elif view.get("ground_rule_used", True):
        blocking.append("the nearby ground in front of a region")
    verb = "does" if blocking in (["the terrain"], ["the nearby ground in front of a region"]) else "do"
    still = f"; {' and '.join(blocking)} still {verb}" if blocking else ""
    return f"- **Protect hidden views:** on. Existing buildings do not block sight lines{still}"


def _view_setup_lines(view: dict) -> list:
    """Return the lines that say what a view criterion looks at, and from where.

    Parameters
    ----------
    view : dict
        The block `view` of preprocessing.
    """
    lines = _view_targets_lines(view) if "targets" in view else [_view_cells_line(view)]
    if view.get("viewpoint") == "standing":
        left_out = view.get("points_left_out") or 0
        lines.append(f"- **Viewpoint:** a standing person, {view['person_height_m']:g} m above the test surfaces, in every direction"
                     + (f"; {left_out} test points on surfaces steeper than {view['standing_max_slope_deg']:g}° are left out" if left_out else ""))
    elif view.get("viewpoint") == "surface":
        lines.append("- **Viewpoint:** the test surface (a facade or window), in front of it")
    if view.get("protect_hidden_views"):
        lines.append(_hidden_views_line(view))
    return lines


def _view_targets_lines(view: dict) -> list:
    """Return the lines about the view targets and the sight lines to them.

    Sight lines blocked by the targets are counted only among those that the
    context and the terrain do not block. No sight line is counted twice.
    """
    targets = ", ".join(str(name) for name in view.get("targets", []))
    line = f"- **View targets:** {targets or _DASH}; {view.get('samples', 0):,} samples {view.get('spacing', 0):.3g} m apart"
    if view.get("spacing_wanted") is not None:
        line += f" (coarsened from {view['spacing_wanted']:.3g} m to stay within the sample limit)"
    total = view.get("rays_total", 0)
    rays = f"- **Sight lines to the targets:** {total:,}"
    if total:
        by_context, by_targets = view.get("rays_dropped_by_context", 0), view.get("rays_blocked_by_targets", 0)
        rays += (f"; dropped by the context and the terrain: {by_context:,} ({100 * by_context / total:.1f}%, "
                 f"{100 * view.get('weight_dropped_by_context_share', 0.0):.1f}% of the ray weight); "
                 f"by the targets themselves: {by_targets:,} ({100 * by_targets / total:.1f}%, "
                 f"{100 * view.get('weight_blocked_by_targets_share', 0.0):.1f}% of the ray weight)")
    return [line, rays]


def _view_cells_line(view: dict) -> str:
    """Return the line about the view regions and their cells."""
    regions = ", ".join(str(name) for name in view.get("regions", []))
    line = f"- **View regions:** {regions or _DASH}; {view.get('cells', 0):,} cells {view.get('cell_deg', 0):.3g} degrees wide"
    if view.get("cell_deg_wanted") is not None:
        line += f" (coarsened from {view['cell_deg_wanted']:.3g} degrees to stay within the cell limit)"
    return line


def _leaf_stage_dir(stage_dir: Path, thresholding_run_id: str):
    """Return the folder of a stage if it was built from the given run.

    Returns
    -------
    Path or None
        None if the manifest is missing or cannot be read, or if it names
        another thresholding run.
    """
    manifest_path = stage_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    upstream_run_id = _read_json(manifest_path).get("upstream_run_id")
    return stage_dir if upstream_run_id == thresholding_run_id else None


_DASH = "-"
# The period and the time bases are also written by the app. The cases in
# tests/data/analysis_period_cases.json hold both to the same text.
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TIME_BASES = {"standard": "Standard time", "daylight_saving": "Daylight saving time", "solar": "Solar time"}


def _time_basis_text(basis: str) -> str:
    return _TIME_BASES.get(basis, str(basis))


def _period_text(run_cfg: dict) -> str:
    """Return the analysis period in words, such as "21 Dec, 10 to 14 h".

    A single date with hours that run over midnight covers every day of the year
    (see `sample_period`).
    """
    start = (run_cfg["start_month"], run_cfg["start_day"])
    end = (run_cfg["end_month"], run_cfg["end_day"])
    hours = f"{run_cfg['start_hour']} to {run_cfg['end_hour']} h"
    if start == end and run_cfg["start_hour"] > run_cfg["end_hour"]:
        return f"Every day, {hours}"
    last = f"{end[1]} {_MONTHS[end[0] - 1]}"
    if start == end:
        return f"{last}, {hours}"
    if start[0] == end[0] and start[1] < end[1]:
        return f"{start[1]} to {last}, {hours}"
    return f"{start[1]} {_MONTHS[start[0] - 1]} to {last}, {hours}"


def _read_json(path: Path) -> dict:
    """Return the content of a JSON file.

    The dictionary is empty if the file is missing, cannot be read or holds
    something else than a dictionary.
    """
    try:
        content = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


def _chain_rows(thr_dir: Path) -> list:
    """Return the figures of each criterion of a chain.

    Parameters
    ----------
    thr_dir : Path
        Folder of the thresholding run that the report describes. In a chain it
        is `criteria/<id>/thresholding`, and `chain.json` is in `criteria`.

    Returns
    -------
    list of dict
        One for each criterion, in order, with these keys:

        - `name`, `mode`
        - `diag`: the `diagnostic.json` of thresholding, or an empty dict.
        - `seconds`: time of preprocessing and thresholding, each from its last
          run.
        - `voxel_size`: in metres, or None.
        - `pre_view`: the block `view` of preprocessing, or None.

        The list is empty if `chain.json` or the manifest in `thr_dir`
        is missing or cannot be read. It is also empty if the last criterion in
        `chain.json` has another `run_id` than that manifest. The file then
        describes another run.
    """
    criteria_folder = Path(thr_dir).resolve().parent.parent
    try:
        listed = _read_json(criteria_folder / "chain.json")["criteria"]
        last_run_id = _read_json(Path(thr_dir) / "manifest.json").get("run_id")
        if not listed or listed[-1]["thresholding_run_id"] != last_run_id:
            return []
    except (KeyError, TypeError):
        return []
    rows = []
    for row in listed:
        folder = criteria_folder / str(row["id"])
        diag = _read_json(folder / "thresholding" / "diagnostics" / "diagnostic.json")
        pre_diag = _read_json(folder / "preprocessing" / "diagnostics" / "diagnostic.json")
        seconds = sum(d.get("timings", {}).get("wall_seconds", 0) for d in (pre_diag, diag))
        rows.append({"name": str(row.get("name", row["id"])), "mode": str(row.get("mode", _DASH)), "diag": diag,
                     "seconds": seconds, "voxel_size": _read_json(folder / "preprocessing" / "manifest.json").get("voxel_size"),
                     "pre_view": pre_diag.get("view")})
    return rows


def _table_cell(text: str) -> str:
    """Return a text in which a bar does not end the cell of a table."""
    return text.replace("|", "\\|")


def _criteria_lines(rows: list) -> list:
    """Return the section "Criteria", a table with a row for each criterion."""
    note = ["Each criterion can carve only what the one before it kept. The Settings, Analysis and Carving sections are those of "
            "the last criterion.\n"] if len(rows) > 1 else []
    lines = ["## Criteria\n", *note,
             "| # | Name | Mode | Rule | Cutoff | Voxels at start | Voxels kept |",
             "|---|------|------|------|--------|-----------------|-------------|"]
    for position, row in enumerate(rows, start=1):
        diag = row["diag"]
        rule = rule_label(diag.get("threshold_method", "unknown"), row["mode"]) if diag else _DASH
        cutoff = _DASH if not diag else _threshold_text(diag, diag.get("score_unit"))
        started = diag.get("voxels_at_start", diag.get("voxels_occupied"))
        kept = diag.get("voxels_kept")
        cells = [str(position), _table_cell(row["name"]), labelled(row["mode"], MODE_LABELS), rule, cutoff,
                 _DASH if started is None else f"{started:,}", _DASH if kept is None else f"{kept:,}"]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _chain_lines(rows: list) -> list:
    """Return the section "Chain", the volume that is left after each criterion.

    The maximum volume is that of the voxels that the first criterion received.
    If any criterion has a performance, the table has two more columns: the
    performance required and the one reached. The performance is that after the
    carving of the same criterion. Later criteria can raise it, because they
    carve more.

    Returns
    -------
    list of str
        Empty for a single criterion. Its voxels kept and carved are in the
        section "Carving". Also empty if the number of kept voxels or the voxel
        size of any criterion is not known.
    """
    if len(rows) < 2 or any(row["diag"].get("voxels_kept") is None or not row["voxel_size"] for row in rows):
        return []
    first = rows[0]
    started = first["diag"].get("voxels_at_start", first["diag"].get("voxels_occupied"))
    if started is None:
        return []
    max_volume = started * first["voxel_size"] ** 3
    with_performance = any(row["diag"].get("performance") for row in rows)
    lines = ["## Chain\n", f"- **Maximum volume:** {max_volume:,.1f} m³ (before carving)"]
    if with_performance:
        lines.append("- **Performance:** what reaches the test surfaces of a criterion after its own carving, as a share of "
                     "what an empty site gives them")
    lines[-1] += "\n"
    lines += ["| # | Name | Volume kept (m³) | Share of the maximum volume (%) |"
              + (" Performance required (%) | Performance reached (%) |" if with_performance else ""),
              "|---|------|----------------------|---------------------------------|"
              + ("--------------------------|-------------------------|" if with_performance else "")]
    for position, row in enumerate(rows, start=1):
        volume = row["diag"]["voxels_kept"] * row["voxel_size"] ** 3
        share = f"{100 * volume / max_volume:.1f}" if max_volume else _DASH
        line = f"| {position} | {_table_cell(row['name'])} | {volume:,.1f} | {share} |"
        if with_performance:
            block = row["diag"].get("performance") or {}
            required = _DASH if block.get("asked") is None else asked_percent(block["asked"])
            reached = _reached_percent(block) if block else _DASH
            line += f" {required} | {reached} |"
        lines.append(line)
    lines.append("")
    return lines


def generate_run_report(
    out_dir: Union[str, Path],
    pre_dir: Union[str, Path],
    thr_dir: Union[str, Path],
    exporting_dir: Union[str, Path, None] = None,
    massing_dir: Union[str, Path, None] = None,
) -> Path:
    """Put the run report together from the files of the stages.

    Parameters
    ----------
    out_dir : str or Path
        Existing folder for `run_report.md`.
    pre_dir, thr_dir : str or Path
        Folders of preprocessing and thresholding. In a chain, those of the last
        criterion. The other criteria are found from there (see `_chain_rows`).
    exporting_dir, massing_dir : str or Path, optional
        Folders of these stages. Without one, its section is left out.

    Returns
    -------
    Path
        Path of the report. If the `diagnostic.json` of a stage is missing or
        damaged, the section of this stage has only its heading. Without
        `config_snapshot.json`, "Settings" says that nothing was recorded. The
        sections "Criteria" and "Chain" are left out if their data are missing
        (see `_chain_rows` and `_chain_lines`).

    Notes
    -----
    The section "Settings" shows the settings that preprocessing ran with.
    Settings of the later stages, such as the carving rule, are in the sections
    of those stages. The total time adds the last run of each stage in the
    report. If only some stages ran again, they took less than this total.
    """
    from datetime import datetime

    lines = []
    lines.append("# Urban Solar Carver run report")
    now = datetime.now()
    lines.append(f"\n*Generated {now.day} {_MONTHS[now.month - 1]} {now.year}, {now:%H:%M}*\n")

    def _load_diag(stage_dir):
        """Return the `diagnostic.json` of a stage, and its timings."""
        diag = _read_json(Path(stage_dir) / "diagnostics" / "diagnostic.json")
        return diag, diag.get("timings", {})

    chain_rows = _chain_rows(Path(thr_dir))
    # In a chain, the sections Settings, Analysis and Carving describe the last
    # criterion.
    of_last = " of the last criterion" if len(chain_rows) > 1 else ""
    lines.append(f"## Settings{of_last}\n")
    run_cfg = _read_json(Path(pre_dir) / "diagnostics" / "config_snapshot.json")
    if run_cfg:
        lines.append("| Setting | Value |")
        lines.append("|-----------|-------|")
        mode = run_cfg.get("mode")
        # The config has no value if the user left `grid_step` empty. The
        # manifest has the one that was used.
        grid_step = _read_json(Path(pre_dir) / "manifest.json").get("grid_step")
        cfg_items = [
            ("Mode", labelled(mode, MODE_LABELS)),
            ("Voxel size", f"{run_cfg.get('voxel_size')} m"),
            ("Test point spacing", f"{grid_step} m"),
            ("Ray length", f"{run_cfg.get('ray_length')} m"),
            ("Device", run_cfg.get("device")),
        ]
        if mode in MODES_NEEDING_EPW:
            cfg_items.append(("Weather file", run_cfg.get("epw_path") or _DASH))
            typed_location = [run_cfg.get(key) for key in ("latitude", "longitude", "time_zone")]
            if None not in typed_location:
                latitude, longitude, time_zone = typed_location
                cfg_items.append(("Location", f"{latitude:g}, {longitude:g}, UTC{time_zone:+g}"))
            if run_cfg.get("start_month") is not None:
                cfg_items.append(("Analysis period", _period_text(run_cfg)))
        if mode == "time-based":
            cfg_items.append(("Ignore sun below", f"{run_cfg.get('min_altitude')}\u00b0"))
            # Files of older versions have no `time_basis`. Their times are in
            # standard time.
            cfg_items.append(("Time basis", _time_basis_text(run_cfg.get("time_basis", "standard"))))
        if mode == "benefit":
            cfg_items.append(("Balance temperature", f"{run_cfg.get('balance_temperature')}\u00b0C"))
            cfg_items.append(("Dead band", f"\u00b1{run_cfg.get('balance_offset')}\u00b0C"))
        if mode == "radiative_cooling":
            cfg_items.append(("Dew point", f"{run_cfg.get('dew_point_celsius')}\u00b0C"))
            cfg_items.append(("Sky emissivity constant (Bliss k)", run_cfg.get("bliss_k")))
        for label, val in cfg_items:
            lines.append(f"| {label} | {val} |")
    else:
        lines.append("- The settings of this run were not recorded.")
    lines.append("")

    if chain_rows:
        lines.extend(_criteria_lines(chain_rows))
        lines.extend(_chain_view_lines(chain_rows))
        lines.extend(_chain_lines(chain_rows))

    pre_summary, pre_timing = _load_diag(pre_dir)
    lines.append(f"## Analysis{of_last}\n")
    if pre_summary:
        grid_shape = pre_summary.get("grid_shape")
        if grid_shape:
            lines.append(f"- **Grid dimensions:** {grid_shape[0]} \u00d7 {grid_shape[1]} \u00d7 {grid_shape[2]}")
        total_v = pre_summary.get("voxels_total")
        filled_v = pre_summary.get("voxels_filled")
        if total_v is not None:
            lines.append(f"- **Total voxels:** {total_v:,}")
        if filled_v is not None:
            lines.append(f"- **Filled voxels:** {filled_v:,} ({100*filled_v/max(total_v,1):.1f}%)")
        pts = pre_summary.get("test_surface_points")
        if pts is not None:
            lines.append(f"- **Test points:** {pts:,}")
        # In a chain, `_chain_view_lines` has already given these lines.
        if pre_summary.get("view") and not chain_rows:
            lines.extend(_view_setup_lines(pre_summary["view"]))
        dev = pre_summary.get("device")
        if dev:
            lines.append(f"- **Compute device:** {dev}")
        stats = pre_summary.get("score_stats", {})
        if stats and stats.get("count", 0) > 0:
            lines.append(f"- **Score range:** [{stats.get('min', 0):.4g}, {stats.get('max', 0):.4g}]")
            if "median" in stats:  # Only with the setting `diagnostics`.
                lines.append(f"- **Score mean / median:** {stats.get('mean', 0):.4g} / {stats['median']:.4g}")
            else:
                lines.append(f"- **Score mean:** {stats.get('mean', 0):.4g}")
            nzf = stats.get("nonzero_fraction", 0)
            lines.append(f"- **Non-zero voxels:** {stats.get('nonzero_count', 0):,} ({100*nzf:.1f}%)")
    if pre_timing:
        lines.append(f"- **Time:** {pre_timing.get('wall_seconds', 0):.1f}s")
    lines.append("")
    context = pre_summary.get("context") if pre_summary else None
    if context:
        lines.extend(_context_lines(context, of_last))
        # Removes the blank line at the end, so that the line about far
        # obstacles can continue the list.
        lines.pop()
    obstacles = pre_summary.get("sky_obstacles") if pre_summary else None
    if obstacles:
        lines.extend(_obstacle_lines(obstacles, with_heading=not context))
    if context or obstacles:
        lines.append("")

    thr_summary, thr_timing = _load_diag(thr_dir)
    lines.append(f"## Carving{of_last}\n")
    if thr_summary:
        method = thr_summary.get("threshold_method", "unknown")
        lines.append(f"- **Carving rule:** {rule_label(method, run_cfg.get('mode') if run_cfg else None)}")
        lines.append(f"- **Cutoff:** {_threshold_text(thr_summary)}")
        if thr_summary.get("max_slope_deg") is not None:
            lines.append(
                f"- **Slope limit:** {thr_summary['max_slope_deg']:g} deg, removed "
                f"{thr_summary.get('slope_limit_extra_voxels_removed', 0):,} voxels")
        lines.append(f"- **Voxels kept / removed:** {thr_summary.get('voxels_kept', 0):,} / {thr_summary.get('voxels_removed', 0):,}")
        lines.extend(_performance_lines(thr_summary))
        unit = thr_summary.get("score_unit")
        if unit:
            lines.append(f"- **Score unit:** {unit}")
        if thr_summary.get("weight_unit") and not thr_summary.get("view"):
            lines.append(f"- **Sky patch weight unit:** {thr_summary['weight_unit']}")
        if thr_summary.get("view"):
            lines.extend(_view_lines(thr_summary["view"], method))
    if thr_timing:
        lines.append(f"- **Time:** {thr_timing.get('wall_seconds', 0):.1f}s")
    lines.append("")

    exp_timing = {}
    if exporting_dir is not None:
        exp_summary, exp_timing = _load_diag(exporting_dir)
        lines.append("## Export\n")
        if exp_summary:
            _mesh_path = exp_summary.get("mesh_path", _DASH)
            lines.append(f"- **Output mesh:** `{_mesh_path}`")
            lines.append(f"- **Vertices:** {exp_summary.get('vertices') or 0:,}")
            lines.append(f"- **Triangles:** {exp_summary.get('triangles') or 0:,}")
            vol = exp_summary.get("mesh_volume_m3")
            if vol is not None:
                lines.append(f"- **Mesh volume:** {vol:,.1f} m\u00b3")
            bbox = exp_summary.get("bbox_dimensions_m")
            if bbox:
                lines.append(f"- **Bounding box:** {bbox[0]:.1f} \u00d7 {bbox[1]:.1f} \u00d7 {bbox[2]:.1f} m")
            if exp_summary.get("apply_smoothing") is not None:
                lines.append(f"- **Smoothing:** {'on' if exp_summary['apply_smoothing'] else 'off'}")
            ret = exp_summary.get("voxel_retention_pct")
            if ret is not None:
                lines.append(f"- **Share of the maximum volume kept:** {ret:.1f}%")
        if exp_timing:
            lines.append(f"- **Time:** {exp_timing.get('wall_seconds', 0):.1f}s")
        lines.append("")

    m_timing = {}
    if massing_dir is not None:
        m_summary, m_timing = _load_diag(massing_dir)
        lines.append("## Massing\n")
        if m_summary:
            lines.append(f"- **Storeys built:** {m_summary.get('floors_built', 0)} of {m_summary.get('floors', 0)}")
            lines.append(f"- **Floor plates (parts):** {m_summary.get('plates', 0)}")
            lines.append(f"- **Total floor area:** {m_summary.get('total_floor_area_m2', 0.0):,.0f} m²")
            per_floor = m_summary.get("floor_area_m2_per_floor") or []
            if per_floor:
                lines.append("- **Floor area per storey (m²):** " + ", ".join(f"{a:,.0f}" for a in per_floor))
            share = m_summary.get("envelope_share_in_plates")
            if share is not None:
                lines.append(f"- **Share of the envelope used by the massing:** {100 * share:.1f}%")
            lines.append(f"- **Volume outside the envelope (tolerance):** "
                         f"{m_summary.get('volume_outside_envelope_m3', 0.0):,.0f} m³")
            if m_summary.get("footprint_source") == "voxels":
                lines.append("- **Footprint:** from the voxels (the mesh outline could not be used)")
        if m_timing:
            lines.append(f"- **Time:** {m_timing.get('wall_seconds', 0):.1f}s")
        lines.append("")

    if chain_rows:
        total_wall = sum(row["seconds"] for row in chain_rows) + sum(
            t.get("wall_seconds", 0) for t in [exp_timing, m_timing])
    else:
        total_wall = sum(t.get("wall_seconds", 0) for t in [pre_timing, thr_timing, exp_timing, m_timing])
    lines.append("## Total\n")
    lines.append(f"- **Total time:** {total_wall:.1f}s")
    if len(chain_rows) > 1:
        built = [name for name, stage_dir in (("envelope", exporting_dir), ("massing", massing_dir)) if stage_dir is not None]
        lines.append(f"- Analysis and carving of {len(chain_rows)} criteria"
                     + (f", {' and '.join(built)}" if built else ""))

    report_path = Path(out_dir) / REPORT_FILE
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
