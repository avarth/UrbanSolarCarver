"""The thresholding of the weighted modes (irradiance, benefit, daylight, radiative_cooling): a cutoff that is given, or the one
that keeps the share of the performance asked (``performance_kept``), with the performance and the volume it leaves.

The performance is what reaches the test surfaces, as a share of what an empty site gives them. The search for the cutoff is in
``_performance_readout.py``; here are its use in the stage, the warnings and the block of the run summary.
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

# The part of a new performance curve in the stage's progress; the traces of the final masks have the rest (about their times
# on the district example).
_CURVE_PART = 0.75


def _load_measure(pre: LoadedManifest) -> PerformanceMeasure | None:
    """The performance measure the preprocessing run wrote; None when its manifest names none (the setting
    ``performance_readout`` off, or a run from before it), StageChainError when the file it names is missing."""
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
    """The carving of a weighted criterion, at a cutoff or at the one that keeps the performance asked, and the performance it
    keeps when preprocessing wrote the measure. *earlier* is the curve the run before left in the folder, or None."""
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
    """:func:`carve_weighted` with the performance *measure* and at least one voxel to decide: first the curve of the
    performance against the cutoff, then the cutoff and what it keeps."""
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
    """performance_kept when nothing reaches the test surfaces on an empty site: no score is cut."""
    report_issue(
        "performance_no_open_rays",
        "thresholding: nothing reaches the test surfaces on an empty site, so there is no performance to keep. "
        "No score is cut.",
    )
    cutoff = cutoff_carving_nothing(criterion.masking.compared[criterion.voxels.decide])
    return Carving(cutoff, criterion.masking.at(cutoff))


def _warn_of_share(asked: float, taken: Taken, kept: float, masks: Masks, voxels: Voxels) -> None:
    """Report when the share *asked* is out of reach (*kept* is the most), or takes every voxel. That nothing had to be carved
    is no issue: the performance block says the share was already there."""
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
