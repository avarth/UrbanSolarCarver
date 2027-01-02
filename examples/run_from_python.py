"""Carve a building volume from Python, without the app.

A new building must leave daylight to the windows of its neighbours, and sun
to their roofs. The script shows one criterion, a second carving from the same
scores, and a second criterion with floors.

    python examples/run_from_python.py --out outputs

To use your own site, set INPUTS to your folder and WEATHER_FILE to your weather
file. Give your meshes the file names that `carve` uses, or change them there.
Every setting is described in docs/getting-started/configuration.md.
"""

import argparse
from pathlib import Path

from urbansolarcarver import run_pipeline, thresholding, user_config

EXAMPLES = Path(__file__).resolve().parent
INPUTS = EXAMPLES / "test_inputs" / "new_building"
WEATHER_FILE = EXAMPLES / "weather" / "USA_CO_Golden-NREL.724666_TMY3.epw"


def carve(out_dir, voxel_size=1.0, device="auto"):
    """Run the three examples and return their results.

    Parameters
    ----------
    out_dir : str or Path
        Folder for the results.
    voxel_size : float, default 1.0
        Side of a voxel in metres. Half the side means 8 times the voxels.
    device : str, default "auto"
        "cuda", "cpu", or "auto" for the graphics card if there is one.

    Returns
    -------
    daylight : PipelineResult
        Keeps 96 % of the daylight.
    stricter : ThresholdingResult
        Keeps 97 % of the daylight.
    both : PipelineResult
        Keeps 97 % of the sun on the roofs too, and has floors.
    """
    out_dir = Path(out_dir)
    site = {
        "max_volume_path": str(INPUTS / "max_volume.ply"),
        "context_path": str(INPUTS / "neighbors_context.ply"),
        "voxel_size": voxel_size,
        "device": device,
        # Required, but not used here: each call below names its own folder.
        "out_dir": str(out_dir),
    }
    windows = {**site, "mode": "daylight", "test_surface_path": str(INPUTS / "neighbor_windows.ply")}
    roofs = {**site, "mode": "irradiance", "test_surface_path": str(INPUTS / "neighbor_roofs.ply"),
             "epw_path": str(WEATHER_FILE), "start_month": 1, "start_day": 1, "start_hour": 0,
             "end_month": 12, "end_day": 31, "end_hour": 23}

    # 1. One criterion: keep 96 % of the daylight that the windows would get
    # without the new building. The share is high because the uncarved volume
    # already leaves them 95 %.
    daylight = run_pipeline(user_config(**windows, performance_kept=0.96), out_dir / "daylight")

    # 2. Keep 97 % instead. The scores stay the same, so only the thresholding
    # runs again. This takes seconds.
    stricter = thresholding(daylight.preprocessing, user_config(**windows, performance_kept=0.97),
                            out_dir / "daylight_97" / "thresholding")

    # 3. A second criterion, for the sun on the roofs over the whole year. It
    # starts from what the first one left, and the result is filled with floors.
    both = run_pipeline(user_config(**roofs, performance_kept=0.97), out_dir / "daylight_97_and_roofs",
                        produce=("exporting", "massing"), after=stricter)
    return daylight, stricter, both


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Carve the example building from Python.")
    parser.add_argument("--out", default="outputs", help="folder for the results")
    parser.add_argument("--voxel-size", type=float, default=1.0, help="side of a voxel in metres")
    arguments = parser.parse_args()
    daylight, stricter, both = carve(arguments.out, arguments.voxel_size)
    print(f"96 % of the daylight: {daylight.thresholding.volume:.0%} of the volume left")
    print(f"97 % of the daylight: {stricter.volume:.0%} of the volume left")
    print(f"and 97 % of the sun:  {both.thresholding.volume:.0%} of the volume left")
    print(f"Floor area: {both.massing.total_floor_area:,.0f} m² on {both.massing.n_plates} plates")
    print(f"Mesh: {both.exporting.export_path}")
