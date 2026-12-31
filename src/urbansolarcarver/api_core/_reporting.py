"""Run-report generation, used by the exporting and massing stages."""
import logging
from pathlib import Path
from typing import Union

import json

from ..settings.check_settings import CHECK_METRICS
from ..settings.mode_registry import MODE_LABELS, MODES_NEEDING_EPW, labelled, rule_label
from ..settings.stage_settings import stage_folder
from ._util import asked_percent, percent_below

log = logging.getLogger(__name__)

# Stages that read the thresholding output and add a section to the report.
_REPORTED_LEAF_STAGES = ("exporting", "massing")


def write_run_report(stage: str, stage_out_path: Path, pre_dir: Path, thr_dir: Path,
                     thresholding_run_id: str):
    """Write ``run_report.md`` at the end of the exporting or massing *stage*.

    The report goes to the run folder in the standard ``<run>/<stage>``
    layout, otherwise into *stage_out_path*.  Besides the finishing stage,
    it has a section for the other one (exporting or massing) when that
    stage's folder in the run folder holds a manifest built from the same
    thresholding run (*thresholding_run_id*); a section of an earlier
    thresholding run is left out.  The old report is removed first, so a
    failed regeneration leaves none instead of stale numbers; a failure is
    logged, not raised.  Returns the report path, or None.
    """
    report_folder = stage_out_path.parent if stage_out_path.name == stage else stage_out_path
    (report_folder / "run_report.md").unlink(missing_ok=True)
    leaf_stage_dirs = {name: _leaf_stage_dir(stage_folder(report_folder, name), thresholding_run_id)
                       for name in _REPORTED_LEAF_STAGES if name != stage}
    leaf_stage_dirs[stage] = stage_out_path
    try:
        return generate_run_report(report_folder, pre_dir, thr_dir,
                                   exporting_dir=leaf_stage_dirs["exporting"],
                                   massing_dir=leaf_stage_dirs["massing"])
    except Exception as exc:
        log.warning("Could not generate run report: %s", exc)
        return None


def _context_lines(context: dict) -> list:
    """The "Context and terrain" block of the report, from preprocessing's ``summary["context"]``."""
    used = [name for name, key in (("context", "context_used"), ("terrain", "terrain_used"),
                                   ("the nearby ground in front of a view region", "ground_rule_used")) if context.get(key)]
    named = ", ".join(used[:-1]) + " and " + used[-1] if len(used) > 1 else (used[0] if used else "none")
    lines = ["### Context and terrain\n", f"- **Used:** {named}"]
    if context.get("context_closed") is False:
        lines.append("- **Context mesh not closed:** the volume removed inside it may be wrong")
    lines.append(f"- **Voxels removed by context columns:** {context.get('voxels_removed_by_context', 0):,}")
    lines.append(f"- **Voxels removed below the ground:** {context.get('voxels_removed_below_ground', 0):,}")
    lines.append(f"- **Volume removed:** {context.get('volume_removed_m3', 0.0):,.1f} m³ "
                 f"({100 * context.get('share_of_max_volume_removed', 0.0):.1f}% of the maximum volume)")
    if context.get("context_blocks_rays") is False:
        lines.append("- **Account for context blocking:** off (no ray was tested against the context or the terrain"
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
    """The band obstacles line of the report, from preprocessing's ``summary["sky_obstacles"]``.

    Without a Context section (*with_heading*) it is a short block of its own.
    """
    total = obstacles.get("rays_total", 0)
    dropped = obstacles.get("rays_dropped", 0)
    share = 100 * dropped / total if total else 0.0
    lines = ["### Distant features\n"] if with_heading else []
    lines.append(f"- **Rays dropped by distant features:** {dropped:,} of {total:,} rays ({share:.1f}%), "
                 f"{100 * obstacles.get('weight_dropped_share', 0.0):.1f}% of the ray weight")
    return lines


def _share(value) -> str:
    """A share (0 to 1) as a percentage, or a dash when there is none."""
    return _DASH if value is None else f"{100 * value:.1f}%"


def _reached_percent(block: dict) -> str:
    """The performance of a ``performance`` block as a percentage with one decimal; a share that was not reached has as many more as
    it takes to read below the share required."""
    if block.get("outcome") == "not_reached":
        return percent_below(block["performance"], float(asked_percent(block["asked"])))
    return f"{100 * block['performance']:.1f}"


def _measure_text(value: float, unit: str) -> str:
    """A value of a performance measure with its unit, to one decimal: "33.9%", "1,459.7 kWh/m²"."""
    return f"{value:,.1f}%" if unit == "%" else f"{value:,.1f} {unit}"


def _performance_table(block: dict, after_another: bool) -> list:
    """The performance of a carving as a table of three states, from the ``performance`` block: the test surfaces on an empty
    site, with the volume the criterion started with, and with the volume its carving left. A criterion started with the
    maximum volume, or, when it comes after another one (*after_another*), with what the previous criterion kept; the block has
    no figure of the maximum volume for such a criterion. Each row gives the mean of the measure on the test surfaces, which
    the heading names as Simulate does, and its share of the empty site's."""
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
    """The share a criterion requires (the block's ``asked``), written as the user set it; and, when the carving did not have
    to cut for it or could not reach it, why. None when the cutoff was given, so no share is required."""
    if block.get("asked") is None:
        return None
    required = f"- **Performance required:** {asked_percent(block['asked'])}% of the empty site"
    outcome = block.get("outcome")
    if outcome == "already_there":
        return f"{required}; the least carving gives that much, so no score is cut"
    if outcome == "not_reached":
        return f"{required}; no cut gives that much: {_reached_percent(block)}% is the most"
    return required


def _performance_lines(diag: dict) -> list:
    """The performance, the share required of it and the volume of a weighted criterion's carving, from a thresholding
    diagnostic; empty without the ``performance`` block. The performance is a table, so it ends the list of lines before it
    and the share required starts a new one. The volume line gives what the slope limit took, unless that rounds to 0.0%; a
    criterion after another one also gives its volume as a share of what it received."""
    block = diag.get("performance")
    if not block:
        return []
    after_another = diag.get("after_run_id") is not None
    required = _performance_required_line(block)
    volume = f"- **Volume:** {_share(block['volume'])} of the maximum volume"
    slope_limit_share = _share(block.get("slope_limit_volume") or 0.0)
    if slope_limit_share != _share(0.0):
        volume += f"; the slope limit took {slope_limit_share} of it"
    if after_another:
        volume += f"; {_share(block['volume_of_received'])} of what the earlier criteria left"
    return ["", *_performance_table(block, after_another), "", *([] if required is None else [required]), volume]


def _looks_at_targets(view: dict) -> bool:
    """Whether thresholding's ``summary["view"]`` is of a criterion that looks at targets (its regions are targets)."""
    return view.get("looks_at") == "targets"


def _view_kept_line(view: dict) -> str:
    """The view kept now and at the start; of the target surface for a criterion that looks at targets."""
    label = "View kept of the target surface" if _looks_at_targets(view) else "View kept"
    return f"- **{label}:** {_share(view.get('view_kept'))} (at the start: {_share(view.get('view_kept_start'))})"


def _region_kept_line(view: dict, region: dict) -> str:
    """The view kept toward one region, or of one target's surface."""
    label = f"View kept of {region.get('name')}" if _looks_at_targets(view) else f"View kept toward {region.get('name')}"
    return f"- **{label}:** {_share(region.get('view_kept'))} (at the start: {_share(region.get('view_kept_start'))})"


def _no_view_left_line(view: dict) -> str:
    """The test points that had a view on an empty site and have none left."""
    left, having = view.get("points_without_view_left", 0), view.get("points_with_view", 0)
    if _looks_at_targets(view):
        return (f"- **Test points that see no target any more:** {left:,} of {having:,} that see one on an empty "
                f"site")
    return f"- **Test points with no view left:** {left:,} of {having:,} that have a view on an empty site"


def _view_lines(view: dict, method: str) -> list:
    """The view kept in the Thresholding section of a view run, from thresholding's ``summary["view"]``."""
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
    """The line of the view rule: under view_from_height the test points counted from the height and the view they keep,
    under view_kept the share required (the chosen value of the curve) and the share reached."""
    counted = view.get("counted")
    if method == "view_from_height" and counted:
        return [f"- **Test points counted, from {counted['from_m']:g} m up:** {counted.get('points', 0):,} that "
                f"have a view on an empty site; they keep {_share(counted.get('view_kept'))} of it"]
    curve = view.get("curve")
    if method == "view_kept" and curve and curve.get("chosen") is not None:
        return [f"- **View required:** {100 * curve['chosen']:g}%, reached {_share(view.get('view_kept'))}"]
    return []


def _threshold_text(diag: dict, unit=None) -> str:
    """The threshold value of a thresholding diagnostic, with *unit*; under view_from_height it is a height, in m."""
    unit = "m" if diag.get("threshold_method") == "view_from_height" else unit
    return f"{diag.get('threshold_value', 0):.4g}" + (f" {unit}" if unit else "")


def _chain_view_lines(rows: list) -> list:
    """A short view block for each view criterion of a chain: its regions and cells, or its targets, samples and rays (from
    its preprocessing), the view kept now and at the start, the test points with no view left, the line of its rule (the
    test points counted under view_from_height, the share required and reached under view_kept) and, with more than one
    region or target, the view kept toward each."""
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


# For a view criterion with protect_hidden_views on.
_HIDDEN_VIEWS_LINE = ("- **Protect hidden views:** on. Existing buildings do not block sight lines; the terrain and the nearby "
                      "ground in front of a region still do")
# The same for a criterion that looks at targets.
_HIDDEN_VIEWS_LINE_OF_TARGETS = ("- **Protect hidden views:** on. Existing buildings do not block sight lines; the "
                                 "terrain and the targets themselves still do")


def _view_setup_lines(view: dict) -> list:
    """What a view criterion looks at, in the Preprocessing section and a chain's view blocks, from preprocessing's
    ``summary["view"]``: its regions and cells, or its targets, samples and the sight lines to them; and whether views
    existing buildings hide are protected."""
    if "targets" in view:
        lines = _view_targets_lines(view)
        hidden = _HIDDEN_VIEWS_LINE_OF_TARGETS
    else:
        lines = [_view_cells_line(view)]
        hidden = _HIDDEN_VIEWS_LINE
    if view.get("viewpoint") == "standing":
        left_out = view.get("points_left_out") or 0
        lines.append(f"- **Viewpoint:** a standing person, {view['person_height_m']:g} m above the test surfaces, in every direction"
                     + (f"; {left_out} test points on surfaces steeper than {view['standing_max_slope_deg']:g}° are left out" if left_out else ""))
    elif view.get("viewpoint") == "surface":
        lines.append("- **Viewpoint:** the test surface (a facade or window), in front of it")
    if view.get("protect_hidden_views"):
        lines.append(hidden)
    return lines


def _view_targets_lines(view: dict) -> list:
    """The targets of a view criterion, their samples and spacing, the sight lines traced to them, and how many of these
    the context and the terrain dropped and how many the targets themselves (of the rest), from preprocessing's
    ``summary["view"]``."""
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
    """The view regions and their cells, in the Preprocessing section and a chain's view blocks, from preprocessing's
    ``summary["view"]``."""
    regions = ", ".join(str(name) for name in view.get("regions", []))
    line = f"- **View regions:** {regions or _DASH}; {view.get('cells', 0):,} cells {view.get('cell_deg', 0):.3g} degrees wide"
    if view.get("cell_deg_wanted") is not None:
        line += f" (coarsened from {view['cell_deg_wanted']:.3g} degrees to stay within the cell limit)"
    return line


def _leaf_stage_dir(stage_dir: Path, thresholding_run_id: str):
    """*stage_dir* if its manifest was built from the given thresholding run, else None."""
    manifest_path = stage_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        upstream_run_id = json.loads(manifest_path.read_text(encoding="utf-8")).get("upstream_run_id")
    except (OSError, ValueError):
        return None
    return stage_dir if upstream_run_id == thresholding_run_id else None


_DASH = "-"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# The app's names for time_basis (messages.ts)
_TIME_BASES = {"standard": "Standard time", "daylight_saving": "Daylight saving time", "solar": "Solar time"}


def _time_basis_text(basis: str) -> str:
    return _TIME_BASES.get(basis, str(basis))


def _period_text(run_cfg: dict) -> str:
    """The analysis period in words, as the app's periodSummary: "21 Dec, 10 to 14 h"; "Every day, 22 to 2 h" for hours that
    cross midnight on a single date, which the engine runs on every day of the year."""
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
    """The JSON object at *path*; empty when the file is missing or unreadable."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _chain_rows(report_folder: Path, thr_dir: Path) -> list:
    """The criteria of a chain run, from ``criteria/chain.json`` and each criterion's folders: one dict per criterion, in
    order, with its ``name``, ``mode``, thresholding diagnostics (``diag``), preprocessing and thresholding wall time
    (``seconds``), the voxel size of its grid (``voxel_size``) and the ``view`` block of its preprocessing summary
    (``pre_view``); an empty dict or None for what a folder does not hold.
    Empty when there is no chain file, or its last criterion is not the thresholding run this report describes (the file
    belongs to an earlier run)."""
    criteria_folder = Path(report_folder) / "criteria"
    try:
        listed = json.loads((criteria_folder / "chain.json").read_text(encoding="utf-8"))["criteria"]
        last_run_id = json.loads((Path(thr_dir) / "manifest.json").read_text(encoding="utf-8")).get("run_id")
        if not listed or listed[-1]["thresholding_run_id"] != last_run_id:
            return []
    except (OSError, ValueError, KeyError, TypeError):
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


def _criteria_lines(rows: list) -> list:
    """The "Criteria" section of a chain run: one row per criterion, with the carving rule and the cutoff it resolved to."""
    note = ["Each criterion carves what the one before it kept. The Settings, Analysis and Carving sections are those of "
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
        cells = [str(position), row["name"], labelled(row["mode"], MODE_LABELS), rule, cutoff,
                 _DASH if started is None else f"{started:,}", _DASH if kept is None else f"{kept:,}"]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _chain_lines(rows: list) -> list:
    """The "Chain" section: the volume after each criterion and its share of the maximum volume (the filled voxels the
    first criterion started with); the last row is what the chain kept. Empty for a single criterion (its Thresholding
    section gives the same numbers) and when a criterion has no kept voxels or no voxel size, as in the service's chain
    summary. When a criterion reports its performance the table has two columns for it: the share required, a dash where a
    cutoff was given, and the share reached, which is what reaches that criterion's test surfaces after its own carving, as
    a share of what an empty site gives them."""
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
        line = f"| {position} | {row['name']} | {volume:,.1f} | {share} |"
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
    """Compile a human-readable run report from the stage diagnostics.

    Reads ``diagnostics/diagnostic.json`` from each stage directory (a
    missing file leaves that section empty), takes the configuration table
    from the config snapshot preprocessing saved (the settings the run
    used, not a config passed to a later stage), and writes a single
    ``run_report.md`` into *out_dir*.  The
    Export and Massing sections are added when *exporting_dir* and
    *massing_dir* are given.

    Returns the path to the written report.
    """
    from datetime import datetime

    lines = []
    lines.append("# Urban Solar Carver run report")
    now = datetime.now()
    lines.append(f"\n*Generated {now.day} {_MONTHS[now.month - 1]} {now.year}, {now:%H:%M}*\n")

    # --- Helper to load JSON safely ---
    def _load(stage_dir, subpath):
        p = Path(stage_dir) / subpath
        if p.is_file():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _load_diag(stage_dir):
        """Return (diagnostics, timings) for one stage; empty dicts if missing."""
        diag = _load(stage_dir, "diagnostics/diagnostic.json")
        return diag, diag.get("timings", {})

    # --- Configuration overview: the settings preprocessing ran with ---
    chain_rows = _chain_rows(Path(out_dir), Path(thr_dir))
    # In a run of several criteria the stage sections are those of the last one, and their headings say so.
    of_last = " of the last criterion" if len(chain_rows) > 1 else ""
    lines.append(f"## Settings{of_last}\n")
    run_cfg = _load(pre_dir, "diagnostics/config_snapshot.json")
    if run_cfg:
        lines.append("| Setting | Value |")
        lines.append("|-----------|-------|")
        mode = run_cfg.get("mode")
        # The sample spacing the run used: the manifest records it (an unset grid_step is half the voxel size).
        grid_step = _load(pre_dir, "manifest.json").get("grid_step")
        cfg_items = [
            ("Mode", labelled(mode, MODE_LABELS)),
            ("Voxel size", f"{run_cfg.get('voxel_size')} m"),
            ("Test point spacing", f"{grid_step} m"),
            ("Ray length", f"{run_cfg.get('ray_length')} m"),
            ("Ignore sun below", f"{run_cfg.get('min_altitude')}\u00b0"),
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
            # A snapshot written before time_basis existed was read in standard time.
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

    # --- Criteria of a chain run ---
    if chain_rows:
        lines.extend(_criteria_lines(chain_rows))
        lines.extend(_chain_view_lines(chain_rows))
        lines.extend(_chain_lines(chain_rows))

    # --- Preprocessing ---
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
        # In a chain each view criterion's regions are in its own block above; this section describes the last criterion's
        # preprocessing, so its regions would be said twice.
        if pre_summary.get("view") and not chain_rows:
            lines.extend(_view_setup_lines(pre_summary["view"]))
        dev = pre_summary.get("device")
        if dev:
            lines.append(f"- **Compute device:** {dev}")
        stats = pre_summary.get("score_stats", {})
        if stats and stats.get("count", 0) > 0:
            lines.append(f"- **Score range:** [{stats.get('min', 0):.4g}, {stats.get('max', 0):.4g}]")
            if "median" in stats:  # detailed stats (cfg.diagnostics=True)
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
        lines.extend(_context_lines(context))
        lines.pop()  # the block's closing blank line: the obstacles line may follow
    obstacles = pre_summary.get("sky_obstacles") if pre_summary else None
    if obstacles:
        lines.extend(_obstacle_lines(obstacles, with_heading=not context))
    if context or obstacles:
        lines.append("")

    # --- Thresholding ---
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
        if thr_summary.get("weight_unit"):
            lines.append(f"- **Sky patch weight unit:** {thr_summary['weight_unit']}")
        if thr_summary.get("view"):
            lines.extend(_view_lines(thr_summary["view"], method))
    if thr_timing:
        lines.append(f"- **Time:** {thr_timing.get('wall_seconds', 0):.1f}s")
    lines.append("")

    # --- Exporting ---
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

    # --- Massing ---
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
                lines.append("- **Footprint:** from the voxels (the mesh outline could not be read)")
        if m_timing:
            lines.append(f"- **Time:** {m_timing.get('wall_seconds', 0):.1f}s")
        lines.append("")

    # --- Total time ---
    if chain_rows:
        # Every criterion's preprocessing and thresholding, then the stages built from the last one.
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

    report_path = Path(out_dir) / "run_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
