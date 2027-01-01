"""Carve for a view and measure the view that is kept.

The user gives a cutoff, the share of the view to keep (``view_kept``), or a
height (``view_from_height``). The test points at or above this height are to
keep their whole view.

Sight lines go from the test points to the view regions or view targets. Each
has a weight, and it is open if neither a voxel nor the surroundings block it.
The sum of the weights of the open sight lines is called the open weight:

    view kept = open weight after carving / open weight on an empty site

Heights are in metres above the lowest test point. Arrays of open weights have
the shape (regions, points). In a run with view targets, the targets take the
place of the regions. The Background of carving.py and that of thresholding.py
explain the other terms.

Preprocessing stores a view measure: the test points, the directions or samples
to look at, the sight lines that are blocked whatever is built, and the open
weights on an empty site. With it, any set of voxels can be measured without the
meshes.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ..errors import StageChainError
from ..run_context import report_issue
from ..envelope.view_curve import bins_of, candidate_cutoffs, view_kept_per_candidate, volume_kept_per_candidate
from ..envelope.view_measure import ViewMeasure, view_summary
from ._performance_readout import cutoff_carving_nothing, parts_of
from ._stage_io import LoadedManifest
from ._threshold_shared import (
    Carving, Criterion, Masks, Voxels, carve_at_cutoff, carves_everything, carves_nothing, report_share,
)
from ._util import percent_below

# Tolerance for comparing shares of the view. The weights are added in varying
# order, which changes the last digits of a sum.
_VIEW_KEPT_TOLERANCE = 1e-9
# Largest loss of view that is not reported, as a share of the view of the
# counted test points. These are the points at or above the height of
# `view_from_height`.
_COUNTED_VIEW_TOLERANCE = 1e-6
# Largest number of points of the curve in the run summary.
_CURVE_POINTS = 64


class _Curve(NamedTuple):
    """View and volume kept at a series of cutoffs, before the slope limit.

    Attributes
    ----------
    cutoffs : np.ndarray
        Cutoffs in ascending order.
    view_kept : np.ndarray
        View kept at each cutoff. A higher cutoff never keeps more view.
    volume_kept : np.ndarray
        Share of the received voxels that is kept at each cutoff. In a chain
        this is not the share of the maximum volume.
    view_at_start : float
        View kept if nothing is carved.
    """
    cutoffs: np.ndarray
    view_kept: np.ndarray
    volume_kept: np.ndarray
    view_at_start: float


class _ViewBefore(NamedTuple):
    """View on an empty site, before carving and, if needed, at many cutoffs.

    Attributes
    ----------
    empty : np.ndarray
        Open weight on an empty site.
    start : np.ndarray
        Open weight with all received voxels in place.
    curve : _Curve or None
        View and volume kept at many cutoffs. None if the user gave a cutoff, if
        no test point has a view on an empty site, or if no voxel can be carved.
        Under ``view_kept`` also None if no voxel that can be carved has a value
        above 0.
    """
    empty: np.ndarray
    start: np.ndarray
    curve: _Curve | None

    @property
    def has_view(self) -> bool:
        """Return whether any test point has a view on an empty site."""
        return float(self.empty.sum()) > 0.0

    @property
    def share_at_start(self) -> float:
        """Return the view kept if nothing is carved."""
        if self.curve is not None:
            return self.curve.view_at_start
        return float(self.start.sum()) / float(self.empty.sum())


def carve_view(criterion: Criterion) -> Carving:
    """Carve for one criterion of the view mode.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.

    Returns
    -------
    Carving
        Its summary has a ``view`` block.

    Raises
    ------
    StageChainError
        If the file `view_measure.npz` of the preprocessing run is missing.
    """
    return carve_measured(criterion, _load_measure(criterion.pre))


def carve_measured(criterion: Criterion, measure: ViewMeasure) -> Carving:
    """Carve for one criterion and measure the view that it keeps.

    Also writes `view_cells_open.npz`, if preprocessing stored the open weight
    of each view cell or sample on an empty site.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    measure : ViewMeasure
        View measure of the preprocessing run.

    Returns
    -------
    Carving
        Its summary has a ``view`` block.
    """
    method = criterion.threshold.method
    if method == "cutoff":
        # Without a callback, each trace reports its own progress.
        before = _measure_before(criterion, measure, None)
        carving, curve = carve_at_cutoff(criterion), None
        now, open_of_cell = _measure_after(criterion, measure, before, carving.masks.final, None)
    else:
        rule = _keep_share if method == "view_kept" else _keep_from_height
        part = parts_of(report_share)
        before = _measure_before(criterion, measure, part(0.0, 0.5))
        carving, curve = rule(criterion, measure, before)
        now, open_of_cell = _measure_after(criterion, measure, before, carving.masks.final, part(0.5, 1.0))
        report_share(1.0)

    from_height = float(criterion.threshold.value) if method == "view_from_height" else None
    view = view_summary(before.empty, before.start, now, measure.points[:, 2], measure.region_names,
                        counted_from_m=from_height)
    view["curve"] = curve
    if measure.targets is not None:
        view["looks_at"] = "targets"
    if from_height is not None:
        _warn_of_lost_view(from_height, view["counted"]["view_kept"])

    cells_path = None
    if open_of_cell is not None:
        cells_path = criterion.out_path / "view_cells_open.npz"
        _save_view_cells(cells_path, measure, open_of_cell)
    return replace(carving, summary={"view": view}, view_cells_open_path=cells_path)


def _measure_before(criterion: Criterion, measure: ViewMeasure, progress) -> _ViewBefore:
    """Measure the view before carving and, for the view rules, at many cutoffs.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    measure : ViewMeasure
        View measure of the preprocessing run.
    progress : callable or None
        Called with the share of the work that is done.

    Returns
    -------
    _ViewBefore

    Notes
    -----
    A voxel is carved if its value is above the cutoff. A sight line is
    therefore open if all voxels that it crosses have values above the cutoff.
    It is enough to know the smallest of these values. One trace finds it for
    every sight line, and gives the view kept at all cutoffs.

    The slope limit is left out, because it depends on the shape of the mask and
    not on the values. If one is set, it carves more afterwards. The view kept
    can then be larger than the share that the user asked for.
    """
    voxels, compared, device = criterion.voxels, criterion.masking.compared, criterion.options.device
    empty = measure.open_empty
    if empty is None:
        # Files of earlier versions lack the open weight on an empty site. If
        # there is a progress callback, this extra trace does not call it.
        # Otherwise the progress bar would reach the end of this part too early
        # and then stand still.
        silent = None if progress is None else (lambda share: None)
        empty = measure.open_weight(np.zeros(voxels.received.shape, dtype=np.uint8), device=device, progress=silent)
    total = float(empty.sum())

    cutoffs = np.zeros(0, dtype=np.float32)
    if total > 0.0 and not voxels.nothing_to_decide:
        cutoffs = _curve_cutoffs(criterion)
    if not cutoffs.size:
        return _ViewBefore(empty, measure.open_weight(voxels.received, device=device, progress=progress), None)

    # A protected voxel is never carved, so it blocks its sight lines at every
    # cutoff. Minus infinity is below every cutoff.
    values = np.where(voxels.protected, np.float32(-np.inf), compared)
    histogram, start = measure.open_curve(
        bins_of(values, voxels.received, cutoffs), len(cutoffs) + 1, device=device, progress=progress)
    return _ViewBefore(empty, start, _Curve(
        cutoffs, view_kept_per_candidate(histogram, total), volume_kept_per_candidate(values, voxels.received, cutoffs),
        view_at_start=float(histogram[-1]) / total))


def _measure_after(criterion: Criterion, measure: ViewMeasure, before: _ViewBefore, mask: np.ndarray,
                   progress) -> tuple[np.ndarray, np.ndarray | None]:
    """Measure the view past the voxels that the final mask keeps.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    measure : ViewMeasure
        View measure of the preprocessing run.
    before : _ViewBefore
        View before carving.
    mask : np.ndarray
        Final mask.
    progress : callable or None
        Called with the share of the work that is done.

    Returns
    -------
    open_now : np.ndarray
        Open weight after carving. If nothing was carved, it is exactly that
        before carving.
    open_of_cell : np.ndarray or None
        Open weight per view cell or sample. None if preprocessing did not store
        these values for an empty site.
    """
    has_cells = measure.open_empty_of_cell is not None and measure.north_deg is not None
    carved = not np.array_equal(mask, criterion.voxels.received)
    if not carved and not has_cells:
        return before.start, None
    now, open_of_cell = measure.open_by_cell(mask, device=criterion.options.device, progress=progress)
    return now if carved else before.start, open_of_cell if has_cells else None


def _keep_share(criterion: Criterion, measure: ViewMeasure, before: _ViewBefore) -> tuple[Carving, dict | None]:
    """Carve the least that keeps the share of the view that the user asked for.

    The highest cutoff that keeps this share is taken from the curve. If no
    cutoff keeps it, the highest one that keeps the most is taken and an issue
    is reported. The slope limit, if set, then carves more.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    measure : ViewMeasure
        View measure of the preprocessing run.
    before : _ViewBefore
        View before carving, with its curve.

    Returns
    -------
    carving : Carving
        The masks and the cutoff.
    curve : dict or None
        Curve for the run summary.
    """
    voxels, masking, curve = criterion.voxels, criterion.masking, before.curve
    if voxels.nothing_to_decide:
        return carve_at_cutoff(criterion), None
    carves_none = cutoff_carving_nothing(masking.compared[voxels.decide])
    if not before.has_view:
        _warn_of_no_view(measure)
        return Carving(carves_none, masking.at(carves_none)), None

    asked = float(criterion.threshold.value)
    most = before.share_at_start if curve is None else float(curve.view_kept[0])
    reached = most >= asked - _VIEW_KEPT_TOLERANCE
    if not reached:
        report_issue(
            "view_kept_not_reached",
            f"thresholding: the view kept is {100 * most:.1f}% at most, less than the {100 * asked:.1f}% asked for. "
            "The result carves the least that keeps this much.",
            most_percent=f"{100 * most:.1f}",
        )
    target = (asked if reached else most) - _VIEW_KEPT_TOLERANCE
    if before.share_at_start >= target:
        cutoff, chosen = carves_none, None
    else:
        # The last of these cutoffs is the highest and carves the least.
        chosen = int(np.nonzero(curve.view_kept >= target)[0][-1])
        cutoff = float(curve.cutoffs[chosen])
    masks = masking.at(cutoff)
    _warn_of_share(before, reached, masks, voxels)
    if curve is None:
        return Carving(cutoff, masks), None
    last = len(curve.cutoffs) - 1
    # The view kept is the horizontal axis of this curve. It rises from the
    # highest cutoff to the lowest, so the order is reversed.
    shown = _thinned(len(curve.cutoffs), last if chosen is None else chosen)[::-1]
    return Carving(cutoff, masks), _curve_block(criterion, "view_kept", curve.view_kept, curve, shown)


def _keep_from_height(criterion: Criterion, measure: ViewMeasure, before: _ViewBefore) -> tuple[Carving, dict | None]:
    """Carve what blocks the view from test points at or above a height.

    The value of a voxel is the height of the highest test point that has a
    sight line through it. The voxel is carved if this height is at or above the
    one that the user asked for.

    The parameters and results are those of :func:`_keep_share`. The value
    reported in the carving is the height in metres.
    """
    voxels, height, top = criterion.voxels, float(criterion.threshold.value), criterion.pre.manifest.view_points_top_m
    has_view = before.has_view or voxels.nothing_to_decide
    if not has_view:
        _warn_of_no_view(measure)
    above_points = top is not None and height > top
    if above_points:
        report_issue(
            "view_height_above_points",
            f"thresholding: views are to be kept from {height:g} m up, above the highest test point "
            f"({top:g} m above the lowest), so no test point is counted and no voxel is carved for the views.",
            from_height_m=f"{height:g}", highest_point_m=f"{top:g}",
        )
    masks = criterion.masking.at(float(_cutoff_below(height)))
    if has_view and not above_points and not voxels.nothing_to_decide:
        _warn_of_height(height, masks, voxels)
    block = None
    if before.curve is not None:
        block = _curve_block(criterion, "height_m", _curve_heights(top, height), before.curve,
                             np.arange(len(before.curve.cutoffs)))
    return Carving(height, masks, value_unit="m"), block


def _curve_cutoffs(criterion: Criterion) -> np.ndarray:
    """Return the cutoffs at which the curve of a view rule is measured.

    The array is empty if the user gave a cutoff. Under ``view_kept`` it is also
    empty if no voxel that can be carved has a value above 0.
    """
    method = criterion.threshold.method
    if method == "view_kept":
        return candidate_cutoffs(criterion.masking.compared[criterion.voxels.decide])
    if method == "view_from_height":
        return _cutoff_below(_curve_heights(criterion.pre.manifest.view_points_top_m, float(criterion.threshold.value)))
    return np.zeros(0, dtype=np.float32)


def _cutoff_below(height):
    """Return the cutoff that carves the voxels whose value is `height` or more.

    A voxel at the cutoff is kept, so the cutoff must be below `height` itself.
    It is the next smaller float32 number, because the heights are stored as
    float32.
    """
    return np.nextafter(np.asarray(height).astype(np.float32), np.float32(-np.inf))


def _curve_block(criterion: Criterion, against: str, values: np.ndarray, curve: _Curve, shown: np.ndarray) -> dict:
    """Return the curve in the form of the run summary.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    against : str
        Name of the horizontal axis, ``"view_kept"`` or ``"height_m"``.
    values : np.ndarray
        Position of each cutoff on that axis.
    curve : _Curve
        View and volume kept at each cutoff.
    shown : np.ndarray
        Indices of the cutoffs to include, in the order of the points.

    Returns
    -------
    dict
    """
    return {
        "against": against,
        "points": [{"value": float(values[i]), "view_kept": float(curve.view_kept[i]),
                    "volume_kept": float(curve.volume_kept[i])} for i in shown],
        "chosen": float(criterion.threshold.value),
        "before_slope_limit": criterion.masking.max_slope_deg is not None,
    }


def _curve_heights(top_m: float | None, chosen_m: float) -> np.ndarray:
    """Return the heights at which the ``view_from_height`` curve is measured.

    Parameters
    ----------
    top_m : float or None
        Height of the highest test point above the lowest one.
    chosen_m : float
        Height that the user asked for. It is always included.

    Returns
    -------
    np.ndarray
        At most ``_CURVE_POINTS`` heights in ascending order. Only `chosen_m` if
        `top_m` is 0 or None.
    """
    if not top_m or top_m <= 0.0:
        return np.array([float(chosen_m)])
    steps = np.linspace(0.0, float(top_m), _CURVE_POINTS)
    if np.float32(chosen_m) in steps.astype(np.float32):
        return steps
    return np.unique(np.append(np.linspace(0.0, float(top_m), _CURVE_POINTS - 1), float(chosen_m)))


def _thinned(count: int, chosen: int) -> np.ndarray:
    """Pick at most ``_CURVE_POINTS`` evenly spaced indices below `count`.

    The index `chosen` is always included.
    """
    if count <= _CURVE_POINTS:
        return np.arange(count)
    steps = np.round(np.linspace(0, count - 1, _CURVE_POINTS - 1)).astype(np.int64)
    return np.union1d(steps, [chosen])


def _warn_of_no_view(measure: ViewMeasure) -> None:
    """Report an issue because no test point has a view on an empty site."""
    if measure.targets is not None:
        report_issue(
            "view_no_open_rays",
            "thresholding: no test point sees any view target on an empty site, so there is no view to "
            "keep. Nothing is carved. Check the side the targets' faces face.",
            looking_at="targets")
    else:
        report_issue(
            "view_no_open_rays",
            "thresholding: no test point sees any view region on an empty site, so there is no view to "
            "keep. Nothing is carved. A test surface facing up sees no region below the horizon.",
            looking_at="regions")


def _warn_of_share(before: _ViewBefore, reached: bool, masks: Masks, voxels: Voxels) -> None:
    """Report an issue if ``view_kept`` carves nothing or everything.

    Carving nothing is tested before the slope limit, and carving everything on
    the final mask (see `warn_of_cutoff`). If the share was not reached, another
    issue says so, and carving nothing is not reported too.
    """
    if carves_nothing(masks.by_cutoff, voxels):
        if reached:
            report_issue(
                "nothing_carved",
                f"The view asked for is already kept without carving: "
                f"{100 * float(before.start.sum()) / float(before.empty.sum()):.0f}% of the view is kept.",
                rule="view_kept")
    elif carves_everything(masks.final, voxels):
        # Keep two separate calls. tools/write_app_test_service_data.py reads
        # the values of each case from this source code.
        if masks.final.any():
            report_issue(
                "everything_carved",
                "Keeping the view asked for carves every voxel this criterion decides. "
                "Only the voxels it does not decide are kept.",
                rule="view_kept", others_remain=True)
        else:
            report_issue(
                "everything_carved",
                "Keeping the view asked for removes the whole volume. Every voxel is carved.",
                rule="view_kept", others_remain=False)


def _warn_of_height(height: float, masks: Masks, voxels: Voxels) -> None:
    """Report an issue if ``view_from_height`` carves nothing or everything.

    Carving nothing is tested before the slope limit, and carving everything on
    the final mask (see `warn_of_cutoff`).
    """
    if carves_nothing(masks.by_cutoff, voxels):
        beside_kept_volume = bool(voxels.protected.any())
        which = "No voxel this criterion decides stands" if beside_kept_volume else "No voxel stands"
        report_issue(
            "nothing_carved",
            f"{which} on a sight line of the test points from {height:g} m up, so "
            f"nothing is carved.",
            rule="view_from_height", from_height_m=f"{height:g}", beside_kept_volume=beside_kept_volume)
    elif carves_everything(masks.final, voxels):
        others_remain = bool(masks.final.any())
        carved = ("carves every voxel this criterion decides. Only the voxels it does not decide are kept."
                  if others_remain else "removes the whole volume. Every voxel is carved.")
        report_issue(
            "everything_carved",
            f"Keeping every view from {height:g} m up {carved} "
            f"A greater height counts fewer test points and keeps more.",
            rule="view_from_height", from_height_m=f"{height:g}", others_remain=others_remain)


def _warn_of_lost_view(height: float, kept: float | None) -> None:
    """Report an issue if the test points from a height up lose some view.

    Parameters
    ----------
    height : float
        Height that the user asked for.
    kept : float or None
        Share of the view that these points keep. None if they have no view.
    """
    if kept is not None and kept < 1.0 - _COUNTED_VIEW_TOLERANCE:
        report_issue(
            "view_counted_points_lose_view",
            f"thresholding: the test points from {height:g} m up keep {_percent_short_of_all(kept)}% "
            f"of their view, not all of it. The kept volume holds voxels on their sight lines, and these are "
            f"never carved.",
            from_height_m=f"{height:g}", kept_percent=_percent_short_of_all(kept),
        )


def _percent_short_of_all(share: float) -> str:
    """Write a share below 1 as a percentage that does not round up to 100.

    It has one decimal, or more if needed.
    """
    return percent_below(share, 100.0)


def _load_measure(pre: LoadedManifest) -> ViewMeasure:
    """Load the view measure that preprocessing stored.

    Raises
    ------
    StageChainError
        If the file is missing.
    """
    stored = pre.manifest.view_measure_path
    path = None if stored is None else pre.resolve(stored)
    if path is None or not path.is_file():
        raise StageChainError(
            f"The view measure file {'is not named' if path is None else f'{path} is missing'} in the preprocessing "
            f"manifest {pre.manifest_path}; thresholding in the view mode needs it. Re-run preprocessing.")
    return ViewMeasure.load(path)


def load_view_heights(pre: LoadedManifest, grid_shape: tuple) -> np.ndarray:
    """Load the height of the highest test point that looks through each voxel.

    The heights are in metres above the lowest test point, in the shape of the
    grid. Grid cells without a sight line have `carving.VIEW_HEIGHT_NONE`, which
    is negative.

    Raises
    ------
    StageChainError
        If the file is missing or does not match the shape of the grid.
    """
    stored = pre.manifest.view_heights_path
    path = None if stored is None else pre.resolve(stored)
    if path is None or not path.is_file():
        raise StageChainError(
            f"The view height file {'is not named' if path is None else f'{path} is missing'} in the preprocessing "
            f"manifest {pre.manifest_path}; keeping the views from a height needs it. Re-run preprocessing.")
    heights = np.load(path, allow_pickle=False)
    if heights.ndim == 1 and heights.size == int(np.prod(grid_shape)):
        return heights.reshape(grid_shape).astype(np.float32, copy=False)
    if tuple(heights.shape) != grid_shape:
        raise StageChainError(
            f"View height array shape {tuple(heights.shape)} does not match the grid shape {grid_shape} recorded in "
            f"{pre.manifest_path}; the files are from different runs. Re-run preprocessing.")
    return heights.astype(np.float32, copy=False)


def _save_view_cells(path: Path, measure: ViewMeasure, open_now: np.ndarray) -> None:
    """Save the open weight of each view cell, or of each view target sample.

    The file has one entry per view cell, or per sample on the view targets.
    Each has its open weight on an empty site (`open_empty`) and after carving
    (`open_now`), added over all test points. The array `kind` says what the
    other arrays are:

    - ``"cells"``: lowest and highest azimuth and altitude of each cell, its
      region, and the setting `north_deg`. Azimuths run clockwise from the y
      axis of the model. All angles are in degrees.
    - ``"targets"``: position, normal and target of each sample, and the four
      corners of a square for drawing it. They are in coordinates of the model.

    Parameters
    ----------
    path : Path
        The ``.npz`` file to write.
    measure : ViewMeasure
        View measure of the preprocessing run.
    open_now : np.ndarray
        Open weight per cell or sample after carving.
    """
    if measure.targets is not None:
        samples, frame = measure.targets, np.asarray(measure.frame, dtype=np.float64)
        np.savez_compressed(
            path,
            kind=np.array("targets"),
            points=np.asarray(samples.points, dtype=np.float64) + frame,
            normals=np.asarray(samples.normals, dtype=np.float64),
            quads=np.asarray(samples.quads, dtype=np.float64) + frame,
            target_of_sample=np.asarray(samples.target_of_sample, dtype=np.int32),
            open_empty=np.asarray(measure.open_empty_of_cell, dtype=np.float64),
            open_now=np.asarray(open_now, dtype=np.float64),
        )
        return
    sin_alt_low, sin_alt_high, az_low, az_high = (measure.cells.cells[:, i] for i in range(4))
    np.savez_compressed(
        path,
        kind=np.array("cells"),
        az_low_deg=np.degrees(az_low), az_high_deg=np.degrees(az_high),
        altitude_low_deg=np.degrees(np.arcsin(np.clip(sin_alt_low, -1.0, 1.0))),
        altitude_high_deg=np.degrees(np.arcsin(np.clip(sin_alt_high, -1.0, 1.0))),
        region_of_cell=np.asarray(measure.cells.region_of_cell),
        open_empty=np.asarray(measure.open_empty_of_cell, dtype=np.float64),
        open_now=np.asarray(open_now, dtype=np.float64),
        north_deg=np.float64(measure.north_deg),
    )
