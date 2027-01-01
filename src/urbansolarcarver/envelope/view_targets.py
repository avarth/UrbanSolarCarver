"""Spread samples over the view targets and make the rays to them.

A view target is an object to keep in view, such as a monument, given as a mesh.
The view of it is measured as the share of its surface that a test point can
see. Test points are points on the surfaces from which the view is protected,
such as facades. The samples are points on the targets. Each stands for about
the same share of their area, except that a very small target still gets one
sample.

Contents
--------
- `target_samples` spreads the samples.
- `target_ray_set` makes the rays from the test points to the samples.
- `target_parts` divides the samples into parts that fit in memory.

Conventions
-----------
Lengths are in metres. Shapes are given with P for test points, S for samples
and R for rays. Samples are NumPy arrays and rays are tensors.

Background
----------
The samples are random points, uniformly distributed over each triangle of a
target. The spacing is the square root of the area that one sample stands for. A
run uses the voxel size. A triangle should get n = area / spacing**2 samples. It
gets the whole part of n, and one more with a probability equal to the rest,
which gives n on average.

If all rays to a sample ended in the same point, no ray would show whether the
target is visible between the samples. The rays from different test points to
one sample therefore end in different places, at most half the spacing from the
sample. A hash function computes each place from the numbers of the test point
and the sample. The same pair always gives the same ray, also if the rays are
made again in other parts.

A ray ends 1 cm in front of the target, so that the target itself does not block
it.
"""

from __future__ import annotations

import math
from typing import NamedTuple, Sequence

import numpy as np
import torch
import trimesh

from ..hash_constants import LOWBIAS32_M1, LOWBIAS32_M2
from .carving import SkyPatchRaySet

# Largest number of samples of all targets together. If there would be more, the
# spacing is enlarged and a warning is reported.
MAX_TARGET_SAMPLES = 20_000
# Distance between the end of a ray and the target in metres, along the normal
# of the target.
TARGET_END_OFFSET_M = 0.01

# Largest number of pairs of a sample and a test point that are calculated at
# once. Each pair takes about 200 bytes.
_MAX_PAIRS_PER_CHUNK = 2_000_000
# Largest number of steps that enlarge the spacing. They would make it 4e10
# times as large, so the loop ends long before.
_MAX_COARSEN_STEPS = 500

# Factor by which the spacing is enlarged again if there are still too many
# samples.
_COARSEN_STEP = 1.05

# The number of the test point is multiplied by this before hashing.
_POINT_MULTIPLIER = 0x9E3779B9
# Changes the first hash value, so that hashing it again gives a second one.
_SECOND_VALUE_XOR = 0x85EBCA6B
# Keeps the lowest 32 bits of a number.
_MASK_32 = 0xFFFFFFFF


class TargetSamples(NamedTuple):
    """Samples on the view targets, ordered by target.

    Attributes
    ----------
    points : (S, 3) float64 array
    normals : (S, 3) float64 array
        Unit normal of the triangle that the sample lies on.
    triangles : (S, 3, 3) float64 array
        Corners of this triangle.
    quads : (S, 4, 3) float64 array
        Corners of a square around the sample in the plane of the triangle, for
        drawing. Its side is `spacing`.
    weights : (S,) float64 array
        1 / S for every sample.
    target_of_sample : (S,) int32 array
        Number of the target of each sample.
    spacing : float
        Square root of the area that one sample stands for on average. Larger
        than `spacing_wanted` if there would have been more than
        `MAX_TARGET_SAMPLES` samples.
    spacing_wanted : float
        The spacing that was asked for.
    """
    points: np.ndarray
    normals: np.ndarray
    triangles: np.ndarray
    quads: np.ndarray
    weights: np.ndarray
    target_of_sample: np.ndarray
    spacing: float
    spacing_wanted: float


def _folded_barycentric(first, second):
    """Turn two random numbers from 0 to 1 into a place in a triangle.

    Returns
    -------
    u, v : arrays
        The place is `a + (b - a) * u + (c - a) * v` in a triangle with corners
        a, b and c. If the numbers are uniformly distributed, the places are
        too.

    Notes
    -----
    The two numbers are a point in a square. The half with first + second > 1 is
    turned over onto the other half, which is a triangle.
    """
    folded = first + second > 1.0
    return np.where(folded, 1.0 - first, first), np.where(folded, 1.0 - second, second)


def _sample_one_target(mesh: trimesh.Trimesh, spacing: float, seed: int):
    """Spread samples over one target.

    The Background above gives the rule for their number. A target that gets no
    sample by this rule gets one at the centroid of its largest triangle.

    Returns
    -------
    points : (S, 3) float64 array
    triangle_index : (S,) int array
        Triangle of each sample.
    """
    rng = np.random.default_rng(seed)
    expected = np.asarray(mesh.area_faces, dtype=np.float64) / (spacing * spacing)
    counts = np.floor(expected).astype(np.int64) + (rng.random(len(expected)) < expected % 1.0)
    owner = np.repeat(np.arange(len(expected)), counts)
    u, v = _folded_barycentric(rng.random(len(owner)), rng.random(len(owner)))
    corners = np.asarray(mesh.triangles, dtype=np.float64)[owner]
    points = corners[:, 0] + (corners[:, 1] - corners[:, 0]) * u[:, None] + (corners[:, 2] - corners[:, 0]) * v[:, None]
    if not len(owner):
        # A small target must not be left out.
        largest = int(np.argmax(mesh.area_faces))
        owner = np.array([largest])
        points = np.asarray(mesh.triangles, dtype=np.float64)[largest].mean(axis=0, keepdims=True)
    return points, owner


def _all_samples(meshes: Sequence[trimesh.Trimesh], spacing: float, seed: int):
    return [_sample_one_target(mesh, spacing, seed) for mesh in meshes]


def _estimated_count(meshes: Sequence[trimesh.Trimesh], spacing: float) -> float:
    """Return about how many samples the targets get, from their areas.

    Each target counts as its area / spacing**2, but at least as 1.
    """
    return sum(max(float(mesh.area) / (spacing * spacing), 1.0) for mesh in meshes)


def _drawing_quads(points: np.ndarray, normals: np.ndarray, spacing: float) -> np.ndarray:
    """Return a square around each point in the plane of its normal."""
    # One side of the square is horizontal. If the normal is within about 26
    # degrees of vertical, this side is at a right angle to the X axis instead.
    reference = np.where(np.abs(normals[:, 2:3]) > 0.9, [[1.0, 0.0, 0.0]], [[0.0, 0.0, 1.0]])
    first = np.cross(reference, normals)
    first /= np.linalg.norm(first, axis=1, keepdims=True)
    second = np.cross(normals, first)
    half = spacing / 2.0
    return np.stack([points + (sx * first + sy * second) * half
                     for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], axis=1)


def target_samples(meshes: Sequence[trimesh.Trimesh], spacing: float, seed: int = 0) -> TargetSamples:
    """Spread samples over the targets, about one for each `spacing**2` of area.

    Parameters
    ----------
    meshes : sequence of trimesh.Trimesh
        One mesh for each target.
    spacing : float
        Wanted spacing in metres.
    seed : int, default 0
        Start of the random numbers. The same seed gives the same samples.

    Returns
    -------
    TargetSamples

    Raises
    ------
    ValueError
        If a mesh has no faces, or if there are more than `MAX_TARGET_SAMPLES`
        targets.

    Notes
    -----
    The number of samples falls with the square of the spacing. If there are too
    many, the spacing is multiplied by `sqrt(count / MAX_TARGET_SAMPLES)`. If
    this is not enough, steps of 5 % follow.
    """
    if len(meshes) > MAX_TARGET_SAMPLES:
        raise ValueError(f"{len(meshes)} targets: more than the {MAX_TARGET_SAMPLES} samples a run takes, "
                         f"and each target needs at least one")
    for index, mesh in enumerate(meshes):
        if not len(mesh.faces):
            raise ValueError(f"target {index} has no faces")
    used = float(spacing)
    estimate = _estimated_count(meshes, used)
    if estimate > MAX_TARGET_SAMPLES:
        # The number is first estimated from the area. The samples of a large
        # target at the wanted spacing could need too much memory.
        used *= math.sqrt(estimate / MAX_TARGET_SAMPLES)
    sampled = _all_samples(meshes, used, seed)
    count = sum(len(points) for points, _ in sampled)
    if count > MAX_TARGET_SAMPLES:
        used *= math.sqrt(count / MAX_TARGET_SAMPLES)
        sampled = _all_samples(meshes, used, seed)
        for _ in range(_MAX_COARSEN_STEPS):
            if sum(len(points) for points, _ in sampled) <= MAX_TARGET_SAMPLES:
                break
            used *= _COARSEN_STEP
            sampled = _all_samples(meshes, used, seed)
        else:
            raise ValueError(f"the targets cannot be sampled within {MAX_TARGET_SAMPLES} samples")

    points = np.concatenate([points for points, _ in sampled])
    triangles = np.concatenate([np.asarray(mesh.triangles, dtype=np.float64)[owner]
                                for mesh, (_, owner) in zip(meshes, sampled)])
    normals = np.concatenate([np.asarray(mesh.face_normals, dtype=np.float64)[owner]
                              for mesh, (_, owner) in zip(meshes, sampled)])
    target_of_sample = np.concatenate([np.full(len(points), index, dtype=np.int32)
                                       for index, (points, _) in enumerate(sampled)])
    total = len(points)
    return TargetSamples(points, normals, triangles, _drawing_quads(points, normals, used),
                         np.full(total, 1.0 / total), target_of_sample, used, float(spacing))


def _lowbias32(x: torch.Tensor) -> torch.Tensor:
    """Return the integer hash lowbias32 of 32-bit numbers in an int64 tensor.

    It turns numbers that follow each other into numbers that look random. Its
    source is given in hash_constants.py.

    Notes
    -----
    The product of two 32-bit numbers can be too large for int64. Its lowest 32
    bits are still correct, and only these are kept.
    """
    x = x ^ (x >> 16)
    x = (x * LOWBIAS32_M1) & _MASK_32
    x = x ^ (x >> 15)
    x = (x * LOWBIAS32_M2) & _MASK_32
    return x ^ (x >> 16)


def _jitter_values(point_ids: torch.Tensor, sample_ids: torch.Tensor):
    """Return two pseudo-random numbers for each pair of test point and sample.

    Parameters
    ----------
    point_ids, sample_ids : int64 tensors
        Numbers in the lists of all test points and of all samples. The results
        are then the same in every part.

    Returns
    -------
    tuple of two float64 tensors
        Values from 0 up to but not including 1.
    """
    first = _lowbias32(((point_ids * _POINT_MULTIPLIER) & _MASK_32) ^ _lowbias32(sample_ids))
    second = _lowbias32(first ^ _SECOND_VALUE_XOR)
    scale = 2.0 ** 32
    return first.double() / scale, second.double() / scale


def target_ray_set(device, points, normals, samples: TargetSamples, sample_range: "tuple[int, int]",
                   point_weights=None) -> SkyPatchRaySet:
    """Make the rays from the test points to a range of the samples.

    A ray is made if the test surface and the target face each other. Its end is
    explained in the Background above.

    Parameters
    ----------
    device : torch.device
    points, normals : (P, 3) arrays
        Test points and their normals. A normal of zero stands for a person, who
        can look in every direction (see `ViewMeasure`).
    samples : TargetSamples
        All samples.
    sample_range : tuple of int
        First sample, and the sample after the last.
    point_weights : (P,) array, optional
        Weight of each test point, as in `ViewMeasure`. Points with weight 0 get
        no rays.

    Returns
    -------
    SkyPatchRaySet
        One ray for each pair of test point and sample that is kept, ordered by
        sample and then by test point. `patch_ids` holds the number of the
        sample of each ray, in the list of all samples. The rays have no
        sub-rays. `lengths` is the distance from each test point to the end of
        its ray. The setting `ray_length` does not limit it.

    Raises
    ------
    ValueError
        If `point_weights` does not have one entry per test point.

    Notes
    -----
    With the direction d of the ray, the normal n_point of the test surface and
    the normal n_sample of the target, the two conditions are:

        dot(n_point, d) > 0  and  dot(n_sample, d) < 0

    The first one does not apply to a person, whose normal is zero.
    """
    low, high = int(sample_range[0]), int(sample_range[1])
    origins_f64 = torch.as_tensor(np.asarray(points, dtype=np.float64), device=device)
    normals_f64 = torch.as_tensor(np.asarray(normals, dtype=np.float64), device=device)
    surface_normals = normals_f64.to(torch.float32)
    point_count = origins_f64.shape[0]
    weights_t = None
    if point_weights is not None:
        weights_t = torch.as_tensor(point_weights, dtype=torch.float32, device=device)
        if weights_t.numel() != point_count:
            raise ValueError(
                f"target_ray_set: point_weights length {weights_t.numel()} does not match points ({point_count})")

    chunk = max(1, _MAX_PAIRS_PER_CHUNK // max(1, point_count))
    parts = [_chunk_rays(origins_f64, normals_f64, weights_t, samples, start, min(start + chunk, high))
             for start in range(low, high, chunk)]
    if parts:
        sample_index, point_index, directions, lengths = (torch.cat(field) for field in zip(*parts))
    else:
        empty = torch.zeros(0, dtype=torch.int64, device=device)
        sample_index = point_index = empty
        directions = torch.zeros((0, 3), dtype=torch.float32, device=device)
        lengths = torch.zeros(0, dtype=torch.float32, device=device)

    return SkyPatchRaySet(
        origins=origins_f64[point_index].to(torch.float32),
        directions=directions,
        patch_ids=sample_index,
        point_ids=point_index.to(torch.int32),
        surface_normals=surface_normals,
        point_weights=weights_t,
        patch_weights=torch.as_tensor(samples.weights, dtype=torch.float32, device=device),
        sub_rays=None,
        incidence=False,
        lengths=lengths,
    )


def _chunk_rays(origins_f64, normals_f64, weights_t, samples: TargetSamples, low: int, high: int):
    """Make the rays to the samples from `low` up to but not including `high`.

    Returns
    -------
    sample_index : (R,) int64 tensor
        Number of the sample in the list of all samples.
    point_index : (R,) int64 tensor
    directions : (R, 3) float32 tensor
    lengths : (R,) float32 tensor
    """
    device = origins_f64.device
    point_ids = torch.arange(origins_f64.shape[0], dtype=torch.int64, device=device)
    sample_ids = torch.arange(low, high, dtype=torch.int64, device=device)
    centres = torch.as_tensor(samples.points[low:high], device=device)
    sample_normals = torch.as_tensor(samples.normals[low:high], device=device)
    corners = torch.as_tensor(samples.triangles[low:high], device=device)

    # All pairs are calculated, with the samples as rows and the test points as
    # columns. Each ray aims at a random place in the triangle of its sample. If
    # this place is more than half the spacing from the sample, a nearer one is
    # used. It lies on the line from the sample to that place, half the spacing
    # from the sample.
    first, second = _jitter_values(point_ids[None, :], sample_ids[:, None])
    folded = first + second > 1.0
    u, v = torch.where(folded, 1.0 - first, first), torch.where(folded, 1.0 - second, second)
    a, b, c = corners[:, 0][:, None], corners[:, 1][:, None], corners[:, 2][:, None]
    jittered = a + (b - a) * u[..., None] + (c - a) * v[..., None]
    toward = jittered - centres[:, None]
    away = toward.norm(dim=-1).clamp_min(1e-300)
    reach = torch.clamp((samples.spacing / 2.0) / away, max=1.0)
    ends = centres[:, None] + toward * reach[..., None] + sample_normals[:, None] * TARGET_END_OFFSET_M
    vectors = ends - origins_f64[None, :]
    distances = vectors.norm(dim=-1)
    unit = vectors / distances.clamp_min(1e-300)[..., None]

    # A normal of zero stands for a person, who can look in every direction.
    keep = ((unit * normals_f64[None, :]).sum(dim=-1) > 0.0) | (normals_f64 == 0.0).all(dim=-1)[None, :]
    keep &= ((unit * sample_normals[:, None]).sum(dim=-1) < 0.0)
    keep &= distances > 0.0
    if weights_t is not None:
        keep &= (weights_t > 0.0)[None, :]
    sample_index, point_index = torch.nonzero(keep, as_tuple=True)
    return (sample_index + low, point_index, unit[sample_index, point_index].to(torch.float32),
            distances[sample_index, point_index].to(torch.float32))


def target_parts(target_of_sample: np.ndarray, num_points: int, max_rays: int) -> "list[tuple[int, int]]":
    """Divide the samples into parts that fit in memory.

    Parameters
    ----------
    target_of_sample : (S,) array
        Target of each sample. The samples must be ordered by target.
    num_points : int
        Number of test points.
    max_rays : int
        Most rays per part, with one ray for each test point and sample. A part
        has at least one sample, even if that gives more.

    Returns
    -------
    list of tuple of int
        First sample of each part, and the sample after its last. No part
        contains samples of two targets, because `ViewMeasure` adds up the view
        by target.
    """
    target_of_sample = np.asarray(target_of_sample)
    per_part = max(1, int(max_rays) // max(1, int(num_points)))
    bounds = [0, *(np.flatnonzero(np.diff(target_of_sample)) + 1).tolist(), len(target_of_sample)]
    return [(start, min(start + per_part, end))
            for begin, end in zip(bounds[:-1], bounds[1:])
            for start in range(begin, end, per_part)]
