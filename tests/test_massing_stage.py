"""The massing stage end to end on small synthetic scenes (CPU)."""
import json
import warnings
from pathlib import Path

import numpy as np
import pytest
import trimesh
import yaml

from _chain_scene import SOUTH_CUTOFF
from urbansolarcarver.check_files import run_geometry_files
from urbansolarcarver.geometry.io import GLTF_TO_USC


def _run_upstream(tmp_path, volume, voxel=1.0, **cfg_over):
    """Preprocess and threshold *volume* (daylight mode, CPU); returns (cfg_path, thr_dir). The facade stands to the volume as
    the south one of _chain_scene.py does, whose cutoff it takes; most tests replace the mask (:func:`_set_mask`)."""
    from urbansolarcarver import preprocessing, thresholding
    from urbansolarcarver.settings.load_config import load_config
    vol_path = tmp_path / "max_volume.ply"
    volume.export(vol_path)
    lo, hi = volume.bounds
    y = lo[1] - 8.0   # a facade 8 m south of the volume, facing it
    srf = trimesh.Trimesh([[lo[0], y, 0], [hi[0], y, 0], [hi[0], y, 10], [lo[0], y, 10]],
                          [[0, 2, 1], [0, 3, 2]])
    srf_path = tmp_path / "surface.ply"
    srf.export(srf_path)
    cfg = dict(max_volume_path=str(vol_path), test_surface_path=str(srf_path),
               out_dir=str(tmp_path / "out"), mode="daylight", voxel_size=voxel,
               grid_step=voxel, ray_length=80.0, device="cpu", min_voxels=1, min_face_count=0,
               threshold=SOUTH_CUTOFF, performance_readout=False)
    cfg.update(cfg_over)
    cfg_path = tmp_path / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    conf = load_config(str(cfg_path))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pre = preprocessing(conf, tmp_path / "out" / "preprocessing")
        thr = thresholding(pre, conf, tmp_path / "out" / "thresholding")
    return cfg_path, thr.out_dir


def _set_mask(thr_dir, fn):
    """Replace mask.npy with fn(occupancy) for deterministic tests."""
    man = json.loads((thr_dir / "manifest.json").read_text())
    pre_manifest = thr_dir / man["upstream_manifest"]
    pre = json.loads(pre_manifest.read_text())
    occ = np.load(pre_manifest.parent / pre["voxel_grid_path"]).astype(bool)
    np.save(thr_dir / man["mask_path"], fn(occ))


def _box(extents, center_xy=(0.0, 0.0), z0=0.0):
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation([center_xy[0], center_xy[1], z0 + extents[2] / 2])
    return mesh


def _massing(cfg_path, thr_dir, out, **over):
    from urbansolarcarver import massing
    from urbansolarcarver.settings.load_config import load_config
    conf = load_config(str(cfg_path), [f"{k}={v}" for k, v in over.items()])
    return massing(thr_dir, conf, out)


def test_full_envelope_gives_every_floor_the_footprint(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "out" / "massing")
    assert len(res.floor_areas) == 6            # 0-5, then five 3 m floors up to 20 m
    assert res.total_floor_area == pytest.approx(6 * 30 * 12, rel=1e-6)
    data = json.loads(res.plates_path.read_text())
    assert len(data["plates"]) == res.n_plates == 6
    # trimesh merges material-less OBJ objects on load: count them in the file,
    # and check each closed body without merging vertices across objects.
    text = res.mesh_path.read_text(encoding="utf-8")
    assert sum(line.startswith("o floor_") for line in text.splitlines()) == 6
    bodies = trimesh.load(res.mesh_path, force="mesh", process=False).split(only_watertight=False)
    assert len(bodies) == 6 and all(b.is_watertight for b in bodies)


@pytest.mark.parametrize("mesh_format", ["ply", "stl", "glb"])
def test_massing_writes_the_plates_in_the_chosen_format_besides_the_obj(tmp_path, mesh_format):
    from urbansolarcarver.settings.pydantic_schemas import MassingManifest
    # Georeferenced with fractional coordinates: float32 rounds y near 4 200 000 m to 0.5 m.
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20], center_xy=(500000.37, 4200000.61)))
    _set_mask(thr, lambda occ: occ)
    if mesh_format == "stl":
        with pytest.warns(UserWarning, match="plates.stl: STL stores float32 vertices"):
            res = _massing(cfg, thr, tmp_path / "m", final_mesh_format=mesh_format)
    else:
        res = _massing(cfg, thr, tmp_path / "m", final_mesh_format=mesh_format)
    assert res.mesh_path.name == "plates.obj" and res.mesh_path.is_file()      # the 3D view reads the named parts of the OBJ
    assert res.export_mesh_path == tmp_path / "m" / f"plates.{mesh_format}"
    manifest = MassingManifest.model_validate_json((tmp_path / "m" / "manifest.json").read_text())
    assert (manifest.mesh_path, manifest.export_mesh_path) == ("plates.obj", f"plates.{mesh_format}")
    plates_in_obj = trimesh.load(res.mesh_path, force="mesh", process=False)
    plates_in_export = trimesh.load(res.export_mesh_path, force="mesh", process=False)
    if mesh_format == "glb":
        plates_in_export.apply_transform(GLTF_TO_USC)                                # a GLB holds Y-up coordinates
    assert len(plates_in_export.faces) == len(plates_in_obj.faces)
    outlines = np.concatenate([plate["outline"] for plate in json.loads(res.plates_path.read_text())["plates"]])
    rounded = [issue for issue in res.issues if issue.code == "float32_coordinates"]
    if mesh_format == "stl":                                                         # float32 only: said so
        assert len(rounded) == 1 and "plates.stl" in rounded[0].message
    else:                                                                            # world coordinates kept
        assert not rounded
        assert np.allclose(plates_in_export.bounds[:, :2], [outlines.min(0), outlines.max(0)], atol=1e-3)
    if mesh_format == "glb":                                                         # a scene: one named part per plate
        assert sorted(trimesh.load(res.export_mesh_path).geometry) == [f"floor_{n}_plate_0" for n in range(6)]


def test_massing_in_obj_writes_one_mesh_file_named_twice_in_the_manifest(tmp_path):
    from urbansolarcarver.settings.pydantic_schemas import MassingManifest
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    _massing(cfg, thr, tmp_path / "m", final_mesh_format="ply")
    res = _massing(cfg, thr, tmp_path / "m", final_mesh_format="obj")
    assert res.export_mesh_path == res.mesh_path
    manifest = MassingManifest.model_validate_json((tmp_path / "m" / "manifest.json").read_text())
    assert manifest.export_mesh_path == manifest.mesh_path == "plates.obj"
    assert sorted(path.name for path in (tmp_path / "m").glob("plates.*")) == ["plates.json", "plates.obj"]   # the PLY is gone


@pytest.mark.parametrize("mesh_format", ["ply", "stl", "glb"])
def test_nothing_buildable_gives_an_empty_mesh_in_the_chosen_format(tmp_path, mesh_format):
    cfg, thr = _run_upstream(tmp_path, _box([30, 2, 20]))
    _set_mask(thr, lambda occ: occ)
    with pytest.warns(UserWarning, match="no floor plates"):
        res = _massing(cfg, thr, tmp_path / "m", final_mesh_format=mesh_format)
    assert res.n_plates == 0 and res.mesh_path.is_file()
    assert len(trimesh.load(res.export_mesh_path, force="mesh").faces) == 0


def test_georeferenced_outlines_land_on_the_footprint(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20], center_xy=(500000.0, 4200000.0)))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "out" / "massing")
    outline = np.array(json.loads(res.plates_path.read_text())["plates"][0]["outline"])
    assert np.allclose(outline.min(0), [499985.0, 4199994.0], atol=0.01)
    assert np.allclose(outline.max(0), [500015.0, 4200006.0], atol=0.01)


def _south_kinked_box(centre_xy, kink):
    """The 30 x 12 x 20 m box with the middle of its south facade pushed *kink* metres further south."""
    from shapely.geometry import Polygon
    mesh = trimesh.creation.extrude_polygon(Polygon([(-15, -6), (0, -6 - kink), (15, -6), (15, 6), (-15, 6)]), 20.0)
    mesh.apply_translation([centre_xy[0], centre_xy[1], 0.0])
    return mesh


@pytest.mark.parametrize("centre_xy, kink, straight", [
    ((0.0, 0.0), 0.1, False),               # near the origin 1 cm counts as straight: a 10 cm kink is a real bend
    ((500000.0, 0.0), 0.1, True),           # four float32 steps at 500 000 m are 24 cm: the kink is rounding noise
    ((500000.0, 4200000.0), 1.0, False),    # four steps at 4 200 000 m are 2 m, but at most half a voxel (0.5 m) counts
], ids=["origin", "utm x", "utm half voxel"])
def test_a_kink_in_a_facade_is_straight_only_within_the_float32_precision_of_the_footprint(
        tmp_path, monkeypatch, centre_xy, kink, straight):
    """The massing cuts modules on the facades it is given as straight or bent; the kinked south facade is the bent one of four."""
    from urbansolarcarver.geometry import floor_plates
    split, facades_cut = floor_plates.split_facades, []

    def spy(*args, **kwargs):
        facades, corners = split(*args, **kwargs)
        facades_cut.append([facade.straight for facade in facades])
        return facades, corners
    monkeypatch.setattr(floor_plates, "split_facades", spy)
    cfg, thr = _run_upstream(tmp_path, _south_kinked_box(centre_xy, kink))
    _set_mask(thr, lambda occ: occ)
    _massing(cfg, thr, tmp_path / "m")
    assert [sorted(straight_ones) for straight_ones in facades_cut] == [[straight, True, True, True]]


def test_a_six_degree_bend_in_a_facade_near_the_origin_stays_a_bend():
    from shapely.geometry import Polygon
    from urbansolarcarver.geometry import floor_plates as mg
    turn = np.radians(6.0)
    bent = Polygon([(0, 0), (20, 0), (20, 15), (12.3, 15),
                    (12.3 - 7.7 * np.cos(turn), 15 - 7.7 * np.sin(turn)), (0, 15 - 7.7 * np.sin(turn))])
    # 0.01 m: the tolerance massing uses near the origin (test_a_kink_in_a_facade_is_straight_only_within_... checks it)
    facades, _ = mg.split_facades([bent], straight_tolerance=0.01)
    assert sum(not f.straight for f in facades) == 1     # 0.4 m off its chord over 15.4 m: below half a voxel, but real


def test_raised_part_warns_and_follows_stacking(tmp_path):
    low = _box([12, 12, 20], center_xy=(-10.0, 0.0))
    high = _box([12, 12, 20], center_xy=(10.0, 0.0), z0=2.0)
    cfg, thr = _run_upstream(tmp_path, trimesh.util.concatenate([low, high]))
    _set_mask(thr, lambda occ: occ)
    with pytest.warns(UserWarning, match="above the lowest point"):
        supported = _massing(cfg, thr, tmp_path / "s")
    plates = json.loads(supported.plates_path.read_text())["plates"]
    assert all(np.array(p["outline"])[:, 0].max() < 0 for p in plates)    # only the low block
    with pytest.warns(UserWarning, match="above the lowest point"):
        free = _massing(cfg, thr, tmp_path / "f", plate_stacking="free")
    plates = json.loads(free.plates_path.read_text())["plates"]
    assert any(np.array(p["outline"])[:, 0].min() > 0 for p in plates)    # high block too


def _sloped_terrain(tmp_path, rise):
    """A terrain rising *rise* m northward across the 12 m depth of a volume centred on y = 0 (0 m at its south edge)."""
    terrain = trimesh.Trimesh([[-40, -6, 0], [40, -6, 0], [40, 6, rise], [-40, 6, rise]], [[0, 1, 2], [0, 2, 3]])
    terrain_path = tmp_path / "terrain.ply"
    terrain.export(terrain_path)
    return str(terrain_path)


def test_on_sloped_ground_a_partly_buried_ground_floor_is_built_with_its_whole_plate(tmp_path):
    # A building on a slope has partly buried floors (decided 2026-10-28). The ground rises 3 m under the
    # 5 m ground floor: before, no module reaching into the ground was built, and stacked, nothing above: no plates at all.
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]), terrain_path=_sloped_terrain(tmp_path, 3.0))
    _set_mask(thr, lambda occ: occ)
    with warnings.catch_warnings():
        warnings.simplefilter("error")          # no "no floor plates fit", no "raised part"
        res = _massing(cfg, thr, tmp_path / "m")
    assert len(res.floor_areas) == 6
    assert res.floor_areas[0] == pytest.approx(30 * 12, rel=1e-6)          # the whole footprint, partly buried
    assert res.total_floor_area == pytest.approx(6 * 30 * 12, rel=1e-6)


def test_a_module_wholly_below_the_ground_is_not_built_and_the_ground_supports_the_floor_above(tmp_path):
    # The ground rises 9 m: the north part of the 0 to 5 m ground floor lies wholly below it, and the floors above stand on it.
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]), terrain_path=_sloped_terrain(tmp_path, 9.0))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m")
    plates = json.loads(res.plates_path.read_text())["plates"]
    northmost = lambda floor: max(np.array(p["outline"])[:, 1].max() for p in plates if p["floor"] == floor)
    assert 0 < res.floor_areas[0] < 30 * 12                 # the buried north part is not built
    assert northmost(0) < northmost(2)
    assert res.floor_areas[2] == pytest.approx(30 * 12, rel=1e-6)       # supported by the ground, not by a plate below


def test_massing_traces_the_terrain_on_the_device_of_the_run(tmp_path, monkeypatch):
    # Another device would have its kernels compiled first: about 25 s on the CPU of a machine that carves on the GPU.
    import torch
    from urbansolarcarver.rays import context_geometry
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]), terrain_path=_sloped_terrain(tmp_path, 3.0))
    devices, trace = [], context_geometry.ground_heights

    def recorded(vertices, faces, grid_origin, voxel_size, resolution, device):
        devices.append(device)
        return trace(vertices, faces, grid_origin, voxel_size, resolution, torch.device("cpu"))

    monkeypatch.setattr(context_geometry, "ground_heights", recorded)
    monkeypatch.setattr("urbansolarcarver.compute_device.resolve_compute_device", lambda choice: f"resolved {choice}")
    _massing(cfg, thr, tmp_path / "m")
    assert devices == ["resolved cpu"]

def test_nothing_buildable_gives_valid_empty_outputs(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))

    def low_only(occ):
        z = np.flatnonzero(occ.any(axis=(0, 1)))
        mask = occ.copy()
        mask[:, :, z.min() + 3:] = False      # 3 m left: lower than the 5 m ground floor
        return mask
    _set_mask(thr, low_only)
    with pytest.warns(UserWarning, match="no floor plates"):
        res = _massing(cfg, thr, tmp_path / "m", plate_tolerance=0.0)
    assert res.n_plates == 0 and res.total_floor_area == 0.0
    assert json.loads(res.plates_path.read_text())["plates"] == []
    assert res.mesh_path.is_file()


def test_uses_the_preprocessing_voxel_size(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    a = _massing(cfg, thr, tmp_path / "a")
    b = _massing(cfg, thr, tmp_path / "b", voxel_size=2.0)       # config differs from the run
    assert a.floor_areas == pytest.approx(b.floor_areas)
    with pytest.raises(ValueError, match="min_plate_dimension"):
        _massing(cfg, thr, tmp_path / "c", voxel_size=0.5, grid_step=0.5, min_plate_dimension=0.5)


def test_run_report_has_a_massing_section(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    _massing(cfg, thr, tmp_path / "out" / "massing")
    report = (tmp_path / "out" / "run_report.md").read_text(encoding="utf-8")
    assert "## Massing" in report and "Total floor area" in report


def test_uneven_base_still_builds_plates(tmp_path):
    vol = _box([30, 12, 20])
    v = vol.vertices.copy()
    low = v[:, 2] < 1e-9
    v[low, 2] -= 0.01 * (v[low, 0] + 15)          # 0.3 m over 30 m
    vol.vertices = v
    cfg, thr = _run_upstream(tmp_path, vol)
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m")
    assert res.floor_areas[0] == pytest.approx(30 * 12, rel=0.02)


def test_ground_floor_starts_at_the_base_of_a_volume_turned_against_the_grid(tmp_path):
    """A box turned 30 degrees in plan, 19.5 m high: the grid starts at its base (z 0), and so does the ground floor, which draws
    the whole footprint although the columns along the walls are only partly inside it."""
    volume = _box([30, 12, 19.5])
    volume.apply_transform(trimesh.transformations.rotation_matrix(np.radians(30.0), [0, 0, 1]))
    cfg, thr = _run_upstream(tmp_path, volume)
    preprocessing_folder = tmp_path / "out" / "preprocessing"
    pre_manifest = json.loads((preprocessing_folder / "manifest.json").read_text(encoding="utf-8"))
    occupancy = np.load(preprocessing_folder / pre_manifest["voxel_grid_path"]).astype(bool)
    lowest_layer = np.flatnonzero(occupancy.any(axis=(0, 1))).min()
    assert pre_manifest["origin"][2] + lowest_layer * pre_manifest["voxel_size"] == pytest.approx(0.0)
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m")
    ground_floor_plates = [p for p in json.loads(res.plates_path.read_text())["plates"] if p["floor"] == 0]
    assert ground_floor_plates and all(p["z_bottom"] == pytest.approx(0.0) for p in ground_floor_plates)
    assert res.floor_areas[0] == pytest.approx(30 * 12, rel=1e-6)


def test_the_top_floor_ends_at_or_below_the_highest_point_of_the_volume(tmp_path):
    """A 19.5 m box: the highest occupied voxel layer spans 19..20, and every column has it (rays hit the roof).

    Floors of 5 m, then 3 m, from z 0 end at 5, 8, 11, 14, 17 and 20 m; the floor 17..20 would stand 0.5 m above the box.
    """
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 19.5]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m")
    plates = json.loads(res.plates_path.read_text())["plates"]
    assert len(res.floor_areas) == 5 and all(area == pytest.approx(30 * 12, rel=1e-6) for area in res.floor_areas)
    assert max(p["z_top"] for p in plates) == pytest.approx(17.0)


def _join_keeping_panels(mesh_paths, joined_path):
    """One PLY of several test surface files with vertex normals, so load_mesh keeps their panels apart."""
    meshes = [trimesh.load(path, force="mesh", process=False) for path in mesh_paths]
    joined = trimesh.Trimesh(np.vstack([mesh.vertices for mesh in meshes]),
                             np.vstack([mesh.faces + offset for mesh, offset in
                                        zip(meshes, np.cumsum([0] + [len(mesh.vertices) for mesh in meshes[:-1]]))]),
                             vertex_normals=np.vstack([mesh.vertex_normals for mesh in meshes]), process=False)
    joined.export(joined_path, vertex_normal=True)


@pytest.mark.slow
def test_the_new_building_model_builds_a_ground_floor_with_supported_stacking(tmp_path):
    """The model examples/test_inputs/new_building with the irradiance starting values (full year) and massing defaults,
    carved at 864.58 kWh, which keeps 3,974 of its 6,338 voxels (70 % of the score is above it)."""
    from pathlib import Path
    from urbansolarcarver import api
    from urbansolarcarver.settings.load_config import build_config_from_mode_starting_values
    from urbansolarcarver.run_context import RunContext
    examples = Path(__file__).resolve().parent.parent / "examples"
    _join_keeping_panels([examples / "test_inputs" / "new_building" / "neighbor_roofs.ply",
                          examples / "test_inputs" / "new_building" / "neighbor_windows.ply"], tmp_path / "test_surfaces.ply")
    cfg = build_config_from_mode_starting_values({
        "mode": "irradiance", "max_volume_path": str(examples / "test_inputs" / "new_building" / "max_volume.ply"),
        "test_surface_path": str(tmp_path / "test_surfaces.ply"),
        "epw_path": str(examples / "weather" / "USA_CO_Golden-NREL.724666_TMY3.epw"), "out_dir": str(tmp_path / "run"),
        "threshold": 864.58, "performance_readout": False})
    assert cfg.plate_stacking == "supported"
    api.run_pipeline(cfg, tmp_path / "run", produce=["massing"], context=RunContext())
    plates = json.loads((tmp_path / "run" / "massing" / "plates.json").read_text(encoding="utf-8"))
    ground_floor_plates = [plate for plate in plates["plates"] if plate["floor"] == 0]
    assert ground_floor_plates and all(plate["z_bottom"] == pytest.approx(0.0) for plate in ground_floor_plates)
    assert plates["floor_area_m2_per_floor"][0] > 0
    highest_z = json.loads((tmp_path / "run" / "preprocessing" / "manifest.json").read_text(encoding="utf-8"))["max_volume_highest_z"]
    assert max(plate["z_top"] for plate in plates["plates"]) <= highest_z + 1e-6


def test_massing_ignores_a_max_volume_file_edited_after_preprocessing(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    _box([36, 18, 20]).export(tmp_path / "max_volume.ply")      # edited in place
    res = _massing(cfg, thr, tmp_path / "m")
    assert res.floor_areas[0] == pytest.approx(30 * 12, rel=1e-6)


def test_preprocessing_saves_the_footprint_in_world_coordinates(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20], center_xy=(500000.0, 4200000.0)))
    saved = json.loads((tmp_path / "out" / "preprocessing" / "footprint.json").read_text(encoding="utf-8"))
    assert len(saved["polygons"]) == 1
    polygon = saved["polygons"][0]
    exterior = np.array(polygon["exterior"])
    assert polygon["holes"] == []
    assert np.allclose(exterior.min(0), [499985.0, 4199994.0], atol=1e-6)
    assert np.allclose(exterior.max(0), [500015.0, 4200006.0], atol=1e-6)
    manifest = json.loads((tmp_path / "out" / "preprocessing" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["footprint_path"] == "footprint.json"
    assert "max_volume_path" not in manifest


def test_footprint_not_matching_the_voxels_falls_back(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    # The saved footprint is replaced by a shifted one, as if from another volume.
    path = tmp_path / "out" / "preprocessing" / "footprint.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    for polygon in saved["polygons"]:
        polygon["exterior"] = [[x + 25.0, y] for x, y in polygon["exterior"]]
    path.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.warns(UserWarning, match="does not match"):
        res = _massing(cfg, thr, tmp_path / "m")
    assert res.n_plates == 6


def test_empty_footprint_falls_back_to_voxels(tmp_path, monkeypatch):
    from urbansolarcarver.geometry import floor_plates as mg
    monkeypatch.setattr(mg, "footprint_polygons", lambda mesh, offset_xy: [])
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))     # preprocessing writes []
    saved = json.loads((tmp_path / "out" / "preprocessing" / "footprint.json").read_text(encoding="utf-8"))
    assert saved == {"polygons": []}
    _set_mask(thr, lambda occ: occ)
    with pytest.warns(UserWarning, match="voxel footprint"):
        res = _massing(cfg, thr, tmp_path / "m")
    assert res.n_plates == 6
    # The voxel footprint covers every column the box touches: between the
    # true 30 x 12 m and one voxel more on each axis (31 x 13 m).
    assert 30 * 12 - 1e-6 <= res.floor_areas[0] <= 31 * 13 + 1e-6


def test_plates_avoid_removed_columns(tmp_path):
    """A chimney kept as context inside the max volume: no plate stands in the columns it took."""
    import shapely
    from shapely.geometry import Polygon, box
    chimney = _box([3, 3, 30], center_xy=(2.0, 0.5), z0=-5.0)
    context_path = tmp_path / "context.ply"
    chimney.export(context_path)
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]), context_path=str(context_path))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "out" / "massing")
    plates = json.loads(res.plates_path.read_text())["plates"]
    assert plates
    manifest = json.loads((tmp_path / "out" / "preprocessing" / "manifest.json").read_text())
    occ = np.load(tmp_path / "out" / "preprocessing" / manifest["voxel_grid_path"]).astype(bool)
    ox, oy = manifest["origin"][:2]
    size = manifest["voxel_size"]
    lo, hi = chimney.bounds
    taken = [box(ox + i * size, oy + j * size, ox + (i + 1) * size, oy + (j + 1) * size)
             for i, j in np.argwhere(~occ.any(axis=2))
             if lo[0] <= ox + (i + 0.5) * size <= hi[0] and lo[1] <= oy + (j + 0.5) * size <= hi[1]]
    assert len(taken) >= 6   # the columns whose centre lies inside the chimney (or on its faces)
    removed = shapely.union_all(taken)
    for plate in plates:
        assert Polygon(plate["outline"], plate["holes"]).intersection(removed).area < 1e-6


# ------------------------------------------------------------- Develop: FAR, coverage, height limit
def _plates(res):
    return json.loads(res.plates_path.read_text())


def test_no_development_settings_give_todays_plates(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    plain = _plates(_massing(cfg, thr, tmp_path / "a", min_plate_dimension=6.0))
    with_choices = _plates(_massing(cfg, thr, tmp_path / "b", min_plate_dimension=6.0, allocation=0.0, keep_side="interior"))
    assert with_choices["plates"] == plain["plates"]
    assert plain["development"]["binding"] is None and plain["development"]["floor_area_target"] is None


@pytest.mark.slow
def test_without_rules_the_envelope_and_the_form_have_the_same_floor_area(tmp_path):
    """Develop's Envelope row and Buildable form row measure the same floors the same way, on the plates as drawn: a module
    sum gave the envelope a few m² less than the form that fills it."""
    # The maximum volume of examples/test_inputs/new_building, whose angled faces make plates that differ from their modules
    volume = trimesh.load(Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "new_building" / "max_volume.ply", force="mesh")
    cfg, thr = _run_upstream(tmp_path, volume)
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m")
    dev = _plates(res)["development"]
    assert dev["capacity_m2"] == pytest.approx(res.total_floor_area, abs=1e-6)


def test_far_trims_the_massing_to_the_target(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=600.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["floor_area_target"] == pytest.approx(1200.0) and dev["binding"] == "far"
    assert dev["capacity_m2"] == pytest.approx(6 * 360.0, rel=1e-6)
    assert res.total_floor_area <= 1200.0 + 36.0


def test_far_above_capacity_keeps_the_full_fill_and_names_the_envelope(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=5.0, plot_area=600.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["binding"] == "envelope" and dev["capacity_m2"] < dev["floor_area_target"]
    assert res.total_floor_area == pytest.approx(6 * 360.0, rel=1e-6)
    assert dev["room_floor_area_m2"] == 0.0 and not (res.plates_path.parent / "room.obj").exists()    # the envelope is filled


def test_a_shortfall_the_maximum_volume_cannot_fill_is_written_as_still_short_not_cut(tmp_path):
    """FAR 5 on a plot of 600 m2 asks for 3,000 m2; the uncarved box holds 6 floors of 360 m2. The envelope cuts nothing,
    so the 840 m2 missing are still short, and the app must not read them as cut."""
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=5.0, plot_area=600.0, min_plate_dimension=6.0)
    cut = _plates(res)["development"]["envelope_cut"]
    assert cut is not None and cut["floor_area_m2"] == 0.0
    assert cut["still_short_m2"] == pytest.approx(3000.0 - 6 * 360.0, rel=1e-6)
    assert not (res.plates_path.parent / "outside.obj").exists()


def test_the_refill_goes_on_past_a_module_that_overshoots_the_target(tmp_path):
    """A 59 x 10 m bar, module 10: two rows of half-modules, the middle one wide. At 3,338 m2 the trimming leaves three
    front halves on the top floor that draw nothing (3,150 m2 drawn). Putting the wide back half in again draws 3,340, over
    the target; the next one draws 3,250, which fits, and must be taken: the form ends within a module of its target."""
    cfg, thr = _run_upstream(tmp_path, _box([59, 10, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=3.338, plot_area=1000.0, min_plate_dimension=10.0)
    assert 3338.0 - 100.0 <= res.total_floor_area <= 3338.0 + 1e-6
    assert _plates(res)["development"]["binding"] == "far"


def test_height_limit_drops_upper_floors(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", height_limit=11.0)
    assert len(res.floor_areas) == 3 and _plates(res)["development"]["storeys"] == 3
    assert _plates(res)["development"]["binding"] == "height_limit"         # the limit alone stops the form


def test_a_height_limit_above_the_envelope_binds_nothing(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", height_limit=40.0)
    assert len(res.floor_areas) == 6 and _plates(res)["development"]["binding"] is None


def test_a_height_limit_binds_when_a_coverage_cap_trims_nothing(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", height_limit=11.0, site_coverage=1.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["storeys"] == 3 and dev["binding"] == "height_limit"


def test_height_limit_below_the_ground_floor_builds_nothing(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    with pytest.warns(UserWarning, match="no floor plates fit"):
        res = _massing(cfg, thr, tmp_path / "m", height_limit=4.0)
    assert res.n_plates == 0 and any(issue.code == "no_plates_fit" for issue in res.issues)


def test_height_limit_below_the_ground_floor_with_far_and_coverage_builds_nothing_and_says_what_is_short(tmp_path):
    # No floor under the limit: no extra to grow, no cut to grow into, and the whole of FAR missing
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    with pytest.warns(UserWarning, match="no floor plates fit"):
        res = _massing(cfg, thr, tmp_path / "m", height_limit=3.0, floor_area_ratio=2.0, site_coverage=0.7, plot_area=360.0)
    development = _plates(res)["development"]
    assert res.n_plates == 0
    assert development["floor_area_m2"] == 0.0 and development["room_floor_area_m2"] == 0.0
    assert development["floor_area_target"] == pytest.approx(720.0)
    assert development["per_storey"] == []

@pytest.mark.slow
@pytest.mark.parametrize("allocation, keep_side", [(0.0, "frontage"), (1.0, "interior")])
def test_the_drawn_floor_area_lands_at_or_just_under_the_far_target(tmp_path, allocation, keep_side):
    # A box at an angle to the grid: the narrow-part pass drops thin stacks after trimming, and drawn plates differ from bay areas.
    box = _box([43, 27, 30])
    box.apply_transform(trimesh.transformations.rotation_matrix(0.35, [0, 0, 1]))
    cfg, thr = _run_upstream(tmp_path, box)
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, floor_area_ratio=3.0, plot_area=1161.0,
                   allocation=allocation, keep_side=keep_side)
    target = 3483.0
    assert target - 2 * 36.0 <= res.total_floor_area <= target + 1e-6


def test_far_above_capacity_with_a_coverage_cap_that_trims_names_coverage(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=5.0, site_coverage=0.3, plot_area=600.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["binding"] == "coverage"
    assert dev["footprint_m2"] <= 0.3 * 600.0 + 1e-6            # putting modules back toward FAR never breaks the coverage cap

def _lower_half(occ):
    """A carving that keeps the lower half of the maximum volume: the envelope holds half its floor area."""
    kept = occ.copy()
    kept[:, :, occ.shape[2] // 2:] = False
    return kept


def test_far_beyond_the_envelope_cuts_the_floors_this_form_needs_to_reach_it(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=900.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["binding"] == "envelope" and res.total_floor_area < 1800.0
    cut = dev["envelope_cut"]
    assert cut["floor_area_m2"] == pytest.approx(1800.0 - res.total_floor_area, abs=36.0)     # the shortfall, no more
    assert cut["still_short_m2"] == pytest.approx(0.0, abs=36.0)                               # the max volume holds the rest
    outside = res.plates_path.parent / "outside.obj"
    assert outside.is_file()
    mesh = trimesh.load(outside, force="mesh", process=False)
    assert mesh.bounds[1][2] > 10.0                                         # above the kept lower half


def test_without_a_plot_area_far_reads_the_maximum_volumes_footprint(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["plot_area"] == pytest.approx(360.0) == pytest.approx(dev["max_volume_footprint_m2"])
    assert dev["floor_area_target"] == pytest.approx(720.0)


def test_the_cut_grows_with_far_and_the_max_volume_says_what_it_cannot_hold(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=3.0, plot_area=900.0, min_plate_dimension=6.0)
    cut = _plates(res)["development"]["envelope_cut"]
    assert cut["floor_area_m2"] == pytest.approx(6 * 360.0 - res.total_floor_area, abs=36.0)  # up to the maximum volume
    assert cut["still_short_m2"] == pytest.approx(2700.0 - 6 * 360.0, abs=36.0)


def test_a_far_the_envelope_meets_cuts_nothing_and_removes_an_earlier_cut(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=900.0, min_plate_dimension=6.0)
    assert (tmp_path / "m" / "outside.obj").is_file()
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=0.5, plot_area=900.0, min_plate_dimension=6.0)
    assert _plates(res)["development"]["envelope_cut"] is None
    assert not (tmp_path / "m" / "outside.obj").exists()                 # not left from the earlier run


def test_the_room_within_coverage_lies_on_the_forms_own_stacks(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=1.0, site_coverage=0.3, plot_area=600.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    # the room fills the envelope's six storeys over at most the coverage cap's footprint, not the whole envelope
    assert 6 * dev["footprint_m2"] - res.total_floor_area <= dev["room_floor_area_m2"] <= 6 * 180.0 - res.total_floor_area + 36.0
    assert dev["room_floor_area_m2"] < dev["capacity_m2"] - res.total_floor_area - 36.0


def test_the_room_the_envelope_leaves_is_drawn_and_counted(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=600.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    assert dev["room_floor_area_m2"] == pytest.approx(dev["capacity_m2"] - res.total_floor_area, abs=1.0)
    assert (res.plates_path.parent / "room.obj").is_file()


def test_a_form_the_envelope_holds_has_no_cut(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=600.0, min_plate_dimension=6.0)
    assert _plates(res)["development"]["envelope_cut"] is None
    assert not (res.plates_path.parent / "outside.obj").exists()


def _massing_with(cfg_path, thr_dir, out, **settings):
    """_massing with settings a command-line override cannot hold (lists and mappings), written into a copy of the config."""
    import yaml
    from urbansolarcarver import massing
    from urbansolarcarver.settings.load_config import load_config
    config = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    path = cfg_path.with_name(f"config_{out.name}.yaml")
    path.write_text(yaml.safe_dump({**config, **settings}), encoding="utf-8")
    return massing(thr_dir, load_config(str(path)), out)


TWO_SITES = [{"name": "West", "outline": [[-15, -6], [0, -6], [0, 6], [-15, 6]]},
             {"name": "East", "outline": [[0, -6], [15, -6], [15, 6], [0, 6]]}]


def test_rules_per_site_trim_each_site_to_its_own_far_on_its_own_area(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, floor_area_ratio=1.0, rules_per_site=True,
                        development_sites=TWO_SITES, site_rules={"West": {"floor_area_ratio": 3.0}})
    dev = _plates(res)["development"]
    west, east = dev["sites"]
    assert (west["name"], west["plot_area"], east["plot_area"]) == ("West", pytest.approx(180.0), pytest.approx(180.0))
    assert west["floor_area_target"] == pytest.approx(540.0) and west["floor_area_m2"] == pytest.approx(540.0, abs=36.0)
    assert east["floor_area_target"] == pytest.approx(180.0) and east["floor_area_m2"] == pytest.approx(180.0, abs=36.0)
    assert east["footprint_cap"] is None                        # West's entry has no coverage; East takes the shared none
    assert dev["floor_area_target"] == pytest.approx(720.0)
    assert res.total_floor_area == pytest.approx(west["floor_area_m2"] + east["floor_area_m2"], abs=1.0)


def _turned(outline, degrees):
    import shapely
    import shapely.affinity
    return shapely.affinity.rotate(shapely.Polygon(outline), degrees, origin=(0, 0))


def _two_sites_of(footprint, x):
    """*footprint* (a shapely polygon) split into a West and an East site along the line at *x*."""
    import shapely
    halves = {"West": shapely.box(-100.0, -100.0, x, 100.0), "East": shapely.box(x, -100.0, 100.0, 100.0)}
    return [{"name": name, "outline": [list(point) for point in half.intersection(footprint).exterior.coords[:-1]]}
            for name, half in halves.items()]


@pytest.mark.slow
@pytest.mark.parametrize("outline, degrees, x, module, settings", [
    # Each site's bays alone leave pieces narrower than a module that the two sites' bays together would draw
    ([[-15, -12], [15, -12], [15, 0], [0, 0], [0, 12], [-15, 12]], 20, 0.0, 6.0,
     {"site_rules": {"West": {"site_coverage": 0.5}, "East": {"floor_area_ratio": 2.0}}}),
    # A second narrow-part pass on the two sites together would drop modules each site's own pass kept
    ([[-15, -6], [15, -6], [15, 6], [-15, 6]], 45, 4.0, 3.0,
     {"floor_area_ratio": 1.0, "site_rules": {"West": {"floor_area_ratio": 3.0}}, "plate_stacking": "free"}),
])
def test_with_rules_per_site_the_plates_are_each_sites_own(tmp_path, outline, degrees, x, module, settings):
    """Each site is trimmed and measured alone, so its plates are drawn alone too: the plates hold what the sites' figures
    add up to, and no plate lies on both sites."""
    footprint = _turned(outline, degrees)
    cfg, thr = _run_upstream(tmp_path, trimesh.creation.extrude_polygon(footprint, 20.0))
    _set_mask(thr, lambda occ: occ)
    sites = _two_sites_of(footprint, x)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=module, rules_per_site=True, development_sites=sites,
                        **settings)
    data = _plates(res)
    west, east = data["development"]["sites"]
    assert res.total_floor_area == pytest.approx(west["floor_area_m2"] + east["floor_area_m2"], abs=1.0)
    for site in (west, east):
        if site["floor_area_target"] is not None:
            assert site["floor_area_m2"] <= site["floor_area_target"] + 1e-6
    # A plate stays on its site's bays: at most half a module past the line between the sites, never on both sides of it
    for plate in data["plates"]:
        xs = [point[0] for point in plate["outline"]]
        assert max(xs) <= x + module or min(xs) >= x - module


@pytest.mark.slow
def test_with_rules_per_site_the_cut_floors_are_each_sites_own(tmp_path):
    """The floors the envelope cuts are measured for each site alone, so they are drawn alone too: the storeys' cut floor area
    is what the sites' figures add up to, not more where the cut modules of two sites touch."""
    footprint = _turned([[-15, -12], [15, -12], [15, 0], [0, 0], [0, 12], [-15, 12]], 20)
    cfg, thr = _run_upstream(tmp_path, trimesh.creation.extrude_polygon(footprint, 20.0))
    _set_mask(thr, _lower_half)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, rules_per_site=True, floor_area_ratio=2.5,
                        site_coverage=0.7, allocation=0.0, development_sites=_two_sites_of(footprint, 0.0))
    dev = _plates(res)["development"]
    cuts = [site["envelope_cut"]["floor_area_m2"] for site in dev["sites"]]
    assert min(cuts) > 0.0
    assert sum(row["cut_m2"] for row in dev["per_storey"]) == pytest.approx(sum(cuts))
    assert sum(row["extra_m2"] for row in dev["per_storey"]) == pytest.approx(dev["room_floor_area_m2"])


@pytest.mark.slow
def test_modules_where_slanted_facades_meet_are_drawn_with_their_whole_floor_area(tmp_path):
    """On an L turned 20 degrees, 6 m modules: the modules a coverage cap keeps include ones no line separates from their
    neighbours. Drawn from their voxel columns they lost most of their plates (36 m2 a floor of 130 m2 of modules); with
    an outline of their own the plates hold what the modules do."""
    footprint = _turned([[-15, -12], [15, -12], [15, 0], [0, 0], [0, 12], [-15, 12]], 20)
    cfg, thr = _run_upstream(tmp_path, trimesh.creation.extrude_polygon(footprint, 20.0))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, site_coverage=0.4, height_limit=11.0)
    dev = _plates(res)["development"]
    assert dev["storeys"] == 3 and dev["footprint_m2"] > 100.0
    for floor_area in res.floor_areas[:3]:
        assert floor_area == pytest.approx(dev["footprint_m2"], rel=0.1)


def _plan(tmp_path, volume, **values):
    """The plan of *volume* with nothing carved, and its settings."""
    from urbansolarcarver.api_core._util import load_thresholded_grid
    from urbansolarcarver.api_core.massing import plan_of
    from urbansolarcarver.settings.load_config import load_config
    from urbansolarcarver.settings.stage_settings import MassingSettings
    cfg, thr = _run_upstream(tmp_path, volume)
    _set_mask(thr, lambda occ: occ)
    path = cfg.with_name("config_plan.yaml")
    path.write_text(yaml.safe_dump({**yaml.safe_load(cfg.read_text(encoding="utf-8")), **values}), encoding="utf-8")
    settings = MassingSettings.from_config(load_config(str(path)))
    return (*plan_of(settings, load_thresholded_grid(thr)), settings)


def test_a_plan_gives_each_sites_form_without_writing_a_run(tmp_path):
    """The plan of a carved envelope answers for a set of rules directly (api_core/massing_plan.py): each site's modules, drawn
    alone, hold the floor area the site's figures name."""
    plan, source, settings = _plan(tmp_path, _box([30, 12, 20]), min_plate_dimension=6.0, floor_area_ratio=1.0, rules_per_site=True,
                                   development_sites=TWO_SITES, site_rules={"West": {"floor_area_ratio": 3.0}})
    floors, development, _room, _cut, site_runs = plan.planned(settings)
    assert source == "mesh" and not (tmp_path / "out" / "massing").exists()
    assert plan.drawn_area(floors) == pytest.approx(development["floor_area_m2"])
    for site, run in zip(development["sites"], site_runs):
        assert plan.drawn_modules(plan.base, run["reached"], "site")[1] == pytest.approx(site["floor_area_m2"])
    # Another step of height or spread on the same plan: a lower, wider form of the same floor area
    spread = plan.planned(settings.model_copy(update={"allocation": 1.0}), with_room=False)[1]
    assert spread["storeys"] <= development["storeys"] and spread["footprint_m2"] >= development["footprint_m2"]


def test_rules_over_all_sites_as_one_plot_name_a_site_the_form_leaves_empty(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))

    def west_lower(occ):                    # the envelope on West half as tall as on East
        kept = occ.copy()
        kept[: kept.shape[0] // 2, :, kept.shape[2] // 2:] = False
        return kept
    _set_mask(thr, west_lower)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, floor_area_ratio=2.0, site_coverage=0.8,
                        allocation=0.0, development_sites=TWO_SITES)
    dev = _plates(res)["development"]
    # Tallest: East's taller stacks reach FAR, West keeps nothing though its envelope holds floors
    assert dev["empty_sites"] == ["West"]
    steps = {step["allocation"]: step["empty_sites"] for step in dev["by_allocation"]}
    assert steps[0.0] == ["West"] and steps[1.0] == []             # the widest footprint reaches West too
    per_site = _massing_with(cfg, thr, tmp_path / "s", min_plate_dimension=6.0, floor_area_ratio=2.0, site_coverage=0.8,
                             allocation=0.0, development_sites=TWO_SITES, rules_per_site=True)
    assert _plates(per_site)["development"]["empty_sites"] is None     # each site its own rules: none is left to the others


def test_a_site_whose_only_modules_are_too_narrow_to_draw_is_named_as_empty(tmp_path):
    """One module kept on West is 5 m deep where a plate is at least 6 m wide: no floor is drawn there although a module is kept."""
    from urbansolarcarver.geometry import floor_plates as mg
    from urbansolarcarver.api_core.massing_plan import bays_by_site, site_polygons
    plan, _source, _settings = _plan(tmp_path, _box([30, 10, 20]), min_plate_dimension=6.0, development_sites=TWO_SITES)
    xy = (plan.cells_ij + 0.5) * plan.voxel_size
    in_west = bays_by_site(site_polygons(plan.drawn_sites, plan.grid_origin), xy, plan.bay, plan.n_bays) == 0
    kept = plan.mask_of(plan.full_fill)
    kept[:, np.flatnonzero(in_west)[1:]] = False
    floors = mg.floors_of_mask(plan.full_fill, kept, plan.cells_ij, plan.bay, plan.grid_shape)
    assert plan.mask_of(floors)[:, in_west].any() and plan.empty_sites_of(floors) == ["West"]
    assert plan.empty_sites_of(plan.full_fill) == []


def test_a_sites_height_limit_leaves_its_own_upper_floors_empty(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, rules_per_site=True, development_sites=TWO_SITES,
                        site_rules={"West": {"height_limit": 8.0}, "East": {"floor_area_ratio": 6.0}})
    west, east = _plates(res)["development"]["sites"]
    assert west["storeys"] == 2 and west["height_m"] <= 8.0 + 1e-6
    assert west["binding"] == "height_limit"                    # West's own limit alone stops it
    assert east["storeys"] == 6


def test_with_rules_per_site_the_floors_of_the_run_report_are_those_the_sites_stand_on(tmp_path):
    """A height limit for the whole plot stays stored while the sites have their own: the floors built are counted on every
    level, so the total is too, not the levels under the stored limit ("Storeys built: 6 of 3")."""
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, rules_per_site=True, development_sites=TWO_SITES,
                        height_limit=8.0, site_rules={"West": {"height_limit": 8.0}, "East": {"floor_area_ratio": 6.0}})
    summary = json.loads((res.plates_path.parent / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    assert summary["floors_built"] == 6 and summary["floors"] >= summary["floors_built"]


def test_the_envelope_within_the_rules_is_the_form_and_its_extra(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=1.0, site_coverage=0.5, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    within = dev["within_rules"]
    assert within["floor_area_m2"] == pytest.approx(res.total_floor_area + dev["room_floor_area_m2"])
    assert within["footprint_m2"] <= 0.5 * 360.0 + 1e-6 and within["storeys"] == 6       # every floor, on half the footprint
    assert within["floor_area_m2"] < dev["capacity_m2"]                                    # coverage holds it under the envelope's fill


def test_each_step_of_height_or_spread_says_what_it_builds_and_what_it_misses(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=900.0, min_plate_dimension=6.0, allocation=0.5)
    dev = _plates(res)["development"]
    steps = dev["by_allocation"]
    assert [step["allocation"] for step in steps] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert steps[2]["floor_area_m2"] == pytest.approx(res.total_floor_area)               # the step built is one of them
    for step in steps:
        assert step["short_m2"] == pytest.approx(1800.0 - step["floor_area_m2"])
        assert step["counted_short_m2"] == pytest.approx(step["short_m2"]) and step["cut_m2"] > 0.0
    assert dev["counted_short_m2"] == steps[2]["counted_short_m2"]
    assert _plates(_massing(cfg, thr, tmp_path / "n", min_plate_dimension=6.0))["development"]["by_allocation"] is None


def test_a_run_that_changes_only_the_step_reuses_the_steps_compared_before(tmp_path, monkeypatch):
    import sys
    module = sys.modules["urbansolarcarver.api_core.massing"]
    built = []
    figures = module._step_figures
    monkeypatch.setattr(module, "_step_figures", lambda step, *rest: built.append(step) or figures(step, *rest))
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    rules = dict(floor_area_ratio=2.0, plot_area=900.0, min_plate_dimension=6.0)
    first = _plates(_massing(cfg, thr, tmp_path / "m", allocation=0.5, **rules))["development"]
    assert len(built) == 5
    built.clear()
    # Another step, same carving and rules: only that step is built; the other four rows are the earlier run's
    second = _plates(_massing(cfg, thr, tmp_path / "m", allocation=1.0, **rules))["development"]
    assert built == [1.0]
    for before, after in zip(first["by_allocation"], second["by_allocation"]):
        assert after["floor_area_m2"] == pytest.approx(before["floor_area_m2"])
    assert second["compared_key"] == first["compared_key"]
    # A rule changed: all five again
    built.clear()
    _massing(cfg, thr, tmp_path / "m", allocation=1.0, **{**rules, "floor_area_ratio": 1.5})
    assert len(built) == 5


def test_each_storey_gives_the_forms_floor_area_and_the_floors_cut(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=2.0, plot_area=900.0, min_plate_dimension=6.0)
    dev = _plates(res)["development"]
    storeys = dev["per_storey"]
    assert sum(row["floor_m2"] for row in storeys) == pytest.approx(res.total_floor_area)
    assert sum(row["cut_m2"] for row in storeys) == pytest.approx(dev["envelope_cut"]["floor_area_m2"])
    form_top = max(row["top_m"] for row in storeys if row["floor_m2"] > 0.0)
    assert all(row["bottom_m"] >= form_top - 1e-6 for row in storeys if row["cut_m2"] > 0.0)  # the cut floors are above the form
    assert storeys[0]["bottom_m"] == pytest.approx(0.0)


def _one_module_over_the_ground_floor(occ):
    """The ground floor full, and above it one module in the middle of the plan, too narrow to draw a plate."""
    cols, rows, layers = (np.flatnonzero(occ.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1)))
    above = np.zeros_like(occ)
    above[cols[0] + 3:cols[0] + 7, rows[0] + 3:rows[0] + 6] = True
    above[:, :, :layers[0] + 5] = True
    return occ & above


@pytest.mark.parametrize("per_site", [False, True])
def test_a_floor_that_draws_no_plate_is_no_storey(tmp_path, per_site):
    cfg, thr = _run_upstream(tmp_path, _box([13, 11, 8]))
    _set_mask(thr, _one_module_over_the_ground_floor)
    outline = [[-6.5, -5.5], [6.5, -5.5], [6.5, 5.5], [-6.5, 5.5]]
    sites = dict(rules_per_site=True, development_sites=[{"name": "Plot", "outline": outline}]) if per_site else {}
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=3.0, floor_area_ratio=2.0, **sites)
    dev = _plates(res)["development"]
    assert [area > 0.0 for area in res.floor_areas] == [True, False]
    for figures in (dev, dev["within_rules"], *(dev["by_allocation"]), *(dev["sites"] or [])):
        assert (figures["storeys"], figures["height_m"]) == (1, 5.0)
        assert figures["footprint_m2"] == pytest.approx(143.0)
    assert dev["capacity_storeys"] == 1 and dev["capacity_footprint_m2"] == pytest.approx(143.0)


def test_a_transfer_moves_what_a_short_site_misses_onto_the_extra_of_a_site_that_receives(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, _lower_half)
    rules = {"West": {"floor_area_ratio": 4.0}, "East": {"floor_area_ratio": 0.5}}
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, rules_per_site=True, development_sites=TWO_SITES,
                        site_rules=rules)
    before = _plates(res)["development"]
    west_short = before["sites"][0]["floor_area_target"] - before["sites"][0]["floor_area_m2"]
    east_extra = before["sites"][1]["room_floor_area_m2"]
    assert west_short > 36.0 and east_extra > 36.0 and before["transfer"] is None

    res = _massing_with(cfg, thr, tmp_path / "run" / "massing", min_plate_dimension=6.0, rules_per_site=True, development_sites=TWO_SITES,
                        site_rules=rules, transfer_shortfall=True)
    dev = _plates(res)["development"]
    west, east = dev["sites"]
    moved = min(west_short, east_extra)
    assert dev["transfer"]["short_m2"] == pytest.approx(west_short)
    assert east["received_m2"] == pytest.approx(moved, abs=36.0) and west["received_m2"] == 0.0
    assert dev["transfer"]["still_short_m2"] == pytest.approx(west_short - east["received_m2"])
    assert before["counted_short_m2"] == before["sites"][0]["counted_short_m2"] == pytest.approx(west_short)
    assert dev["counted_short_m2"] == dev["transfer"]["still_short_m2"] and west["counted_short_m2"] == pytest.approx(west_short)
    assert east["room_floor_area_m2"] == pytest.approx(east_extra - east["received_m2"], abs=1e-6)
    # a study of the massing traces the form and the floors received together
    form, received, standing = (trimesh.load(res.out_dir / name, force="mesh") for name in ("plates.obj", "received.obj", "standing.obj"))
    assert received.volume > 0.0 and standing.volume == pytest.approx(form.volume + received.volume)
    assert [geometry.path for geometry in run_geometry_files(tmp_path / "run", only="massing")] == [res.out_dir / "standing.obj"]
    assert res.total_floor_area == pytest.approx(west["floor_area_m2"] + east["floor_area_m2"], abs=1.0)  # the form is unchanged

    rules["East"]["receives"] = False
    res = _massing_with(cfg, thr, tmp_path / "run" / "massing", min_plate_dimension=6.0, rules_per_site=True, development_sites=TWO_SITES,
                        site_rules=rules, transfer_shortfall=True)
    dev = _plates(res)["development"]
    assert dev["transfer"]["received_m2"] == 0.0 and dev["transfer"]["still_short_m2"] == pytest.approx(west_short)
    assert not (res.out_dir / "received.obj").exists() and not (res.out_dir / "standing.obj").exists()
    assert [geometry.path for geometry in run_geometry_files(tmp_path / "run", only="massing")] == [res.mesh_path]


@pytest.mark.parametrize("target, missing, counted", [
    (None, 0.0, None),
    (1000.0, 0.0, 0.0),
    (1000.0, 36.0, 0.0),            # one module of 6 m
    (1000.0, 36.1, 36.1),
    (10000.0, 49.9, 0.0),           # more than a module, under half a percent of the target
    (10000.0, 50.0, 50.0),
])
def test_a_shortfall_of_one_module_or_under_half_a_percent_counts_as_far_reached(target, missing, counted):
    from urbansolarcarver.api_core.massing_plan import counted_short
    assert counted_short(target, missing, module_area=36.0) == counted


def test_a_site_under_half_a_percent_short_of_its_far_has_reached_it_and_gives_nothing_to_a_transfer(tmp_path):
    """The west site misses 30 m2 of 7,230: more than a module (25 m2), and 0.4 % of what its FAR permits."""
    cfg, thr = _run_upstream(tmp_path, _box([60, 40, 20]))
    _set_mask(thr, lambda occ: occ)
    sites = [{"name": "West", "outline": [[-30, -20], [0, -20], [0, 20], [-30, 20]]},
             {"name": "East", "outline": [[0, -20], [30, -20], [30, 20], [0, 20]]}]
    res = _massing_with(cfg, thr, tmp_path / "run" / "massing", min_plate_dimension=5.0, rules_per_site=True, development_sites=sites,
                        site_rules={"West": {"floor_area_ratio": 7230.0 / 1200.0}, "East": {"floor_area_ratio": 0.5}},
                        transfer_shortfall=True)
    dev = _plates(res)["development"]
    west, east = dev["sites"]
    assert west["floor_area_target"] - west["floor_area_m2"] == pytest.approx(30.0, abs=0.5) and east["room_floor_area_m2"] > 1000.0
    assert [west["counted_short_m2"], east["counted_short_m2"], dev["counted_short_m2"]] == [0.0, 0.0, 0.0]
    assert dev["transfer"] == {"short_m2": 0.0, "received_m2": 0.0, "still_short_m2": 0.0}
    assert not (res.out_dir / "received.obj").exists()
    assert west["envelope_cut"] is None
    assert all(step["counted_short_m2"] == 0.0 for step in dev["by_allocation"])


def test_the_build_reports_its_progress_through_the_steps_compared_and_its_seconds(tmp_path):
    from urbansolarcarver.run_context import RunContext, run_context
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    _set_mask(thr, lambda occ: occ)
    seen = []
    with run_context(RunContext(on_progress=lambda stage, done, total: seen.append((stage, done, total)))):
        res = _massing(cfg, thr, tmp_path / "m", floor_area_ratio=1.0, min_plate_dimension=6.0, allocation=0.5)
    # the form, then each of the four other steps of height or spread; the files are the last part
    assert [(done, total) for stage, done, total in seen if stage == "massing"] == [(1, 6), (2, 6), (3, 6), (4, 6), (5, 6)]
    assert _plates(res)["development"]["build_seconds"] > 0.0


def test_rules_that_fit_no_site_and_names_that_two_sites_share_are_reported(tmp_path):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    twins = [{**site, "name": "West"} for site in TWO_SITES]
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, rules_per_site=True, development_sites=twins,
                        site_rules={"West": {"floor_area_ratio": 3.0}, "zzz": {"floor_area_ratio": 1.0}})
    found = {issue.code: issue.values for issue in res.issues}
    assert found["site_rules_without_a_site"] == {"names": ["zzz"]}
    assert found["sites_with_one_name"] == {"names": ["West"]}


@pytest.mark.parametrize("settings", [{"rules_per_site": False}, {"rules_per_site": True}])
def test_rules_that_fit_their_sites_or_are_not_used_give_no_report(tmp_path, settings):
    cfg, thr = _run_upstream(tmp_path, _box([30, 12, 20]))
    names = ["West"] if settings["rules_per_site"] else ["zzz"]
    res = _massing_with(cfg, thr, tmp_path / "m", min_plate_dimension=6.0, development_sites=TWO_SITES,
                        site_rules={name: {"floor_area_ratio": 3.0} for name in names}, **settings)
    assert not {"site_rules_without_a_site", "sites_with_one_name"} & {issue.code for issue in res.issues}
