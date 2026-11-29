"""Write tests/data/sky_mode_scores_plot_scene.npz: the scores of the four sky-patch modes on the plot scene.

Run once, from the repository root, with the project's Python:

    .venv/Scripts/python.exe tests/data/capture_sky_mode_scores.py

tests/test_sky_modes_unchanged.py compares new runs with these scores. Run it again only after a deliberate change of
the scene or of the scoring.
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))

from _epw import resolve_epw  # noqa: E402
from test_sky_modes_unchanged import DATA, MODES, scores_of  # noqa: E402


def _no_radiance_of_this_computer():
    """As the tests' fixture of that name (tests/conftest.py): the sky matrix runs pyradiance's, as on a user's computer."""
    import os
    from ladybug_radiance import skymatrix
    skymatrix.GENDAYMTX_EXE = None
    os.environ["PATH"] = os.pathsep.join(
        folder for folder in os.environ.get("PATH", "").split(os.pathsep)
        if "radiance" not in folder.lower() and "ladybug" not in folder.lower())
    os.environ.pop("RAYPATH", None)


def main():
    _no_radiance_of_this_computer()
    epw_path = resolve_epw()
    if not epw_path:
        sys.exit("No EPW file found; set USC_EPW_PATH")
    with tempfile.TemporaryDirectory() as folder:
        scores = {mode: scores_of(mode, Path(folder) / mode, epw_path) for mode in MODES}
    np.savez_compressed(DATA / "sky_mode_scores_plot_scene.npz", **scores)
    for mode, values in scores.items():
        print(f"{mode}: {np.count_nonzero(values)} voxels scored, largest {values.max():.6g}")


if __name__ == "__main__":
    main()
