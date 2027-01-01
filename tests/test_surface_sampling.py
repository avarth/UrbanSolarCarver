"""Test-surface sampling (surface_sampling.py): coplanarity, boundary samples,
edge taper and degenerate faces."""
import pytest
import numpy as np


class TestCoplanarityCheck:
    """Tests for discretize_surface_with_normals coplanarity filtering."""

    def _make_planar_mesh(self, normal_spread_deg=0.0):
        """Create a two-triangle unit quad, optionally bent.

        Raising vertex 2 (shared by both triangles) by tan(normal_spread_deg)
        tilts the two triangles in different directions. Each face normal then
        sits about 0.7 x normal_spread_deg from the mean normal, which is the
        angle the coplanarity check compares with its tolerance.
        """
        import trimesh
        # Base: flat quad on XY plane
        verts = np.array([
            [0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
        ], dtype=np.float64)
        faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)

        if normal_spread_deg > 0:
            tilt_height = np.tan(np.radians(normal_spread_deg))
            verts[2, 2] = tilt_height

        return trimesh.Trimesh(vertices=verts, faces=faces, process=False)

    def test_within_tolerance_accepted(self):
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._make_planar_mesh(normal_spread_deg=3.0)
        pts, norms, _mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=0.2, coplanarity_tol_deg=5.0)
        assert pts.shape[0] > 0, "3° spread should pass 5° tolerance"

    def test_exceeds_tolerance_rejected(self):
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._make_planar_mesh(normal_spread_deg=10.0)
        pts, norms, _mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=0.2, coplanarity_tol_deg=5.0)
        assert pts.shape[0] == 0, "10° spread should fail 5° tolerance"

    def test_single_triangle_always_passes(self):
        """A single-face mesh has zero spread, so it is always planar."""
        import trimesh
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        verts = np.array([[0, 0, 0], [2, 0, 0], [1, 2, 0]], dtype=np.float64)
        faces = np.array([[0, 1, 2]], dtype=np.int32)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        pts, norms, _mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=0.3)
        assert pts.shape[0] > 0

    def test_analysis_mesh_returned(self):
        """Planar mesh should return an AnalysisMesh with 1:1 face mapping."""
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals, AnalysisMesh
        mesh = self._make_planar_mesh(normal_spread_deg=0.0)
        pts, norms, analysis_mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=0.2)
        assert pts.shape[0] > 0
        assert isinstance(analysis_mesh, AnalysisMesh)
        # Face count == sample point count (1:1 mapping)
        assert len(analysis_mesh.faces) == pts.shape[0]

    def test_all_rejected_returns_empty_arrays_and_no_analysis_mesh(self):
        """When all components fail planarity, the points and normals are empty (n, 3) arrays and analysis_mesh is None."""
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._make_planar_mesh(normal_spread_deg=20.0)
        pts, norms, analysis_mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=0.2, coplanarity_tol_deg=5.0)
        assert pts.shape == (0, 3)
        assert norms.shape == (0, 3)
        assert analysis_mesh is None

    @pytest.mark.parametrize("offset", [0.0, 0.3], ids=["corner on the lattice", "off the lattice"])
    def test_sample_step_larger_than_face(self, offset):
        """A face smaller than sample_step still gets one sample point, on the face and with its normal: zero points would
        leave it unprotected, and preprocessing would refuse a surface made only of such faces.

        At offset 0 the lattice point at the world origin lies on the quad's corner; at 0.3 no lattice point is near it, and
        the point comes from the edge seeding.
        """
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._make_planar_mesh(normal_spread_deg=0.0)  # 1x1 quad
        mesh.apply_translation([offset, offset, 0.0])
        pts, norms, analysis_mesh, _w, _ts = discretize_surface_with_normals(mesh, sample_step=10.0)
        assert pts.shape == (1, 3)
        x, y, z = pts[0]
        assert offset <= x <= offset + 1.0 and offset <= y <= offset + 1.0 and z == 0.0
        np.testing.assert_allclose(norms, [[0.0, 0.0, 1.0]])


class TestEdgeSampling:
    """Tests for boundary edge seeding in sample_planar_surface."""

    def _make_flat_quad(self, width=1.0, height=1.0):
        """Create a flat rectangular trimesh on the XY plane."""
        import trimesh
        verts = np.array([
            [0, 0, 0], [width, 0, 0], [width, height, 0], [0, height, 0],
        ], dtype=np.float64)
        faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
        return trimesh.Trimesh(vertices=verts, faces=faces, process=False)

    def test_edge_coverage(self):
        """Every boundary segment should have a sample point nearby."""
        from urbansolarcarver.geometry.surface_sampling import sample_planar_surface
        from shapely.geometry import LineString
        mesh = self._make_flat_quad(1.0, 1.0)
        step = 0.3
        pts, norms, qv, qf, _w = sample_planar_surface(mesh, sample_step=step)
        # Project points to XY (mesh is on XY plane)
        pts_2d = pts[:, :2]
        # Check that every point along the boundary has a nearby sample
        boundary = LineString([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])
        max_gap = 0
        for d in np.arange(0, boundary.length, step * 0.25):
            bp = boundary.interpolate(d)
            dists = np.linalg.norm(pts_2d - np.array([bp.x, bp.y]), axis=1)
            max_gap = max(max_gap, dists.min())
        # Corners have slightly larger gaps because edge points are offset
        # inward; allow up to 1.2 * step.
        assert max_gap < step * 1.2, (
            f"Largest gap from boundary to nearest sample: {max_gap:.3f} "
            f"(should be < {step * 1.2:.3f})"
        )

    def test_no_duplicate_near_grid(self):
        """Edge points should not be too close to interior grid points."""
        from urbansolarcarver.geometry.surface_sampling import sample_planar_surface
        mesh = self._make_flat_quad(2.0, 2.0)
        step = 0.4
        pts, _, _, _, _w = sample_planar_surface(mesh, sample_step=step)
        # All pairwise distances should be > step * 0.3 (generous margin)
        from scipy.spatial import cKDTree
        pts_2d = pts[:, :2]
        if len(pts_2d) > 1:
            tree = cKDTree(pts_2d)
            dists, _ = tree.query(pts_2d, k=2)  # k=2: nearest != self
            min_pair_dist = dists[:, 1].min()
            assert min_pair_dist > step * 0.3, (
                f"Points too close: {min_pair_dist:.4f} < {step * 0.3:.4f}"
            )

    def test_analysis_mesh_count(self):
        """Quad face count must equal sample point count (1:1 mapping)."""
        from urbansolarcarver.geometry.surface_sampling import sample_planar_surface
        mesh = self._make_flat_quad(1.0, 1.0)
        pts, norms, qv, qf, _w = sample_planar_surface(mesh, sample_step=0.3)
        assert len(qf) == len(pts), (
            f"Quad faces ({len(qf)}) != points ({len(pts)})"
        )

    def test_thin_rectangle_gets_edge_points(self):
        """A rectangle thinner than sample_step gets edge points along its whole length.

        The 0.1 x 3 m strip lies at x 0.2 to 0.3, between the lattice columns x = 0 and 0.5, so no grid point falls inside
        it: without the edge seeding it would get only the fallback point at its centre (0.25, 1.5), 1.5 m from its ends.
        """
        from urbansolarcarver.geometry.surface_sampling import sample_planar_surface
        step = 0.5
        mesh = self._make_flat_quad(0.1, 3.0)
        mesh.apply_translation([0.2, 0.0, 0.0])
        pts, norms, qv, qf, _w = sample_planar_surface(mesh, sample_step=step)
        assert ((pts[:, 0] >= 0.2) & (pts[:, 0] <= 0.3) & (pts[:, 2] == 0.0)).all(), "every point lies on the strip"
        # Every place on the strip's centre line has a sample point within one step. Measured: 0.35 m at most, in the
        # 0.70 m gap between the first two points (y 0.15 and 0.85), where the deduplication drops the points between.
        along = np.arange(0.0, 3.0 + 1e-9, step / 20)
        nearest = np.min(np.hypot(pts[None, :, 0] - 0.25, pts[None, :, 1] - along[:, None]), axis=1)
        assert nearest.max() < step, f"a part of the strip is {nearest.max():.2f} m from every sample point"


class TestEdgeTaper:
    """edge_taper design weights: distance-to-boundary ramp on sample points."""

    def _flat_quad(self, w, h, z=0.0):
        import trimesh
        verts = np.array([[0, 0, z], [w, 0, z], [w, h, z], [0, h, z]],
                         dtype=np.float64)
        faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
        return trimesh.Trimesh(vertices=verts, faces=faces, process=False)

    def test_taper_off_returns_ones(self):
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._flat_quad(10, 10)
        pts, _n, _m, w, stats = discretize_surface_with_normals(
            mesh, sample_step=1.0, edge_taper=0.0)
        assert w.shape == (pts.shape[0],)
        np.testing.assert_array_equal(w, 1.0)
        assert stats == []

    def test_square_ramp_matches_analytic_distance(self):
        """On a rectangle the boundary distance is min(x, w-x, y, h-y)."""
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        taper = 2.0
        mesh = self._flat_quad(10, 10)
        pts, _n, _m, w, _s = discretize_surface_with_normals(
            mesh, sample_step=0.5, edge_taper=taper)
        x, y = pts[:, 0], pts[:, 1]
        dist = np.minimum.reduce([x, 10 - x, y, 10 - y])
        expected = np.clip(dist / taper, 0.0, 1.0)
        np.testing.assert_allclose(w, expected, atol=1e-4)
        # Deep interior reaches full weight; edge-seeded points are ~0.
        assert w.max() == pytest.approx(1.0)
        assert w.min() < 0.05

    def test_exploded_coincident_panels_have_no_seam(self):
        """Two abutting coplanar panels with duplicated (coincident) vertices
        weld into one component (trimesh process=True), so the internal seam
        must NOT count as a boundary."""
        import trimesh
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        verts = np.array([
            # panel A: [0,5]x[0,10]
            [0, 0, 0], [5, 0, 0], [5, 10, 0], [0, 10, 0],
            # panel B: [5,10]x[0,10], seam vertices duplicated
            [5, 0, 0], [10, 0, 0], [10, 10, 0], [5, 10, 0],
        ], dtype=np.float64)
        faces = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]],
                         dtype=np.int32)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
        assert len(mesh.split(only_watertight=False)) == 1, "panels must weld"

        pts, _n, _m, w, _s = discretize_surface_with_normals(
            mesh, sample_step=0.5, edge_taper=1.0)
        # Points on the seam line (x≈5) but deep inside the outline must have
        # full weight; a phantom seam boundary would drag them to ~0.
        on_seam = (np.abs(pts[:, 0] - 5.0) < 0.3) & (np.abs(pts[:, 1] - 5.0) < 2.0)
        assert on_seam.any(), "expected samples near the seam"
        assert w[on_seam].min() > 0.99

    def test_narrow_component_warns_and_never_reaches_full_weight(self):
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        mesh = self._flat_quad(1.5, 20)  # narrower than 2 x taper
        with pytest.warns(UserWarning, match="never reaches full weight"):
            pts, _n, _m, w, stats = discretize_surface_with_normals(
                mesh, sample_step=0.25, edge_taper=1.0)
        assert w.max() < 1.0
        assert len(stats) == 1
        assert stats[0]["max_weight"] < 1.0

    def test_hole_boundary_tapers(self):
        """Interior holes count as boundary: points near the hole edge taper."""
        import trimesh
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        # 10x10 plate with a 2x2 hole in the middle (ring of 8 triangles).
        o = [[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]
        i = [[4, 4, 0], [6, 4, 0], [6, 6, 0], [4, 6, 0]]
        verts = np.array(o + i, dtype=np.float64)
        faces = np.array([
            [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
            [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7],
        ], dtype=np.int32)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        pts, _n, _m, w, _s = discretize_surface_with_normals(
            mesh, sample_step=0.5, edge_taper=1.0)
        # A point ~0.5 m from the hole edge must taper to ~0.5 even though it
        # is 3.5 m from the outer boundary.
        near_hole = (np.abs(pts[:, 0] - 3.5) < 0.15) & (np.abs(pts[:, 1] - 5.0) < 0.15)
        assert near_hole.any()
        assert w[near_hole].max() < 0.6

    def test_l_shape_concave(self):
        """Concave (L-shaped) outlines are handled by plain boundary distance."""
        import trimesh
        from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
        # L: 10x10 square minus the [4..10]x[4..10] corner.
        verts = np.array([
            [0, 0, 0], [10, 0, 0], [10, 4, 0], [4, 4, 0], [4, 10, 0], [0, 10, 0],
        ], dtype=np.float64)
        faces = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 5]],
                         dtype=np.int32)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        pts, _n, _m, w, _s = discretize_surface_with_normals(
            mesh, sample_step=0.5, edge_taper=1.0)
        assert ((w >= 0.0) & (w <= 1.0)).all()
        # Centers of both legs are >= 1 m from any edge: full weight.
        leg_a = (np.abs(pts[:, 0] - 7.0) < 0.3) & (np.abs(pts[:, 1] - 2.0) < 0.3)
        leg_b = (np.abs(pts[:, 0] - 2.0) < 0.3) & (np.abs(pts[:, 1] - 7.0) < 0.3)
        assert w[leg_a].min() > 0.99
        assert w[leg_b].min() > 0.99


def _sampling_settings(**changes):
    from urbansolarcarver.settings.load_config import user_config
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    return PreprocessingSettings.from_config(user_config(
        max_volume_path="x", test_surface_path="x", out_dir="x",
        mode="tilted_plane", tilted_plane_angle_deg=45,
        grid_step=1.0, voxel_size=1.0, **changes))


def test_zero_area_face_does_not_drop_panel_and_bent_panel_warns():
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import sample_surface
    rect = trimesh.Trimesh([[0, 0, 0], [4, 0, 0], [4, 0, 3], [0, 0, 3], [4, 0, 3]],
                           [[0, 1, 2], [0, 2, 3], [1, 2, 4]], process=False)  # last face: zero area
    bent = trimesh.Trimesh([[10, 0, 0], [14, 0, 0], [14, 1, 3], [10, 0, 3]],
                           [[0, 1, 2], [0, 2, 3]], process=False)
    with pytest.warns(UserWarning, match="1 non-planar"):
        pts, *_ = sample_surface(trimesh.util.concatenate([rect, bent]), _sampling_settings())
    assert len(pts) > 0 and pts[:, 0].max() <= 4.0  # the rectangle is sampled, the bent panel is not


@pytest.mark.parametrize("corners", [
    [[0, 0, 0], [0, 20, 0], [0, 20, 6], [0, 0, 6]],          # wall facing +x
    [[0, 20, 0], [0, 0, 0], [0, 0, 6], [0, 20, 6]],          # wall facing -x
    [[0, 0, 0], [20, 0, 0], [20, 0, 6], [0, 0, 6]],          # wall facing -y
    [[20, 0, 0], [0, 0, 0], [0, 0, 6], [20, 0, 6]],          # wall facing +y
    [[0, 0, 3], [20, 0, 3], [20, 6, 3], [0, 6, 3]],          # roof facing up
    [[0, 0, 0], [20, 2, 0], [20, 2, 6], [0, 0, 6]],          # wall turned 6 deg
])
def test_each_patch_is_centred_on_its_point_and_faces_its_normal(corners):
    """The patch drawn for a point lies on it, whichever way the panel faces (a mirrored patch showed another point's value)."""
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
    mesh = trimesh.Trimesh(np.array(corners, dtype=np.float64), [[0, 1, 2], [0, 2, 3]], process=False)
    points, normals, analysis_mesh, _w, _s = discretize_surface_with_normals(mesh, sample_step=0.5)
    quads = analysis_mesh.vertices[analysis_mesh.faces]
    np.testing.assert_allclose(quads.mean(axis=1), points, atol=1e-5)
    winding = np.cross(quads[:, 1] - quads[:, 0], quads[:, 2] - quads[:, 0])
    winding /= np.linalg.norm(winding, axis=1, keepdims=True)
    np.testing.assert_allclose(winding, normals, atol=1e-5)
    np.testing.assert_allclose(normals[0], mesh.face_normals[0], atol=1e-6)


def _plate_with_a_sliver(rise):
    import trimesh
    """A flat 10 x 10 m plate whose south edge carries a sliver triangle: its apex stands *rise* above the edge, so its normal is 90 degrees off."""
    vertices = [[0, 0, 0], [10, 0, 0], [5, 0, rise], [10, 10, 0], [0, 10, 0]]
    faces = [[2, 1, 3], [2, 3, 4], [2, 4, 0], [0, 1, 2]]
    return trimesh.Trimesh(np.array(vertices, dtype=np.float64), np.array(faces), process=False)


def test_a_sliver_that_stays_on_the_plane_does_not_fail_a_flat_panel():
    from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
    points, _, _, _, _ = discretize_surface_with_normals(_plate_with_a_sliver(1e-6), 1.0)
    assert len(points) > 0 and np.ptp(points[:, 2]) < 1e-5


def test_a_sliver_that_leaves_the_plane_still_fails_the_panel():
    from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
    with pytest.warns(UserWarning, match="1 non-planar"):
        points, _, _, _, _ = discretize_surface_with_normals(_plate_with_a_sliver(0.01), 1.0)
    assert len(points) == 0


def test_every_roof_of_the_new_building_model_is_sampled():
    from pathlib import Path
    from urbansolarcarver.geometry.io import load_mesh
    from urbansolarcarver.run_context import RunContext, run_context
    from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals
    roofs = Path(__file__).resolve().parent.parent / "examples/test_inputs/new_building/neighbor_roofs.ply"
    context = RunContext()
    with run_context(context):
        points, *_ = discretize_surface_with_normals(load_mesh(str(roofs)), 1.0)
    assert context.issues == [] and len(points) == 2378

def test_the_skipped_surfaces_are_told_with_their_reason_and_triangles():
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import SkippedSurfaces, discretize_surface_with_normals
    flat = trimesh.Trimesh([[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0]], [[0, 1, 2], [0, 2, 3]], process=False)
    bent = trimesh.Trimesh([[10, 0, 0], [14, 0, 0], [14, 1, 3], [10, 0, 3]], [[0, 1, 2], [0, 2, 3]], process=False)
    skipped = SkippedSurfaces()
    with pytest.warns(UserWarning, match="1 non-planar"):
        discretize_surface_with_normals(trimesh.util.concatenate([flat, bent]), 1.0, skipped_surfaces=skipped)
    assert skipped.surface_count == 2 and [surface["reason"] for surface in skipped.surfaces] == ["non-planar"]
    assert skipped.surfaces[0]["triangles"].shape == (2, 3, 3) and skipped.surfaces[0]["triangles"][:, :, 0].min() == 10

def test_skip_reason_says_why_a_run_would_leave_a_surface_out():
    """The sampler's flatness rule on its own, as Inspect calls it: flat (with a sliver a few micrometres off its plane), bent, no area."""
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import skip_reasons
    square = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
    flat = trimesh.Trimesh(square, [[0, 1, 2], [0, 2, 3]], process=False)
    bent = trimesh.Trimesh([*square[:3], [0, 1, 0.5]], [[0, 1, 2], [0, 2, 3]], process=False)
    sliver = trimesh.Trimesh([*square, [0.5, 0.5, 2e-6]], [[0, 1, 4], [1, 2, 4], [0, 4, 2], [0, 2, 3]], process=False)     # it fills the joint 0-4-2
    line = trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]], process=False)
    point = trimesh.Trimesh([[0, 0, 0], [0, 0, 0], [0, 0, 0]], [[0, 1, 2]], process=False)
    one = trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]], process=False)
    hair = trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [0, 1e-13, 0]], [[0, 1, 2]], process=False)     # area under 1e-12 m2, not zero
    meshes = [flat, bent, sliver, line, point, one, hair]
    triangles = np.concatenate([mesh.triangles for mesh in meshes])
    numbers = np.concatenate([[surface] * len(mesh.faces) for surface, mesh in enumerate(meshes)])
    faces = np.concatenate([mesh.faces + 100 * surface for surface, mesh in enumerate(meshes)])
    reasons = skip_reasons(triangles, faces, numbers, len(meshes))
    assert reasons == [None, "non-planar", None, "degenerate", "degenerate", None, "degenerate"]
    assert reasons == [skip_reasons(mesh.triangles, mesh.faces, [0] * len(mesh.faces), 1)[0] for mesh in meshes]   # one by one, as a run asks


def _block(sides_only=False):
    import trimesh
    box = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
    if sides_only:
        box.update_faces(np.abs(box.face_normals[:, 2]) < 0.5)
    return box


# A flat surface of five triangles on a 2 x 3 grid of points 4 m apart. The edge from 0 to 4 belongs to three of them, and what is
# left of the outline has open ends.
_OVERLAPPING = ([[0, 0, 0], [0, 4, 0], [4, 0, 0], [4, 4, 0], [8, 0, 0], [8, 4, 0]], [[0, 5, 2], [4, 1, 0], [5, 0, 4], [5, 4, 1], [2, 0, 4]])
_PANEL_TWICE = ([[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0]] * 2, [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]])


@pytest.mark.parametrize("make, reason", [
    (_block, "non-planar"),
    (lambda: _block(sides_only=True), "non-planar"),
    (lambda: _OVERLAPPING, "overlapping"),
    (lambda: _PANEL_TWICE, "overlapping"),
], ids=["closed box", "four walls", "overlapping triangles", "a panel stored twice"])
def test_a_surface_with_area_that_cannot_be_sampled_is_left_out_with_its_reason(tmp_path, make, reason):
    """Opposite walls of a block cancel in the sum of the normals, so it was said to have no area. Overlapping triangles stopped the
    run with a KeyError. The good panel beside it keeps its points, and Inspect's rule gives the same reason."""
    import trimesh
    from urbansolarcarver.geometry.io import load_mesh
    from urbansolarcarver.geometry.surface_sampling import SkippedSurfaces, discretize_surface_with_normals, skip_reasons
    bad = make()
    if isinstance(bad, tuple):
        bad = trimesh.Trimesh(*bad, process=False)
    good = trimesh.Trimesh([[50, 0, 0], [54, 0, 0], [54, 4, 0], [50, 4, 0]], [[0, 1, 2], [0, 2, 3]], process=False)
    trimesh.util.concatenate([bad, good]).export(tmp_path / "surfaces.ply")
    mesh = load_mesh(str(tmp_path / "surfaces.ply"))

    skipped = SkippedSurfaces()
    with pytest.warns(UserWarning, match=reason):
        points, *_ = discretize_surface_with_normals(mesh, 1.0, skipped_surfaces=skipped)
    assert len(points) == 25 and points[:, 0].min() == 50
    assert {surface["reason"] for surface in skipped.surfaces} == {reason}

    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))
    _, numbers = np.unique(labels, return_inverse=True)
    reasons = skip_reasons(mesh.triangles, mesh.faces, numbers, numbers.max() + 1)
    assert {r for r in reasons if r} == {reason} and reasons.count(None) == 1


@pytest.mark.parametrize("make, said, not_said", [
    (_block, "1 not flat", "overlapping"),
    (lambda: _PANEL_TWICE, "2 with overlapping triangles", "not flat"),
    (lambda: ([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]]), "1 without area", "not flat"),
], ids=["closed box", "a panel stored twice", "no area"])
def test_the_error_without_a_usable_surface_gives_the_reasons_found(tmp_path, make, said, not_said):
    """It always blamed joined walls, and told the user to check the grid step."""
    import trimesh
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.geometry.io import load_mesh
    from urbansolarcarver.geometry.surface_sampling import sample_surface
    surface = make()
    if isinstance(surface, tuple):
        surface = trimesh.Trimesh(*surface, process=False)
    surface.export(tmp_path / "surfaces.ply")
    with pytest.warns(UserWarning), pytest.raises(InputError, match="No points sampled from test surfaces") as refused:
        sample_surface(load_mesh(str(tmp_path / "surfaces.ply")), _sampling_settings())
    assert said in str(refused.value)
    assert not_said not in str(refused.value) and "grid_step" not in str(refused.value)


def test_a_mode_that_ignores_the_edge_taper_does_not_warn_of_a_narrow_surface():
    """The angle rule ignores the weights, so the taper protects no surface less."""
    import warnings
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import sample_surface
    strip = trimesh.Trimesh([[0, 0, 0], [6, 0, 0], [6, 0, 2], [0, 0, 2]], [[0, 1, 2], [0, 2, 3]], process=False)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _, _, _, weights, taper_stats = sample_surface(strip, _sampling_settings(edge_taper=5.0))
    assert (weights == 1.0).all() and taper_stats == []


def test_surfaces_with_an_outline_are_never_called_overlapping():
    """A hole, and two holes that touch the outline or each other at a corner, leave an even number of outline edges at every corner."""
    import trimesh
    from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals, skip_reasons
    cells = [(x, y) for x in range(5) for y in range(5) if (x, y) not in {(1, 1), (2, 2), (0, 4)}]
    corners = [[x + dx, y + dy, 0] for x, y in cells for dx, dy in ((0, 0), (1, 0), (1, 1), (0, 1))]
    faces = [[4 * i + a for a in face] for i in range(len(cells)) for face in ((0, 1, 2), (0, 2, 3))]
    panel = trimesh.Trimesh(corners, faces)
    assert skip_reasons(panel.triangles, panel.faces, np.zeros(len(panel.faces), dtype=int), 1) == [None]
    points, *_ = discretize_surface_with_normals(panel, 0.5)
    assert not (((points > 1.01) & (points < 1.99))[:, :2].all(axis=1)).any()      # none in the hole
