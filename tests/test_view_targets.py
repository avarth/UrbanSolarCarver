"""Tests of view_targets: the samples spread on target meshes and the rays from test points to them."""

import numpy as np
import pytest
import torch
import trimesh

from urbansolarcarver.envelope import view_targets
from urbansolarcarver.envelope.view_targets import (
    MAX_TARGET_SAMPLES, TARGET_END_OFFSET_M, target_parts, target_ray_set, target_samples)

CPU = torch.device("cpu")


def square(size, origin=(0.0, 0.0, 0.0), flip=False):
    """A square of side *size* in the plane z = origin[2], facing up (down with *flip*), as two triangles."""
    x, y, z = origin
    vertices = [[x, y, z], [x + size, y, z], [x + size, y + size, z], [x, y + size, z]]
    faces = [[0, 1, 2], [0, 2, 3]]
    if flip:
        faces = [face[::-1] for face in faces]
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=False)


def barycentric_inside(point, triangle, tolerance=1e-6):
    a, b, c = triangle
    edges = np.stack([b - a, c - a], axis=1)
    coefficients = np.linalg.lstsq(edges, point - a, rcond=None)[0]
    u, v = coefficients
    return u >= -tolerance and v >= -tolerance and u + v <= 1 + tolerance


def test_sample_count_follows_area():
    samples = target_samples([square(10.0)], 1.0)
    assert abs(len(samples.points) - 100) <= 15
    assert samples.weights.sum() == pytest.approx(1.0)
    assert np.all(samples.points[:, 2] == 0.0)
    assert np.all((samples.points[:, :2] >= 0.0) & (samples.points[:, :2] <= 10.0))
    assert samples.spacing == samples.spacing_wanted == 1.0
    assert samples.quads.shape == (len(samples.points), 4, 3)
    assert np.all(samples.target_of_sample == 0)


def test_samples_coarsen_over_limit():
    samples = target_samples([square(200.0)], 1.0)
    assert len(samples.points) <= MAX_TARGET_SAMPLES
    assert samples.spacing > samples.spacing_wanted == 1.0
    assert samples.weights.sum() == pytest.approx(1.0)


def _sampler_that_counts(monkeypatch):
    """Patch the sampling of one target to record the spacing of each call and to fail when asked for more than ten times the
    limit of samples (about 130 bytes each), as a run whose memory grew with the size of the target would."""
    real = view_targets._sample_one_target
    spacings = []

    def sample_within_bounds(mesh, spacing, seed):
        spacings.append(spacing)
        asked = mesh.area / spacing ** 2
        assert asked <= 10 * MAX_TARGET_SAMPLES, f"asked for about {asked:.0f} samples"
        return real(mesh, spacing, seed)

    monkeypatch.setattr(view_targets, "_sample_one_target", sample_within_bounds)
    return spacings


def test_a_huge_target_is_coarsened_before_its_samples_at_the_wanted_spacing_are_built(monkeypatch):
    _sampler_that_counts(monkeypatch)
    samples = target_samples([square(1000.0)], 0.25)          # 1 km2: 16 million samples at the wanted spacing
    assert len(samples.points) <= MAX_TARGET_SAMPLES
    assert samples.spacing_wanted == 0.25
    assert samples.spacing == pytest.approx(0.25 * np.sqrt(16_000_001 / MAX_TARGET_SAMPLES), rel=0.11)


def test_targets_under_the_limit_are_sampled_once_at_the_wanted_spacing(monkeypatch):
    spacings = _sampler_that_counts(monkeypatch)
    target_samples([square(10.0), square(0.2, origin=(50.0, 0.0, 0.0))], 1.0)
    assert spacings == [1.0, 1.0]


def test_tiny_target_gets_one_sample():
    tiny = square(0.2, origin=(50.0, 0.0, 0.0))
    samples = target_samples([square(10.0), tiny], 1.0)
    mine = np.flatnonzero(samples.target_of_sample == 1)
    assert len(mine) == 1
    triangle = samples.triangles[mine[0]]
    assert samples.points[mine[0]] == pytest.approx(triangle.mean(axis=0))
    larger = max(tiny.triangles, key=lambda t: 0.5 * np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])))
    assert np.allclose(triangle, larger)
    assert list(samples.target_of_sample) == sorted(samples.target_of_sample)


def test_mesh_without_faces_raises():
    with pytest.raises(ValueError):
        target_samples([trimesh.Trimesh()], 1.0)


def points_and_normals():
    points = np.array([[2.0, 3.0, 5.0], [7.0, 1.0, 4.0], [5.0, 5.0, 8.0]])
    normals = np.array([[0.0, 0.0, -1.0]] * 3)
    return points, normals


def test_ray_ends_lie_on_the_target():
    samples = target_samples([square(10.0)], 1.0)
    points, normals = points_and_normals()
    rays = target_ray_set(CPU, points, normals, samples, (0, len(samples.points)))
    assert len(rays.origins) == len(samples.points) * 3
    ends = (rays.origins.double() + rays.directions.double() * rays.lengths.double()[:, None]).numpy()
    ends[:, 2] -= TARGET_END_OFFSET_M  # back onto the target's plane (the square faces up)
    for end, sample_index in zip(ends, rays.patch_ids.numpy()):
        assert barycentric_inside(end, samples.triangles[sample_index], 1e-5)
        assert np.linalg.norm(end - samples.points[sample_index]) <= samples.spacing / 2 + 1e-5


def test_ray_fields():
    samples = target_samples([square(10.0)], 1.0)
    points, normals = points_and_normals()
    weights = np.array([1.0, 0.0, 0.5])
    rays = target_ray_set(CPU, points, normals, samples, (0, len(samples.points)), weights)
    assert rays.sub_rays is None and rays.incidence is False
    assert rays.origins.dtype == rays.directions.dtype == rays.lengths.dtype == torch.float32
    assert rays.point_ids.dtype == torch.int32
    assert rays.patch_weights.dtype == torch.float32 and len(rays.patch_weights) == len(samples.points)
    assert rays.surface_normals.shape == (3, 3) and rays.point_weights.shape == (3,)
    assert set(rays.point_ids.tolist()) == {0, 2}
    keys = list(zip(rays.patch_ids.tolist(), rays.point_ids.tolist()))
    assert keys == sorted(keys)
    assert torch.allclose(rays.directions.norm(dim=1), torch.ones(len(keys)), atol=1e-6)


def test_same_part_gives_the_same_rays():
    samples = target_samples([square(10.0)], 1.0)
    points, normals = points_and_normals()
    count = len(samples.points)
    first = target_ray_set(CPU, points, normals, samples, (0, count))
    again = target_ray_set(CPU, points, normals, samples, (0, count))
    for one, other in zip(first[:4], again[:4]):
        assert torch.equal(one, other)
    assert torch.equal(first.lengths, again.lengths)

    def ends(rays):
        end = rays.origins + rays.directions * rays.lengths[:, None]
        return {(int(s), int(p)): end[i] for i, (s, p) in enumerate(zip(rays.patch_ids, rays.point_ids))}

    whole = ends(first)
    middle = count // 2
    split = {**ends(target_ray_set(CPU, points, normals, samples, (0, middle))),
             **ends(target_ray_set(CPU, points, normals, samples, (middle, count)))}
    assert split.keys() == whole.keys()
    for key in whole:
        assert torch.allclose(split[key], whole[key], atol=1e-5)
    single = ends(target_ray_set(CPU, points, normals, samples, (7, 8)))
    for key, end in single.items():
        assert torch.allclose(end, whole[key], atol=1e-5)


def test_no_ray_when_faces_turn_away():
    samples = target_samples([square(10.0)], 1.0)
    count = len(samples.points)
    # Behind the target's face (below an upward face, looking up) and a point above whose surface faces up, away from it.
    behind = target_ray_set(CPU, np.array([[5.0, 5.0, -3.0]]), np.array([[0.0, 0.0, 1.0]]), samples, (0, count))
    assert len(behind.origins) == 0
    turned = target_ray_set(CPU, np.array([[5.0, 5.0, 3.0]]), np.array([[0.0, 0.0, 1.0]]), samples, (0, count))
    assert len(turned.origins) == 0
    facing = target_ray_set(CPU, np.array([[5.0, 5.0, 3.0]]), np.array([[0.0, 0.0, -1.0]]), samples, (0, count))
    assert len(facing.origins) == count


def test_length_reaches_the_offset_end():
    samples = target_samples([square(10.0)], 1.0)
    points, normals = points_and_normals()
    rays = target_ray_set(CPU, points, normals, samples, (0, len(samples.points)))
    end = (rays.origins.double() + rays.directions.double() * rays.lengths.double()[:, None]).numpy()
    on_target_plane = end[:, 2] - TARGET_END_OFFSET_M
    assert np.allclose(on_target_plane, 0.0, atol=1e-5)
    # The length is the distance from the point to the end, not capped by anything.
    assert float(rays.lengths.min()) >= 2.99 and float(rays.lengths.max()) < 12.0


def test_parts_never_span_two_targets():
    target_of_sample = np.array([0] * 5 + [1] * 3 + [2] * 7)
    parts = target_parts(target_of_sample, 10, 40)
    for start, end in parts:
        assert len(set(target_of_sample[start:end])) == 1
    assert parts[0][0] == 0 and parts[-1][1] == len(target_of_sample)
    assert sum(end - start for start, end in parts) == len(target_of_sample)


def test_parts_hold_at_most_rays_per_part():
    target_of_sample = np.zeros(23, dtype=np.int32)
    parts = target_parts(target_of_sample, 10, 50)
    assert all((end - start) * 10 <= 50 for start, end in parts)
    assert target_parts(target_of_sample, 1000, 50) == [(i, i + 1) for i in range(23)]


def test_module_limits():
    assert view_targets.MAX_TARGET_SAMPLES == 20_000
    assert view_targets.TARGET_END_OFFSET_M == 0.01


def test_chunked_build_gives_the_same_rays(monkeypatch):
    samples = target_samples([square(10.0)], 1.0)
    points, normals = points_and_normals()
    weights = np.array([1.0, 0.0, 0.5])
    whole = target_ray_set(CPU, points, normals, samples, (0, len(samples.points)), weights)
    monkeypatch.setattr(view_targets, "_MAX_PAIRS_PER_CHUNK", 7)
    chunked = target_ray_set(CPU, points, normals, samples, (0, len(samples.points)), weights)
    for one, other in zip(whole[:4], chunked[:4]):
        assert torch.equal(one, other)
    assert torch.equal(whole.lengths, chunked.lengths)


def test_too_many_targets_is_refused(monkeypatch):
    monkeypatch.setattr(view_targets, "MAX_TARGET_SAMPLES", 3)
    with pytest.raises(ValueError, match="3"):
        target_samples([square(1.0, origin=(i * 2.0, 0.0, 0.0)) for i in range(4)], 1.0)
