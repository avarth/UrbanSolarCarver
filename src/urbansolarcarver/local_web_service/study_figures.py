"""Figures of the result of a study, for the command `usc simulate`.

The app shows the same figures. It calculates them itself from the values, in
study_card.ts and view_study_card.ts. The cases in
tests/data/study_figure_cases.json test that both give the same.

The statistics in check_summary.json can differ. In a study of sun or sky they
count all test points together, with those on the building of the study and the
ground under buildings. In a view study they never count surfaces that do not
suit the viewpoint.

Background
----------
Case
    What stands on the site: nothing ("open"), the maximum volume or the
    building of the study. A result has a value for each test point in each
    case. Of these cases, a study on the empty site has only "open", and a view
    study from the building only that of the building.
    The app also shows the case of a site without its neighbours
    ("without_context"), which has no figures here.
Counted points
    Ground under a building is left out. In a view study, surfaces that do not
    suit the viewpoint are left out too, unless the user includes them. A
    surface suits a standing person up to a limit of its slope, and the
    viewpoint of the surface itself above it. From the surface itself, points
    that face none of the chosen distant features are always left out.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..check_files import COVERED_POINTS, FACES_AWAY, INSIDE_NEIGHBOR, LEFT_OUT_POINTS, STANDING_PREFIX, STEEP_POINTS, VALUES_FILE
from .api_models import StudyEntry
from .simulation import OPEN_COLUMN, read_summary

MAX_VOLUME = "max_volume"
# Row for the test points on the building itself.
FACES = "faces"


@dataclass(frozen=True)
class StudyFigure:
    """Figures of one case over the counted test points.

    The points on the building of the study have a row of their own, `FACES`.
    The other rows leave them out.

    Attributes
    ----------
    case : str
        "open", the name of a building, or `FACES` for the points on the
        building of the study.
    mean : float
    lost : float or None
        Share of the mean on the empty site that is lost in this case, from 0 to
        1. It is negative if the mean is higher. None for the empty site itself
        and for `FACES`, or if the mean on the empty site is 0.
    at_target : float or None
        Share of the points that reach the target of the study, from 0 to 1.
        None without a target or for a target of 0, which every point reaches.
    """
    case: str
    mean: float
    lost: float | None
    at_target: float | None


@dataclass(frozen=True)
class StudyFigures:
    """Figures of a study.

    Attributes
    ----------
    unit : str
    geometry : str
        Building of the study: max_volume, base_volume, envelope, massing or
        none.
    rows : list of StudyFigure
        Empty if no test point counts.
    """
    unit: str
    geometry: str
    rows: list[StudyFigure]


def study_figures(folder: Path, study: StudyEntry) -> StudyFigures | None:
    """Return the figures of the result in a folder.

    None if there is no complete result.
    """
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
            if own_column == OPEN_COLUMN:
                cases = [OPEN_COLUMN]
            empty_mean = figure(OPEN_COLUMN, arrays[prefix + OPEN_COLUMN][:split][others]).mean
            rows += [figure(case, arrays[prefix + case][:split][others], None if case == OPEN_COLUMN else empty_mean) for case in cases]
    if split < count:
        rows.append(figure(FACES, arrays[own_column][split:]))
    return StudyFigures(str(summary["unit"]), geometry, rows)
