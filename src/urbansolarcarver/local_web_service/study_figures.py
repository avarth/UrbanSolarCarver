"""The figures of a study's result as the app's result card shows them, for ``usc simulate``.

The app counts them in the browser from the values it draws (``app/src/simulate/study_card.ts`` and ``view_study_card.ts``); this module
follows the same rules: the points on the faces of the study's geometry are apart from the others, ground under a building is left out,
and a view study counts the surfaces that suit its viewpoint (``tests/data/study_figure_cases.json`` holds both to the same figures). The statistics of ``check_summary.json`` are over all points together.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..check_files import COVERED_POINTS, FACES_AWAY, INSIDE_NEIGHBOR, LEFT_OUT_POINTS, STANDING_PREFIX, STEEP_POINTS, VALUES_FILE
from .api_models import StudyEntry
from .simulation import OPEN_COLUMN, read_summary

MAX_VOLUME = "max_volume"
FACES = "faces"     # the row of the faces of the study's geometry


@dataclass(frozen=True)
class StudyFigure:
    """One row: *case* is a column of the result ("open" is the empty site) or FACES."""
    case: str
    mean: float
    lost: float | None      # the share (0 to 1) of the empty site's mean that the case takes away; None where nothing is compared
    at_target: float | None     # the share (0 to 1) of points at or above the study's target; None without one


@dataclass(frozen=True)
class StudyFigures:
    unit: str
    geometry: str       # what stands on the site: max_volume, base_volume, envelope, massing or none
    rows: list[StudyFigure]     # none when the study has no point to count


def study_figures(folder: Path, study: StudyEntry) -> StudyFigures | None:
    """The figures of the result in *folder*; None without a result."""
    summary = read_summary(folder)
    if summary is None:
        return None
    with np.load(folder / VALUES_FILE) as file:
        arrays = {name: file[name] for name in file.files}
    geometry = str(summary.get("geometry") or "none")
    own_column = geometry if geometry in summary["columns"] else OPEN_COLUMN
    count = int(summary["point_count"])
    counted = np.ones(count, dtype=bool)
    if COVERED_POINTS in arrays:
        counted &= ~arrays[COVERED_POINTS].astype(bool)
    target = study.target

    def figure(case: str, values: np.ndarray, empty_mean: float | None = None) -> StudyFigure:
        mean = float(np.mean(values, dtype=np.float64))
        return StudyFigure(case, mean, 1.0 - mean / empty_mean if empty_mean else None,
                           float(np.mean(values >= target)) if target else None)

    if study.view_from is not None:
        viewpoint = study.settings.get("viewpoint") or "surface"
        left_out = arrays[LEFT_OUT_POINTS]
        counted &= left_out != INSIDE_NEIGHBOR
        if viewpoint == "surface":
            counted &= left_out != FACES_AWAY
        if not study.settings.get("include_unsuitable"):
            counted &= arrays[STEEP_POINTS].astype(bool) == (viewpoint == "surface")
        prefix = STANDING_PREFIX if viewpoint == "standing" else ""
    else:
        prefix = ""
    split = count if study.view_from is not None else count - int(summary.get("geometry_point_count") or 0)
    rows = []
    others = counted[:split]
    if others.any():
        if study.view_from == "building":
            rows.append(figure(FACES, arrays[prefix + own_column][others]))
        else:
            cases = [case for case in dict.fromkeys((OPEN_COLUMN, MAX_VOLUME, own_column)) if prefix + case in arrays]
            if own_column == OPEN_COLUMN:       # a study on nothing has no maximum volume to compare
                cases = [OPEN_COLUMN]
            empty_mean = figure(OPEN_COLUMN, arrays[prefix + OPEN_COLUMN][:split][others]).mean
            rows += [figure(case, arrays[prefix + case][:split][others], None if case == OPEN_COLUMN else empty_mean) for case in cases]
    if split < count:
        rows.append(figure(FACES, arrays[own_column][split:]))
    return StudyFigures(str(summary["unit"]), geometry, rows)
