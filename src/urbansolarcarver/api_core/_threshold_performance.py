"""Carve the weighted modes and measure the performance they keep.

The weighted modes are irradiance, benefit, daylight and radiative cooling. The
user gives a cutoff, or the share of the performance to keep
(``performance_kept``).

Performance is what reaches the test surfaces, as a share of what reaches them
on an empty site. Shares are between 0 and 1.

``_performance_readout.py`` contains the search for the cutoff.
"""
from __future__ import annotations

from ..errors import StageChainError
from ..performance_measure import PerformanceMeasure
from ..run_context import report_issue, report_progress
from ._performance_readout import (
    EarlierCurve, Taken, curve_key, cutoff_carving_nothing, cutoff_keeping, figures_at, parts_of, performance_block,
    performance_curve,
)
from ._stage_io import LoadedManifest
from ._threshold_shared import (
    PROGRESS_UNITS, Carving, Criterion, Masks, Voxels, carve_at_cutoff, carves_everything, carves_nothing, warn_of_cutoff,
)
from ._util import asked_percent, percent_below

# Share of the progress for a new performance curve. The rest is for tracing the
# final masks. The value is close to the timings of the district example.
_CURVE_PART = 0.75


def _load_measure(pre: LoadedManifest) -> PerformanceMeasure | None:
    """Load the performance measure of a preprocessing run.

    Parameters
    ----------
    pre : LoadedManifest
        Preprocessing run.

    Returns
    -------
    PerformanceMeasure or None
        None if the run was made without ``performance_readout``.

    Raises
    ------
    StageChainError
        If the manifest names a file that is missing.
    """
    stored = pre.manifest.performance_measure_path
    if stored is None:
        return None
    path = pre.resolve(stored)
    if not path.is_file():
        raise StageChainError(
            f"Performance measure file not found: {path} (referenced by manifest {pre.manifest_path}). "
            f"Re-run preprocessing.")
    return PerformanceMeasure.load(path)


def carve_weighted(criterion: Criterion, earlier: EarlierCurve | None) -> Carving:
    """Carve one criterion of a weighted mode.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    earlier : EarlierCurve or None
        Performance curve of the last run in this folder. It is reused if only
        the threshold has changed.

    Returns
    -------
    Carving
        Includes the performance if preprocessing stored a measure for it.

    Raises
    ------
    StageChainError
        If ``performance_kept`` is used without a performance measure.
    """
    if criterion.voxels.nothing_to_decide:
        return carve_at_cutoff(criterion)
    measure = _load_measure(criterion.pre)
    if measure is not None:
        return carve_measured(criterion, measure, earlier)
    if criterion.threshold.method == "performance_kept":
        raise StageChainError(
            f"The preprocessing run {criterion.pre.manifest_path} wrote no performance measure (performance_readout was off, or the "
            f"run is from an earlier version); the threshold 'performance_kept' needs it. Re-run preprocessing with "
            f"performance_readout on, or give a numeric threshold.")
    return carve_at_cutoff(criterion)


def carve_measured(criterion: Criterion, measure: PerformanceMeasure, earlier: EarlierCurve | None) -> Carving:
    """Carve one criterion and measure the performance it keeps.

    Reports an issue if the cutoff carves nothing or everything, or if the
    requested share is out of reach.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run. It must have at least one voxel to carve.
    measure : PerformanceMeasure
        Measure that preprocessing stored.
    earlier : EarlierCurve or None
        Performance curve of the last run in this folder.

    Returns
    -------
    Carving
        The result, with its performance and volume. Both are None if nothing
        reaches the test surfaces on an empty site.
    """
    voxels, masking, options = criterion.voxels, criterion.masking, criterion.options
    asked = float(criterion.threshold.value) if criterion.threshold.method == "performance_kept" else None
    key = curve_key(
        preprocessing_run_id=criterion.pre.manifest.run_id,
        after_run_id=None if criterion.previous is None else criterion.previous.manifest.run_id,
        effective_values=criterion.effective, kept_volume_path=criterion.settings.kept_volume_path)
    reused = earlier if earlier is not None and earlier.key == key else None
    curve_part = _CURVE_PART if reused is None else 0.0
    progress = parts_of(lambda share: report_progress(int(PROGRESS_UNITS * share), PROGRESS_UNITS))
    curve = performance_curve(
        measure, received=voxels.received, decide=voxels.decide, compared=masking.compared, mask_at=masking.at,
        device=options.device, progress=progress(0.0, curve_part), earlier=reused)
    if curve is None:
        return carve_at_cutoff(criterion) if asked is None else _nothing_to_keep(criterion)

    if asked is None:
        taken = figures_at(float(criterion.threshold.value), curve, measure, masking.at, device=options.device,
                           progress=progress(curve_part, 1.0))
        masks = masking.at(taken.cutoff)
        warn_of_cutoff(taken.cutoff, masks, voxels)
    else:
        taken = cutoff_keeping(asked, curve, measure, masking.at, decided_values=masking.compared[voxels.decide],
                               device=options.device, progress=progress(curve_part, 1.0))
        masks = masking.at(taken.cutoff)
        _warn_of_share(asked, taken, taken.open_now / float(measure.open_empty.sum()), masks, voxels)
    block = performance_block(measure, curve, taken, asked=asked, max_volume=voxels.maximum, received=voxels.received,
                              slope_limit_voxels=masks.taken_by_slope_limit)
    return Carving(taken.cutoff, masks, summary={"performance": block, "performance_curve_key": key},
                   performance=block["performance"], volume=block["volume"])


def _nothing_to_keep(criterion: Criterion) -> Carving:
    """Return a carving with a cutoff that carves nothing, and report an issue.

    This applies when nothing reaches the test surfaces on an empty site. The
    slope limit can still carve voxels.
    """
    report_issue(
        "performance_no_open_rays",
        "thresholding: nothing reaches the test surfaces on an empty site, so there is no performance to keep. "
        "No score is cut.",
    )
    cutoff = cutoff_carving_nothing(criterion.masking.compared[criterion.voxels.decide])
    return Carving(cutoff, criterion.masking.at(cutoff))


def _warn_of_share(asked: float, taken: Taken, kept: float, masks: Masks, voxels: Voxels) -> None:
    """Report an issue if the share is out of reach or carves everything.

    Parameters
    ----------
    asked : float
        Share of the performance that the user asked for.
    taken : Taken
        Cutoff that was chosen.
    kept : float
        Share of the performance that this cutoff keeps.
    masks : Masks
        Masks for this cutoff.
    voxels : Voxels
        Voxels of the criterion.
    """
    if taken.outcome == "not_reached":
        most = percent_below(kept, float(asked_percent(asked)))
        kept_volume_in_the_way = bool(voxels.protected.any())
        in_the_way = (" The kept volume holds voxels that stand in the way and are never carved." if kept_volume_in_the_way
                      else "")
        report_issue(
            "performance_kept_not_reached",
            f"thresholding: the performance is {most}% at most, less than the {asked_percent(asked)}% "
            f"asked for. The result carves the least that keeps this much.{in_the_way}",
            most_percent=most, kept_volume_in_the_way=kept_volume_in_the_way,
        )
    elif carves_everything(masks.final, voxels) and not carves_nothing(masks.by_cutoff, voxels):
        report_issue(
            "everything_carved",
            "Keeping the performance asked for carves every voxel this criterion decides.",
            rule="performance_kept")
