"""The view measure of the view mode on the plot scene (tests/_plot_scene.py): how much of each region's view every
test point on the neighbour's facade keeps for a given voxel occupancy."""
import json

import numpy as np
import pytest

from _plot_scene import plot_scene
from urbansolarcarver.envelope.view_measure import ViewMeasure, view_summary

SOUTH = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
EAST = {"name": "East", "outline": [[95, 0], [105, 0], [105, 20], [95, 20]]}


def _measure_of_plot_scene(folder, **values):
    """Preprocess the view mode on the plot scene in *folder*; return the loaded measure and the run's occupancy."""
    from urbansolarcarver import preprocessing
    scene = plot_scene(folder)
    result = preprocessing(scene.config(folder / "run", "view", **values), folder / "run" / "preprocessing")
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    measure = ViewMeasure.load(result.out_dir / manifest["view_measure_path"])
    return measure, np.load(result.out_dir / "voxel_grid.npy")


@pytest.mark.slow
def test_an_empty_grid_is_open_and_the_full_plot_blocks(tmp_path):
    measure, occupancy = _measure_of_plot_scene(tmp_path, view_regions=[SOUTH])
    empty = measure.open_weight(np.zeros_like(occupancy), occupancy, "cpu")
    full = measure.open_weight(occupancy, occupancy, "cpu")
    assert empty.shape == (1, len(measure.points)) and empty.sum() > 0
    assert (full <= empty + 1e-12).all() and full.sum() < 0.5 * empty.sum()


@pytest.mark.slow
def test_the_measure_survives_saving(tmp_path):
    measure, occupancy = _measure_of_plot_scene(tmp_path, view_regions=[SOUTH, EAST])
    again = ViewMeasure.load(tmp_path / "run" / "preprocessing" / "view_measure.npz")
    assert again.region_names == ["South", "East"]
    assert np.allclose(again.open_weight(occupancy, occupancy, "cpu"), measure.open_weight(occupancy, occupancy, "cpu"))


@pytest.mark.slow
def test_the_open_weight_is_the_same_whatever_the_part_size(tmp_path, monkeypatch):
    whole, occupancy = _measure_of_plot_scene(tmp_path / "a", view_regions=[SOUTH, EAST])
    from urbansolarcarver.envelope import carving
    monkeypatch.setattr(carving, "VIEW_RAYS_PER_PART", 169 * 7)   # 7 cells of the 169 test points per part
    in_parts, _ = _measure_of_plot_scene(tmp_path / "b", view_regions=[SOUTH, EAST])
    assert len(in_parts.parts) > len(whole.parts) and all(bits is not None for bits in in_parts.skip_bits)
    for grid in (np.zeros_like(occupancy), occupancy):
        assert np.allclose(in_parts.open_weight(grid, occupancy, "cpu"), whole.open_weight(grid, occupancy, "cpu"))


@pytest.mark.slow
def test_the_measure_keeps_the_skin_mass_scoring_read(tmp_path, monkeypatch):
    """With a context inside the grid, scoring's skin rule reads the max volume plus the context's cells, which
    ``voxel_grid.npy`` does not hold. The default skin mass of ``open_weight`` is that grid. The scene's neighbour
    lies outside the 19 m grid, so the context here is a 2 m high box in the street, inside it."""
    import trimesh
    box = tmp_path / "street_box.ply"
    tmp_path.mkdir(parents=True, exist_ok=True)
    trimesh.creation.box(bounds=[[-6.0, 8.0, 0.0], [6.0, 11.0, 2.0]]).export(box)
    import importlib
    stage = importlib.import_module("urbansolarcarver.api_core.preprocessing")   # the package exports a function of that name
    carver, seen = stage.carve_with_sky_patch_rays, {}

    def spy(*args, **kwargs):
        seen["solid"] = kwargs["skin_occupancy"].cpu().numpy()
        return carver(*args, **kwargs)

    monkeypatch.setattr(stage, "carve_with_sky_patch_rays", spy)
    measure, occupancy = _measure_of_plot_scene(tmp_path, view_regions=[SOUTH], context_path=box)
    solid = seen["solid"]
    assert (solid != 0).sum() > (occupancy != 0).sum()
    assert np.array_equal(measure.skin_mass(), solid != 0)
    assert np.array_equal(measure.open_weight(occupancy, device="cpu"), measure.open_weight(occupancy, solid, "cpu"))
    measure.save(tmp_path / "again.npz")
    assert np.array_equal(ViewMeasure.load(tmp_path / "again.npz").skin_mass(), solid != 0)


@pytest.mark.slow
def test_a_saved_measure_reads_back_the_same(tmp_path):
    measure, _ = _measure_of_plot_scene(tmp_path, view_regions=[SOUTH, EAST], edge_taper=2.0)
    measure.save(tmp_path / "again.npz")
    again = ViewMeasure.load(tmp_path / "again.npz")
    assert again.point_weights is not None and np.array_equal(again.point_weights, measure.point_weights)
    assert again.parts == measure.parts and len(again.skip_bits) == len(measure.parts)
    assert all(np.array_equal(a, b) for a, b in zip(again.skip_bits, measure.skip_bits))
    for name in measure.cells._fields:
        assert np.array_equal(getattr(again.cells, name), getattr(measure.cells, name), equal_nan=True)
    assert (again.ray_length, again.rays_per_patch, again.extent, again.resolution) == (
        measure.ray_length, measure.rays_per_patch, measure.extent, measure.resolution)
    assert np.array_equal(again.origin, measure.origin)


@pytest.mark.slow
# The facade's bottom row stands at the region's level, so every sub-ray of it lands at once.
@pytest.mark.filterwarnings("ignore:preprocessing.*every ray blocked")
def test_a_higher_point_holds_more_view_below_the_horizon(tmp_path):
    """Region 150 to 210 degrees, 0 to -20 degrees, starts at 30 m: on an empty site a point 10 m up sees down to
    about -18 degrees, a point 2 m up to about -4."""
    below = {"name": "Sea", "outline": [[150, -20], [210, -20], [210, 0], [150, 0]], "starts_at_m": 30.0}
    measure, occupancy = _measure_of_plot_scene(tmp_path, view_regions=[below])
    empty = measure.open_weight(np.zeros_like(occupancy), occupancy, "cpu")[0]
    z = measure.points[:, 2] - measure.points[:, 2].min()
    assert empty[z > 8].mean() > 2 * empty[z < 4].mean() > 0


def _small_measure(sub_rays_of_part=None):
    """A measure of one test point facing the South region, on a grid of 4 voxels per side, without a run."""
    from urbansolarcarver.settings.view_regions import view_cells
    cells = view_cells([SOUTH], 0.0, 1.0)
    return ViewMeasure(
        cells=cells, region_names=["South"], points=np.array([[2.0, 2.0, 2.0]]), normals=np.array([[0.0, -1.0, 0.0]]),
        point_weights=None, parts=[(0, len(cells.weights))], skip_bits=[None], ray_length=10.0, rays_per_patch=4,
        origin=np.zeros(3), extent=4.0, resolution=4, skin_bits=np.packbits(np.zeros(64, dtype=bool)),
        sub_rays_of_part=sub_rays_of_part)


def test_an_occupancy_of_another_grid_is_refused():
    measure = _small_measure()
    with pytest.raises(ValueError, match="occupancy has 125 cells"):
        measure.open_weight(np.zeros((5, 5, 5), dtype=np.uint8), device="cpu")
    with pytest.raises(ValueError, match="skin_occupancy has 27 cells"):
        measure.open_weight(np.zeros((4, 4, 4), dtype=np.uint8), np.zeros((3, 3, 3), dtype=np.uint8), device="cpu")


def test_a_part_rebuilt_with_other_sub_rays_is_refused():
    measure = _small_measure()
    traced = len(measure.cells.weights) * 4               # every cell faces the point's side, 4 sub-rays each
    assert _small_measure([traced]).open_weight(np.zeros((4, 4, 4)), device="cpu").sum() > 0
    with pytest.raises(ValueError, match=f"has {traced} sub-rays, the carver traced {traced + 4}"):
        _small_measure([traced + 4]).open_weight(np.zeros((4, 4, 4)), device="cpu")


def test_other_modes_write_no_measure(tmp_path):
    from urbansolarcarver import preprocessing
    scene = plot_scene(tmp_path)
    result = preprocessing(scene.config(tmp_path / "run", "tilted_plane"), tmp_path / "run" / "preprocessing")
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("view_measure_path") is None
    assert not (result.out_dir / "view_measure.npz").exists()


def test_the_summary_counts_by_region_and_height():
    empty = np.array([[1.0, 1.0, 0.0, 2.0]]); start = np.array([[0.0, 0.5, 0.0, 0.0]]); now = np.array([[0.0, 1.0, 0.0, 1.0]])
    summary = view_summary(empty, start, now, point_z=np.array([0.0, 1.0, 2.0, 7.0]), region_names=["Sea"])
    assert summary["view_kept"] == 0.5 and summary["view_kept_start"] == 0.125
    assert summary["points_with_view"] == 3 and summary["points_without_view_left"] == 1
    assert [band["view_kept"] for band in summary["by_height"]] == [0.5, 0.5]
    assert summary["regions"][0]["name"] == "Sea"


def test_the_top_row_of_a_facade_whose_height_is_a_multiple_of_the_band_stays_in_the_last_band():
    """A 12 m facade with a row of points at 0, 6 and 12 m: two bands, the row at 12 m in the second."""
    weights = np.ones((1, 3))
    summary = view_summary(weights, weights, weights, point_z=np.array([0.0, 6.0, 12.0]), region_names=["Sea"])
    bands = summary["by_height"]
    assert [(band["from_m"], band["to_m"]) for band in bands] == [(0.0, 6.0), (6.0, 12.0)]
    assert [band["points_with_view"] for band in bands] == [1, 2]


def test_points_at_one_height_make_one_band():
    weights = np.ones((1, 2))
    summary = view_summary(weights, weights, weights, point_z=np.array([3.0, 3.0]), region_names=["Sea"])
    assert [(band["from_m"], band["to_m"]) for band in summary["by_height"]] == [(0.0, 6.0)]


def test_no_view_on_an_empty_site_gives_none():
    zero = np.zeros((1, 3))
    assert view_summary(zero, zero, zero, np.zeros(3), ["Sea"])["view_kept"] is None


def test_a_band_without_a_view_has_none():
    empty = np.array([[1.0, 0.0, 1.0], [0.0, 0.0, 1.0]])
    now = np.array([[1.0, 0.0, 0.5], [0.0, 0.0, 0.0]])
    summary = view_summary(empty, empty, now, point_z=np.array([10.0, 17.0, 23.0]), region_names=["A", "B"])
    bands = summary["by_height"]
    assert [(band["from_m"], band["to_m"]) for band in bands] == [(0.0, 6.0), (6.0, 12.0), (12.0, 18.0)]
    assert bands[1] == {"from_m": 6.0, "to_m": 12.0, "view_kept": None, "view_kept_start": None,
                        "points_with_view": 0, "points_without_view_left": 0}
    assert summary["regions"][1] == {"name": "B", "view_kept": 0.0, "view_kept_start": 1.0,
                                     "points_with_view": 1, "points_without_view_left": 1}
    assert summary["points_with_view"] == 2 and summary["points_without_view_left"] == 0


@pytest.mark.slow
def test_open_weight_reports_a_progress_that_never_falls(tmp_path, monkeypatch):
    """Several parts (VIEW_RAYS_PER_PART lowered): the shares reported rise from above 0 to 1.0 without a fall."""
    from urbansolarcarver.envelope import carving
    monkeypatch.setattr(carving, "VIEW_RAYS_PER_PART", 169 * 7)
    measure, occupancy = _measure_of_plot_scene(tmp_path, view_regions=[SOUTH, EAST])
    assert len(measure.parts) > 1
    shares = []
    measure.open_weight(occupancy, occupancy, "cpu", progress=shares.append)
    assert shares and shares[0] > 0.0 and shares[-1] == pytest.approx(1.0)
    assert all(a <= b for a, b in zip(shares, shares[1:])) and len(shares) >= len(measure.parts)


# ---- the open view per direction cell ----

@pytest.fixture(scope="module")
def measured_scene(tmp_path_factory):
    """The plot scene preprocessed in mode view with the SOUTH and EAST regions, in several parts (7 cells of the 169
    test points per part): (measure, occupancy)."""
    from urbansolarcarver.envelope import carving
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(carving, "VIEW_RAYS_PER_PART", 169 * 7)
        return _measure_of_plot_scene(tmp_path_factory.mktemp("cells"), view_regions=[SOUTH, EAST])


@pytest.fixture
def measure(measured_scene):
    return measured_scene[0]


@pytest.fixture
def occupancy(measured_scene):
    return measured_scene[1]


@pytest.mark.slow
def test_open_by_cell_agrees_with_open_weight_and_sums_to_it(measure, occupancy):
    assert len(measure.parts) > len(measure.region_names)
    by_point, by_cell = measure.open_by_cell(occupancy, device="cpu")
    assert by_cell.shape == (len(measure.cells.weights),) and by_cell.dtype == np.float64
    assert np.allclose(by_point, measure.open_weight(occupancy, device="cpu"), rtol=1e-9, atol=1e-12)
    for region in range(len(measure.region_names)):
        assert np.isclose(by_cell[measure.cells.region_of_cell == region].sum(), by_point[region].sum(), rtol=1e-9)


@pytest.mark.slow
def test_preprocessing_stores_the_empty_site_per_point_and_per_cell(measure, occupancy):
    empty = np.zeros_like(occupancy)
    assert np.allclose(measure.open_empty, measure.open_weight(empty, device="cpu"), rtol=1e-9, atol=1e-12)
    assert np.allclose(measure.open_empty_of_cell, measure.open_by_cell(empty, device="cpu")[1], rtol=1e-9, atol=1e-12)
    assert measure.north_deg == 0.0
    _, now = measure.open_by_cell(occupancy, device="cpu")
    assert np.all(now <= measure.open_empty_of_cell * (1 + 1e-9)) and now.sum() < measure.open_empty_of_cell.sum()


def test_an_empty_site_opens_every_cell_some_point_faces():
    """One test point facing east (+X) before the South region, 150 to 210 degrees: on an empty site the cells east of
    due south (model azimuth up to 180 degrees) are open, those west of it are not faced and stay at 0."""
    measure = _small_measure()
    measure.normals = np.array([[1.0, 0.0, 0.0]])
    by_point, by_cell = measure.open_by_cell(np.zeros((4, 4, 4), dtype=np.uint8), device="cpu")
    faced = measure.cells.cells[:, 3] <= np.pi + 1e-9
    assert faced.any() and not faced.all()
    assert np.all(by_cell[faced] > 0.0) and np.all(by_cell[~faced] == 0.0)
    assert np.isclose(by_cell.sum(), by_point.sum(), rtol=1e-9)
    assert np.allclose(by_point, measure.open_weight(np.zeros((4, 4, 4), dtype=np.uint8), device="cpu"), rtol=1e-9)


def test_the_measure_round_trips_the_cell_sums_and_north(tmp_path):
    measure = _small_measure()
    measure.save(tmp_path / "old.npz")
    old = ViewMeasure.load(tmp_path / "old.npz")
    assert old.open_empty_of_cell is None and old.north_deg is None
    measure.open_empty, measure.open_empty_of_cell = measure.open_by_cell(np.zeros((4, 4, 4)), device="cpu")
    measure.north_deg = 12.5
    measure.save(tmp_path / "new.npz")
    again = ViewMeasure.load(tmp_path / "new.npz")
    assert np.array_equal(again.open_empty_of_cell, measure.open_empty_of_cell) and again.north_deg == 12.5
    assert np.array_equal(again.open_empty, measure.open_empty)


# ---- a measure of view targets ----

def _small_target_measure(points=((2.0, 0.5, 2.0), (2.5, 0.5, 2.5)), sub_rays_of_part=None):
    """A measure of test points at y = 0.5 facing +y and a target square at y = 3.5 facing back, on a grid of 4 voxels per
    side, without a run."""
    import trimesh
    from urbansolarcarver.envelope.view_targets import target_samples
    square = trimesh.Trimesh([[1.0, 3.5, 1.0], [3.0, 3.5, 1.0], [3.0, 3.5, 3.0], [1.0, 3.5, 3.0]],
                             [[0, 1, 2], [0, 2, 3]], process=False)
    assert np.allclose(square.face_normals, [0.0, -1.0, 0.0])
    samples = target_samples([square], spacing=0.5, seed=0)
    points = np.asarray(points, dtype=np.float64)
    return ViewMeasure(
        cells=None, targets=samples, region_names=["Square"], points=points,
        normals=np.tile([0.0, 1.0, 0.0], (len(points), 1)), point_weights=None, parts=[(0, len(samples.points))],
        skip_bits=[None], ray_length=10.0, rays_per_patch=4, origin=np.zeros(3), extent=4.0, resolution=4,
        skin_bits=np.packbits(np.zeros(64, dtype=bool)), sub_rays_of_part=sub_rays_of_part,
        frame=np.array([100.0, 200.0, 5.0]))


def test_a_measure_holds_cells_or_targets_not_both_nor_neither():
    targets = _small_target_measure().targets
    with pytest.raises(ValueError, match="cells or targets"):
        ViewMeasure(**{**vars(_small_measure()), "targets": targets})
    with pytest.raises(ValueError, match="cells or targets"):
        ViewMeasure(**{**vars(_small_measure()), "cells": None})
    assert ViewMeasure(**{**vars(_small_target_measure()), "targets": targets}).targets is targets


def test_a_target_part_rebuilt_with_another_point_count_is_refused():
    from urbansolarcarver.envelope.view_targets import target_ray_set
    measure = _small_target_measure()
    traced = int(target_ray_set("cpu", measure.points, measure.normals, measure.targets, measure.parts[0])
                 .origins.shape[0])
    assert traced == 2 * len(measure.targets.points)
    recorded = _small_target_measure(sub_rays_of_part=[traced])
    assert recorded.open_weight(np.zeros((4, 4, 4)), device="cpu").sum() > 0
    one_point_less = _small_target_measure(points=((2.0, 0.5, 2.0),), sub_rays_of_part=[traced])
    with pytest.raises(ValueError, match=f"has {traced // 2} rays, the carver traced {traced}"):
        one_point_less.open_weight(np.zeros((4, 4, 4)), device="cpu")


def test_an_empty_site_opens_every_sample_and_the_sums_per_sample_add_up_to_the_sums_per_point():
    measure = _small_target_measure()
    by_point, by_sample = measure.open_by_cell(np.zeros((4, 4, 4), dtype=np.uint8), device="cpu")
    assert by_point.shape == (1, 2) and by_sample.shape == (len(measure.targets.points),)
    # Each point sees every sample, each of weight 1 / S: a point holds 1.
    assert np.allclose(by_point, 1.0, rtol=1e-6)
    assert np.allclose(by_sample, 2.0 / len(measure.targets.points), rtol=1e-6)
    assert np.isclose(by_sample.sum(), by_point.sum(), rtol=1e-9)
    # A full grid blocks every sight line.
    assert measure.open_weight(np.ones((4, 4, 4), dtype=np.uint8), device="cpu").sum() == 0.0


def test_a_target_measure_round_trips(tmp_path):
    measure = _small_target_measure()
    measure.open_empty, measure.open_empty_of_cell = measure.open_by_cell(np.zeros((4, 4, 4)), device="cpu")
    measure.north_deg = 12.5
    measure.save(tmp_path / "targets.npz")
    with np.load(tmp_path / "targets.npz") as stored:
        assert "targets_points" in stored.files and not any(name.startswith("cells_") for name in stored.files)
    again = ViewMeasure.load(tmp_path / "targets.npz")
    assert again.cells is None and again.region_names == ["Square"]
    for name in measure.targets._fields:
        assert np.array_equal(getattr(again.targets, name), getattr(measure.targets, name)), name
    assert isinstance(again.targets.spacing, float) and isinstance(again.targets.spacing_wanted, float)
    assert np.array_equal(again.frame, measure.frame)
    assert np.array_equal(again.open_empty_of_cell, measure.open_empty_of_cell) and again.north_deg == 12.5
    assert np.array_equal(again.open_weight(np.zeros((4, 4, 4)), device="cpu"),
                          measure.open_weight(np.zeros((4, 4, 4)), device="cpu"))


def test_a_cell_measure_writes_no_frame(tmp_path):
    _small_measure().save(tmp_path / "cells.npz")
    assert ViewMeasure.load(tmp_path / "cells.npz").frame is None
