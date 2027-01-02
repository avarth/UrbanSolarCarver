"""Write the numbers and plots of a run to the folder `diagnostics` of a stage.

Contents
--------
- `write_preprocessing_diagnostics` and `write_thresholding_diagnostics` write
  the file `diagnostic.json` and, if asked for, the plots.
- `save_histogram`, `save_sky_patch_weights` and `save_sky_patch_comparison`
  draw one kind of plot each.
- `score_statistics` and `warn_score_anomalies` examine the scores.

The plots are drawn without `matplotlib.pyplot`, because a stage can run in a
background thread. matplotlib is imported only when a plot is drawn, so that the
package loads without it.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import List, Union, Optional

import numpy as np
from ..settings.stage_settings import PreprocessingSettings, RunOptions
from ..run_context import report_issue
from ._util import write_json


def _new_figure(**kwargs):
    """Return an empty figure that can be drawn without a window."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig = Figure(**kwargs)
    FigureCanvasAgg(fig)
    return fig


def save_histogram(
    values: np.ndarray,
    out_dir: Union[str, Path],
    fname: str = "score_histogram.png",
    threshold_line: Optional[float] = None,
    title: str = "Score Distribution",
    xlabel: str = "Score",
) -> Optional[Path]:
    """Save a histogram of some values as a PNG file.

    Zeros are left out, and the plot gives their number as text. Negative values
    are left out too, without a message. If no value is positive, all are drawn.

    Parameters
    ----------
    values : np.ndarray
        NaN and infinite values are left out.
    out_dir : str or Path
        Created if needed.
    fname : str
    threshold_line : float, optional
        Value at which a vertical line is drawn.
    title, xlabel : str

    Returns
    -------
    Path or None
        The file. None if there are no finite values or if matplotlib is
        missing.
    """
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        return None
    d = Path(out_dir); d.mkdir(parents=True, exist_ok=True)
    path = d / fname
    flat = np.asarray(values, dtype=float).ravel()
    flat = flat[np.isfinite(flat)]
    if flat.size == 0:
        return None
    fig = _new_figure(figsize=(6, 3))
    ax = fig.subplots()
    zero_count = int((flat == 0).sum())
    positive = flat[flat > 0]
    ax.hist(positive if positive.size > 0 else flat, bins=80, color="#4c72b0", edgecolor="none", alpha=0.85)
    if zero_count > 0:
        pct = 100.0 * zero_count / flat.size
        ax.annotate(
            f"{zero_count} voxels at 0 ({pct:.0f}%)",
            xy=(0.02, 0.95), xycoords="axes fraction",
            fontsize=7, color="gray", va="top",
        )
    if threshold_line is not None:
        ax.axvline(threshold_line, color="red", linewidth=1.5, linestyle="--", label=f"threshold = {threshold_line:.4g}")
        ax.legend(fontsize=8)
    ax.set_title(title, fontsize=10)
    ax.set_xlabel(xlabel)
    ax.set_ylabel("Count")
    fig.tight_layout()
    fig.savefig(str(path), dpi=120)
    return path


def warn_score_anomalies(scores: np.ndarray, context: str = "preprocessing") -> dict:
    """Report scores that are NaN or infinite.

    Such scores point to a fault in the geometry or the weights. A voxel is
    kept if its score is at or below the cutoff. This is never true for NaN or
    plus infinity, so such a voxel is carved at every cutoff on the scores,
    unless it is in the kept volume.

    Parameters
    ----------
    scores : np.ndarray
    context : str
        Name of the stage, for the message.

    Returns
    -------
    dict
        The numbers of both as `nan_count` and `inf_count`.
    """
    nan_count = int(np.isnan(scores).sum())
    inf_count = int(np.isinf(scores).sum())
    if nan_count or inf_count:
        total = scores.size
        report_issue(
            "nonfinite_scores",
            f"{context}: scores contain {nan_count} NaN and {inf_count} Inf "
            f"values ({100.0 * (nan_count + inf_count) / max(total, 1):.2f}% "
            f"of {total} voxels). Check input geometry and weights; "
            f"NaN and +Inf voxels will always be carved.",
            percent=f"{100.0 * (nan_count + inf_count) / max(total, 1):.2f}",
        )
    return {"nan_count": nan_count, "inf_count": inf_count}


def score_statistics(values: np.ndarray, detailed: bool = True) -> dict:
    """Return statistics of the scores.

    Parameters
    ----------
    values : np.ndarray
        NaN and infinite values are left out.
    detailed : bool
        Add the median, the standard deviation and the percentiles 5, 25, 75 and
        95. These are slower for a large grid.

    Returns
    -------
    dict
        Number of values, minimum, maximum, mean, and the number and share of
        the values that are not 0. Only `count`, with the value 0, if no value
        is finite.
    """
    flat = np.asarray(values, dtype=float).ravel()
    finite = flat[np.isfinite(flat)]
    if finite.size == 0:
        return {"count": 0}
    stats = {
        "count": int(finite.size),
        "min": float(finite.min()),
        "max": float(finite.max()),
        "mean": float(finite.mean()),
        "nonzero_count": int((finite != 0).sum()),
        "nonzero_fraction": float((finite != 0).mean()),
    }
    if detailed:
        stats.update({
            "median": float(np.median(finite)),
            "std": float(finite.std()),
            "p5": float(np.percentile(finite, 5)),
            "p25": float(np.percentile(finite, 25)),
            "p75": float(np.percentile(finite, 75)),
            "p95": float(np.percentile(finite, 95)),
        })
    return stats


def _plot_tregenza_hemisphere(
    w: np.ndarray,
    title: str,
    cbar_label: str,
    path: Path,
    cmap: str = "viridis",
    vmin: Optional[float] = None,
    vmax: Optional[float] = None,
    north_deg: float = 0.0,
) -> Path:
    """Draw one value per sky patch on a plan of the sky.

    The centre of the plan is the zenith and its edge is the horizon. The
    distance from the edge is proportional to the altitude angle.

    Parameters
    ----------
    w : (145,) array
        Values in the order of the patches (see sky_patches.py).
    title, cbar_label : str
        Title of the plot and label of the colour scale.
    path : Path
        PNG file to write. Its folder must exist.
    cmap : str
        Name of a colour map of matplotlib.
    vmin, vmax : float, optional
        Ends of the colour scale. Without them, the range of `w`.
    north_deg : float
        Direction of north in degrees clockwise from +Y.

    Returns
    -------
    Path
        The same path.

    Notes
    -----
    The direction +Y of the model is at the top. The letters N, E, S and W show
    the compass directions, so N is at the top only if `north_deg` is 0.
    """
    import matplotlib as _mpl

    ring_counts = [30, 30, 24, 24, 18, 12, 6]  # Patches in each row.
    zenith = w[-1]
    wmin = float(w.min()) if vmin is None else float(vmin)
    wmax = float(w.max()) if vmax is None else float(vmax)
    _norm = _mpl.colors.Normalize(vmin=wmin, vmax=wmax)
    _cmap = _mpl.colormaps[cmap]

    fig = _new_figure(figsize=(5, 5))
    ax = fig.add_subplot(111, projection="polar")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    ax.set_thetagrids([(north_deg + turn) % 360 for turn in (0, 90, 180, 270)], labels=["N", "E", "S", "W"])
    ax.set_rlim(0.0, 1.0)
    alt_deg = np.array([0, 30, 60, 90], dtype=float)
    r_ticks = 1.0 - alt_deg / 90.0
    ax.set_rgrids(r_ticks, labels=[f"{int(a)}\u00b0" for a in alt_deg], angle=22.5)
    ax.set_rlabel_position(22.5)
    # Thin circles at the middle of each row.
    tregenza_alt = np.array([6, 18, 30, 42, 54, 66, 78], dtype=float)
    tt = np.linspace(0, 2 * np.pi, 361)
    for rr in 1.0 - tregenza_alt / 90.0:
        ax.plot(tt, np.full_like(tt, rr), linewidth=0.3, alpha=0.3, color="k")
    # Each of the seven rows is 12 degrees high. The zenith patch covers the
    # altitudes from 84 to 90 degrees.
    band_edges_deg = np.arange(0.0, 85.0, 12.0)
    r_edges = 1.0 - band_edges_deg / 90.0
    idx = 0
    for r_i, m in enumerate(ring_counts):
        r1, r2 = r_edges[r_i], r_edges[r_i + 1]
        width = 2 * np.pi / m
        for j in range(m):
            ax.bar(
                x=j * width,  # The first patch of each row is centred on +Y.
                height=r1 - r2,
                width=width,
                bottom=r2, align="center", edgecolor="none",
                color=_cmap(_norm(w[idx])),
            )
            idx += 1
    # The zenith patch.
    ax.bar(x=0.0, height=r_edges[-1], width=2 * np.pi,
           bottom=0.0, align="edge", edgecolor="none",
           color=_cmap(_norm(zenith)))
    sm = _mpl.cm.ScalarMappable(norm=_norm, cmap=_cmap)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label(cbar_label)
    ax.set_title(title, fontsize=10, pad=15)
    fig.savefig(str(path), bbox_inches="tight", dpi=120)
    return path


def _get_tregenza_solid_angles() -> np.ndarray:
    """Return the solid angles of the 145 sky patches in steradians."""
    from ..sun_and_sky.sky_patches import tregenza_solid_angles
    return tregenza_solid_angles()


def save_sky_patch_weights(
    patch_weights: np.ndarray,
    out_dir: Union[str, Path],
    fname: str = "sky_patch_weights.png",
    weight_unit: str = "W/m²",
    north_deg: float = 0.0,
) -> Optional[List[Path]]:
    """Save two plots of the weights of the sky patches.

    The first shows the weights as they are given, before they are divided among
    the rays of a patch or multiplied by the cosine of incidence. The second
    shows the weights divided by the solid angles of the patches. Patches of
    different size can only be compared in the second.

    Parameters
    ----------
    patch_weights : (145,) array
    out_dir : str or Path
        Created if needed.
    fname : str
        Name of the first plot. The second has `_intensity` before the ending.
    weight_unit : str
        Unit of the weights, for the colour scale.
    north_deg : float
        Direction of north in degrees clockwise from +Y.

    Returns
    -------
    list of Path or None
        Both files. None if matplotlib is missing.
    """
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        return None

    w = np.asarray(patch_weights, dtype=float).reshape(-1)
    paths: List[Path] = []
    weight_path = d / fname
    _plot_tregenza_hemisphere(
        w, title="Weight of each sky patch",
        cbar_label=f"Weight [{weight_unit}]", path=weight_path, north_deg=north_deg,
    )
    paths.append(weight_path)
    omega = _get_tregenza_solid_angles()
    intensity = np.where(omega > 0, w / omega, 0.0)
    base, ext = fname.rsplit(".", 1)
    intensity_path = d / f"{base}_intensity.{ext}"
    _plot_tregenza_hemisphere(
        intensity, title="Weight of each sky patch per steradian",
        cbar_label=f"Weight per steradian [{weight_unit}/sr]",
        path=intensity_path, north_deg=north_deg,
    )
    paths.append(intensity_path)
    return paths


def save_sky_patch_comparison(
    weights_a: np.ndarray,
    weights_b: np.ndarray,
    out_dir: Union[str, Path],
    labels: tuple = ("A", "B"),
    fname: str = "sky_patch_comparison.png",
    north_deg: float = 0.0,
) -> Optional[tuple]:
    """Save a plot of the difference between two sets of sky patch weights.

    Both sets are divided by their sums first. The plot therefore shows how the
    share of each patch changes, and not how the total changes. Red patches have
    a larger share in `weights_b`.

    Parameters
    ----------
    weights_a, weights_b : (145,) arrays
    out_dir : str or Path
        Created if needed.
    labels : tuple of str
        Names of the two sets, for the title.
    fname : str
    north_deg : float
        Direction of north in degrees clockwise from +Y.

    Returns
    -------
    tuple of (Path, dict) or None
        The file and four numbers. None if matplotlib is missing.

        - `mass_redistributed_pct`: half the sum of the absolute differences of
          the shares, in percent. This is the part of the total weight that lies
          in other patches.
        - `patches_over_20pct`: number of patches whose share changes by more
          than 20 % of its value in `weights_a`.
        - `rel_change_min_pct`, `rel_change_max_pct`: smallest and largest
          change of a share, in percent of its value in `weights_a`. Negative
          if the share is smaller in `weights_b`.

        Patches without weight in `weights_a` have no relative change and do not
        count in the last three.

    Raises
    ------
    ValueError
        If a set does not have 145 weights, or if its sum is not above 0.
    """
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        return None

    a = np.asarray(weights_a, dtype=float).reshape(-1)
    b = np.asarray(weights_b, dtype=float).reshape(-1)
    if a.size != 145 or b.size != 145:
        raise ValueError(
            f"expected two 145-patch Tregenza weight sets, got {a.size} and {b.size}"
        )
    if a.sum() <= 0 or b.sum() <= 0:
        raise ValueError("patch weights must have positive total mass")

    na, nb = a / a.sum(), b / b.sum()
    diff = nb - na
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.where(na > 1e-12, diff / na * 100.0, np.nan)
    stats = {
        "mass_redistributed_pct": float(np.abs(diff).sum() / 2 * 100),
        "patches_over_20pct": int(np.nansum(np.abs(rel) > 20)),
        "rel_change_min_pct": float(np.nanmin(rel)),
        "rel_change_max_pct": float(np.nanmax(rel)),
    }

    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    lim = float(np.abs(diff).max()) or 1.0
    path = _plot_tregenza_hemisphere(
        diff,
        title=f"Sky-share difference: {labels[1]} − {labels[0]}\n"
              f"(red = {labels[1]} weights this direction more)",
        cbar_label="Δ normalized patch weight",
        path=d / fname,
        cmap="RdBu_r", vmin=-lim, vmax=lim, north_deg=north_deg,
    )
    return path, stats


@dataclass(frozen=True)
class PreprocessingPlotInputs:
    """Data for the plots of preprocessing.

    Attributes
    ----------
    raw_scores : np.ndarray
        Scores before smoothing, of the voxels of the maximum volume.
    patch_weights : np.ndarray or None
        Weights of the sky patches, or of the view cells or samples in the view
        mode. None for sun hours and the angle rule.
    weight_unit, score_unit : str
    """
    raw_scores: np.ndarray
    patch_weights: Optional[np.ndarray]
    weight_unit: str
    score_unit: str


@dataclass(frozen=True)
class ThresholdingPlotInputs:
    """Data for the plot of thresholding.

    Attributes
    ----------
    occupied_scores : np.ndarray
        Values of the voxels that the criterion received. They are the scores,
        smoothed if the mode smooths them, or heights under `view_from_height`.
        A negative height means that no sight line crosses the voxel.
    threshold_value : float
        The cutoff, or the height in metres.
    method : str
        Name of the carving rule.
    score_unit : str
        Unit of the values.
    """
    occupied_scores: np.ndarray
    threshold_value: float
    method: str
    score_unit: str


def write_preprocessing_diagnostics(summary: dict, folder: Path, settings: PreprocessingSettings,
                                    options: RunOptions,
                                    plot_inputs: PreprocessingPlotInputs) -> None:
    """Write `diagnostic.json` and the plots of preprocessing.

    With `diagnostic_plots`, these are a histogram of the scores and two plots
    of the sky patch weights. Benefit with simulated weights has a third one
    (see `_write_simulated_weights_comparison`). Sun hours, the angle rule and
    the view mode have only the histogram.

    Parameters
    ----------
    summary : dict
        Content of `diagnostic.json`. The paths of the plots that are drawn are
        added to a copy. Without matplotlib, no plot is drawn.
    folder : Path
        Created if needed.
    settings : PreprocessingSettings
    options : RunOptions
    plot_inputs : PreprocessingPlotInputs
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    summary = dict(summary)
    if options.diagnostic_plots:
        patch_weights = plot_inputs.patch_weights
        # In the view mode, the weights are not those of the 145 sky patches.
        if patch_weights is not None and patch_weights.size > 0 and settings.mode != "view":
            images = save_sky_patch_weights(
                patch_weights, folder, weight_unit=plot_inputs.weight_unit, north_deg=settings.north_deg)
            if images is not None:
                summary["sky_patch_images"] = [str(path) for path in images]
            if settings.mode == "benefit" and settings.simulated_weights_path:
                _write_simulated_weights_comparison(summary, folder, settings, patch_weights)
        histogram = save_histogram(plot_inputs.raw_scores, folder, "score_histogram.png",
                                   title=f"Raw Scores ({settings.mode})", xlabel=f"Score [{plot_inputs.score_unit}]")
        if histogram is not None:
            summary["score_histogram"] = str(histogram)
    write_json(folder, "diagnostic.json", summary)


def _write_simulated_weights_comparison(summary: dict, folder: Path, settings: PreprocessingSettings,
                                        patch_weights: np.ndarray) -> None:
    """Plot how simulated weights differ from those of a balance temperature.

    In the mode benefit, the hours in which the sun is useful come from a
    simulated room or from a balance temperature (see
    `compute_EPW_based_weights`). This function computes the weights of the
    second way with the same settings and compares the two. The path of the
    plot and the numbers of the comparison are added to `summary`.

    There is no plot if one of the two sets of weights is all 0, because shares
    of 0 do not exist. An example is an analysis period without an hour colder
    than `balance_temperature` - `balance_offset`.
    """
    import torch
    from ..sun_and_sky.sun import sample_period
    from ..envelope.scoring import get_weights
    from ..settings.site_location import site_of
    _, hours_of_year = sample_period(settings)
    simple = get_weights(
        "benefit", device=torch.device("cpu"),
        epw_file=settings.epw_path, hoys=hours_of_year,
        balance_temperature=settings.balance_temperature,
        balance_offset=settings.balance_offset,
        north_deg=settings.north_deg,
        include_harm=settings.include_harm,
        site=site_of(settings),
    ).cpu().numpy()
    simulated = np.asarray(patch_weights, dtype=float)
    if simple.sum() <= 0 or simulated.sum() <= 0:
        return
    comparison = save_sky_patch_comparison(
        simple, simulated, folder,
        labels=("simple (balance point)", "simulated"), north_deg=settings.north_deg,
    )
    if comparison is not None:
        comparison_path, comparison_stats = comparison
        summary["sky_patch_comparison_image"] = str(comparison_path)
        summary["sky_patch_comparison_stats"] = comparison_stats


def write_thresholding_diagnostics(summary: dict, folder: Path, plot_inputs: ThresholdingPlotInputs,
                                   diagnostic_plots: bool) -> None:
    """Write `diagnostic.json` and the histogram of thresholding.

    Parameters
    ----------
    summary : dict
        Content of `diagnostic.json`. If the plot is drawn, its path is added to
        a copy.
    folder : Path
        Created if needed.
    plot_inputs : ThresholdingPlotInputs
    diagnostic_plots : bool
        Draw the histogram.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    summary = dict(summary)
    if diagnostic_plots:
        if plot_inputs.method == "view_from_height":
            title = "Height of the highest view through each voxel"
            xlabel = "Height above the lowest test point [m]"
        else:
            title = f"Voxel scores, threshold={plot_inputs.threshold_value:.4g} ({plot_inputs.method})"
            xlabel = f"Score [{plot_inputs.score_unit}]"
        histogram = save_histogram(
            plot_inputs.occupied_scores, folder, "threshold_histogram.png",
            threshold_line=plot_inputs.threshold_value, title=title, xlabel=xlabel,
        )
        if histogram is not None:
            summary["threshold_histogram"] = str(histogram)
    write_json(folder, "diagnostic.json", summary)
