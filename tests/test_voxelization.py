"""Voxelization of the maximum volume (voxelization.py): the grid of a cube, the Warp
parity voxelizer and the grid budget."""
import pytest
import numpy as np
import torch


class TestVoxelizeInvariants:
    def test_voxelize_produces_filled_grid(self, tiny_cube_mesh):
        """The 10 m cube at 2 m voxels, padded by the default 20 % of its side (2 m), gives a 7-voxel grid from -7 m whose
        filled voxels are exactly the solid 5 x 5 x 5 block with centres inside the cube (-4 to 4 m); the centres at +-6 m lie
        outside. A hollow shell would leave the 27 inner voxels empty, a shifted origin would move the block. The cube has no sealed
        cavity, so this also covers voxelize_mesh skipping binary_fill_holes: the grid comes back solid without it."""
        from urbansolarcarver.rays.voxelization import voxelize_mesh
        grid, origin, extent, res = voxelize_mesh(tiny_cube_mesh, voxel_size=2.0)
        assert grid.dtype == torch.uint8
        assert res == 7 and extent == pytest.approx(14.0)
        np.testing.assert_allclose(origin, [-7.0, -7.0, -7.0])
        expected = np.zeros((7, 7, 7), dtype=np.uint8)
        expected[1:6, 1:6, 1:6] = 1
        np.testing.assert_array_equal(grid.cpu().numpy(), expected)


def _warp_cpu_available():
    from urbansolarcarver.rays.warp_kernels import dda_backend_available
    return dda_backend_available(torch.device("cpu"))


class TestWarpVoxelizer:
    """Parity ray-casting voxelizer vs the trimesh rasterize-and-fill path."""

    def _trimesh_reference(self, mesh, voxel_size, margin_frac):
        """Run voxelize_mesh with the Warp path disabled."""
        import urbansolarcarver.rays.voxelization as voxelization
        from urbansolarcarver.rays.voxelization import voxelize_mesh
        saved = voxelization.voxelize_solid_warp
        voxelization.voxelize_solid_warp = lambda *a, **k: None
        try:
            grid, origin, _, res = voxelize_mesh.__wrapped__(
                mesh, voxel_size=voxel_size, margin_frac=margin_frac
            )
        finally:
            voxelization.voxelize_solid_warp = saved
        return grid.cpu().numpy().astype(bool), origin, res

    @pytest.mark.skipif(not _warp_cpu_available(), reason="Warp CPU unavailable")
    def test_cube_matches_center_truth_exactly(self):
        """On a boundary-aligned cube, the parity voxelizer must reproduce
        the center-inside ground truth voxel for voxel."""
        import trimesh
        from urbansolarcarver.rays.voxelization import voxelize_solid_warp
        cube = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
        res, vs = 7, 2.0
        origin = np.array([-7.0, -7.0, -7.0])
        occ = voxelize_solid_warp(cube.vertices, cube.faces, origin, vs, res, torch.device("cpu"))

        centers = origin[0] + (np.arange(res) + 0.5) * vs
        in1d = (centers > -5.0) & (centers < 5.0)
        truth = np.zeros((res,) * 3, dtype=bool)
        ix = np.nonzero(in1d)[0]
        truth[np.ix_(ix, ix, ix)] = True
        np.testing.assert_array_equal(occ, truth)

    @pytest.mark.skipif(not _warp_cpu_available(), reason="Warp CPU unavailable")
    @pytest.mark.parametrize("shape", ["sphere", "box"])
    @pytest.mark.parametrize(
        "device",
        ["cpu", pytest.param("cuda", marks=pytest.mark.gpu)],
    )
    def test_differences_confined_to_surface_shell(self, shape, device):
        """Warp and trimesh voxelizations may disagree only within one
        voxel of the surface (center-based vs conservative shell)."""
        import trimesh
        from scipy.ndimage import binary_dilation
        from urbansolarcarver.rays.voxelization import voxelize_solid_warp

        if shape == "sphere":
            mesh = trimesh.creation.icosphere(subdivisions=3, radius=8.0)
        else:
            mesh = trimesh.creation.box(extents=(11.0, 7.0, 5.0))
        ref, origin, res = self._trimesh_reference(mesh, 0.5, 0.1)
        occ = voxelize_solid_warp(mesh.vertices, mesh.faces, origin, 0.5, res, torch.device(device))

        st = np.ones((3, 3, 3), dtype=bool)
        assert not (occ & ~binary_dilation(ref, structure=st)).any()
        assert not (ref & ~binary_dilation(occ, structure=st)).any()
        if shape == "box":      # its sides are whole voxels: trimesh adds the layer the surface touches, the parity rule none
            assert occ.sum() == 22 * 14 * 10
        else:                   # and the interiors overwhelmingly agree
            assert (ref & occ).sum() / (ref | occ).sum() > 0.9


def test_warp_voxelizer_failure_raises_instead_of_switching_to_trimesh(monkeypatch):
    """A Warp run that fails (here a simulated CUDA out-of-memory) must raise:
    trimesh classifies boundary voxels differently, and a long-lived session
    would cache that other grid for the geometry.  The trimesh path is only
    for when Warp cannot run on the device at all."""
    import trimesh
    import urbansolarcarver.rays.voxelization as voxelization
    from urbansolarcarver.rays.voxelization import voxelize_mesh
    from urbansolarcarver.session import CarverSession

    def failing_warp_voxelizer(*args, **kwargs):
        raise RuntimeError("simulated CUDA out of memory")

    monkeypatch.setattr(voxelization, "voxelize_solid_warp", failing_warp_voxelizer)
    cube = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
    with CarverSession("cpu") as session:
        with pytest.raises(RuntimeError, match="simulated CUDA out of memory"):
            voxelize_mesh(cube, voxel_size=1.0, margin_frac=0.1,
                          device=torch.device("cpu"), session=session)


class TestVoxelGridPlan:
    """The grid size is planned and checked against the budget from the mesh
    bounds alone, before anything is allocated."""

    def test_plan_matches_the_voxelized_grid(self):
        import trimesh
        from urbansolarcarver.rays.voxelization import voxelize_mesh
        from urbansolarcarver.settings.grid_planning import plan_voxel_grid
        slab = trimesh.creation.box(extents=(40.0, 10.0, 5.0))
        slab.apply_translation([3.0, -7.0, 2.0])
        plan = plan_voxel_grid(slab.bounds, voxel_size=2.0, margin_frac=0.05)
        _, origin, extent, resolution = voxelize_mesh.__wrapped__(
            slab, voxel_size=2.0, margin_frac=0.05, device=torch.device("cpu"))
        assert plan.resolution == resolution
        assert plan.total_voxels == resolution ** 3
        assert plan.extent == pytest.approx(extent)
        np.testing.assert_allclose(plan.origin, origin)

    def test_budget_check_accepts_a_small_grid_and_rejects_a_large_one(self):
        from urbansolarcarver.errors import ConfigError
        from urbansolarcarver.settings.grid_planning import (
            MAX_GRID_VOXELS, check_voxel_grid_budget, plan_voxel_grid,
        )
        bounds = np.array([[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]])
        check_voxel_grid_budget(plan_voxel_grid(bounds, voxel_size=1.0, margin_frac=0.0))
        side = int(np.ceil(MAX_GRID_VOXELS ** (1 / 3))) + 1
        too_fine = 10.0 / side
        with pytest.raises(ConfigError) as caught:
            check_voxel_grid_budget(plan_voxel_grid(bounds, voxel_size=too_fine, margin_frac=0.0))
        assert caught.value.errors[0].field == "voxel_size"

    def test_voxelize_mesh_rejects_an_oversized_grid_before_allocating(self, monkeypatch):
        import trimesh
        import urbansolarcarver.rays.voxelization as voxelization
        from urbansolarcarver.rays.voxelization import voxelize_mesh
        from urbansolarcarver.settings.grid_planning import MAX_GRID_VOXELS

        def voxelizer_must_not_run(*args, **kwargs):
            pytest.fail("the voxelizer ran (and allocated) for a grid over the budget")

        monkeypatch.setattr(voxelization, "voxelize_solid_warp", voxelizer_must_not_run)
        cube = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
        side = int(np.ceil(MAX_GRID_VOXELS ** (1 / 3))) + 1
        with pytest.raises(ValueError, match="voxel_size"):
            voxelize_mesh.__wrapped__(cube, voxel_size=10.0 / side, margin_frac=0.0,
                                      device=torch.device("cpu"))


def _boxes(*bounds):
    import trimesh
    return trimesh.util.concatenate([trimesh.creation.box(bounds=[low, high]) for low, high in bounds])


@pytest.mark.skipif(not _warp_cpu_available(), reason="Warp CPU unavailable")
@pytest.mark.parametrize("centre_only", [False, True])
@pytest.mark.parametrize("device", ["cpu", pytest.param("cuda", marks=pytest.mark.gpu)])
def test_buildings_that_share_a_wall_leave_the_gap_beside_them_as_wide_as_it_is(device, centre_only):
    """At a shared wall a ray leaves one building and enters the next at once. Counted as one crossing, inside and outside were
    swapped from there on: the 5 m gap came out 3 m wide, and of four buildings that touch in both directions a quarter was lost."""
    from urbansolarcarver.rays.voxelization import voxelize_solid_warp
    mesh = _boxes(((0, 0, 0), (5, 6, 6)), ((5, 0, 0), (10, 6, 8)), ((0, 6, 0), (5, 12, 8)), ((5, 6, 0), (10, 12, 8)),
                  ((15, 0, 0), (25, 12, 8)))
    grid = voxelize_solid_warp(mesh.vertices, mesh.faces, np.array([-2.0, -2.0, -2.0]), 1.0, 30, torch.device(device),
                               centre_only=centre_only)
    truth = np.zeros((30, 30, 30), dtype=bool)
    truth[2:12, 2:14, 2:10] = True
    truth[2:7, 2:8, 8:10] = False       # the first building is 2 m lower
    truth[17:27, 2:14, 2:10] = True
    np.testing.assert_array_equal(grid, truth)


@pytest.mark.skipif(not _warp_cpu_available(), reason="Warp CPU unavailable")
@pytest.mark.parametrize("shift", [0.0, 0.2, 0.5])
@pytest.mark.parametrize("length", [47, 48])
def test_a_model_of_whole_voxels_fills_its_own_volume_wherever_it_lies(length, shift):
    """The grid starts on the model's corner. Centred on the model, walls on whole meters could fall in the middle of voxels, and
    these two buildings took up to 21 % more than their volume."""
    from urbansolarcarver.rays.voxelization import voxelize_mesh
    mesh = _boxes(((0, 0, 0), (20, 14, 12)), ((25, 0, 0), (length, 14, 12)))
    mesh.apply_translation([shift - 30.0, shift - 22.0, 0.0])
    grid = voxelize_mesh.__wrapped__(mesh, voxel_size=1.0, margin_frac=0.05, device=torch.device("cpu"))[0]
    assert int(grid.sum()) == (length - 5) * 14 * 12


def test_the_plan_puts_the_model_in_the_middle_with_its_corner_on_a_voxel_corner():
    from urbansolarcarver.settings.grid_planning import plan_voxel_grid
    bounds = np.array([[0.3, -4.0, 1.0], [47.3, 10.0, 13.5]])
    plan = plan_voxel_grid(bounds, voxel_size=1.0, margin_frac=0.01)
    assert plan.resolution == 47 + 2
    np.testing.assert_allclose((bounds[0] - plan.origin) % 1.0, 0.0, atol=1e-9)
    before, after = bounds[0] - plan.origin, plan.origin + plan.extent - bounds[1]
    assert (before >= 1.0 - 1e-9).all() and (np.abs(before - after) <= 1.0 + 1e-9).all()
    rounded = plan_voxel_grid(bounds + [[0.0] * 3, [2e-5] * 3], voxel_size=1.0, margin_frac=0.0)       # rounding in a file
    assert rounded.resolution == 47
