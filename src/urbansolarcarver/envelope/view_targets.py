"""
UrbanSolarCarver View Targets Module

Spreads samples over the target surfaces of a Views criterion and builds the
sight lines from the test points to them. A target is a mesh the user wants
to keep in view; the measure is the share of its surface still seen, so each
sample stands for an equal share of the target set and a sight line to it is
traced for its length only (``SkyPatchRaySet.lengths``). Samples are numpy,
rays are torch.

The samples follow the counting rule of ``solar_check.sample_triangles``: a
triangle gets the whole part of ``area / spacing**2`` and one more sample
with the chance of the rest, uniform in the triangle, from a generator
seeded with the seed given. A target that gets none gets one at the centroid
of its largest triangle. When the wanted spacing would give more than
``MAX_TARGET_SAMPLES`` samples, the spacing is coarsened until it does not.
The count is estimated from the area before any sample is built, so a large
target at a fine spacing is coarsened first and the memory taken stays near
that of ``MAX_TARGET_SAMPLES`` samples, whatever the size of the targets.

A ray does not end at the sample but at a point near it on the same
triangle, taken from two hash values of the test point's index and the
sample's index (the torch port of ``warp_kernels._lowbias32``), so the sight
lines of neighbouring points do not all meet in one spot, and a ray built
again, in any part, ends at the same place. The end is moved
``TARGET_END_OFFSET_M`` off the target, along its normal, so the ray does
not strike the face it is meant to see.

Core Functions
--------------
1. target_samples(meshes, spacing, seed) → TargetSamples
2. target_ray_set(device, points, normals, samples, sample_range, point_weights) → SkyPatchRaySet
3. target_parts(target_of_sample, num_points, max_rays) → list of (start, end)
"""

from __future__ import annotations

import math
from typing import NamedTuple, Sequence

import numpy as np
import torch
import trimesh

from ..hash_constants import LOWBIAS32_M1, LOWBIAS32_M2
from .carving import SkyPatchRaySet

# The most samples over all the targets of a run; a finer spacing is coarsened.
MAX_TARGET_SAMPLES = 20_000
# How far a ray's end is moved off the target along the sample's normal, in metres.
TARGET_END_OFFSET_M = 0.01

# The most (sample, point) pairs whose float64 working set is alive at once when rays are built (about 200 bytes a pair).
_MAX_PAIRS_PER_CHUNK = 2_000_000
# The most 1.05 steps the coarsening takes before it gives up (a step count past any real case).
_MAX_COARSEN_STEPS = 500

# The multiplier by which a spacing is coarsened once the first, proportional step still leaves too many samples.
_COARSEN_STEP = 1.05

# Mixed into the hash: the first with the number of the test point, the second
# to make a second value from the first.
_POINT_MULTIPLIER = 0x9E3779B9
_SECOND_VALUE_XOR = 0x85EBCA6B
# Keeps the low 32 bits of a number.
_MASK_32 = 0xFFFFFFFF


class TargetSamples(NamedTuple):
    """The samples spread over the targets, ordered by target (S samples)."""
    points: np.ndarray             # (S, 3) float64 sample positions
    normals: np.ndarray            # (S, 3) float64 unit normal of the sample's triangle
    triangles: np.ndarray          # (S, 3, 3) float64 corners of the sample's triangle
    quads: np.ndarray              # (S, 4, 3) float64 square patch of side spacing in the triangle's plane, for drawing
    weights: np.ndarray            # (S,) float64, each 1 / S
    target_of_sample: np.ndarray   # (S,) int32 index of the sample's target
    spacing: float                 # the spacing used, coarser than spacing_wanted when the limit was reached
    spacing_wanted: float          # the spacing asked for


def _folded_barycentric(first, second):
    """Uniform barycentric coordinates ``(u, v)`` from two values in [0, 1): the upper half of the square folded onto the lower."""
    folded = first + second > 1.0
    return np.where(folded, 1.0 - first, first), np.where(folded, 1.0 - second, second)


def _sample_one_target(mesh: trimesh.Trimesh, spacing: float, seed: int):
    """``(points, triangle_index)`` of the samples of one target at *spacing*, by the counting rule of the module docstring."""
    rng = np.random.default_rng(seed)
    expected = np.asarray(mesh.area_faces, dtype=np.float64) / (spacing * spacing)
    counts = np.floor(expected).astype(np.int64) + (rng.random(len(expected)) < expected % 1.0)
    owner = np.repeat(np.arange(len(expected)), counts)
    u, v = _folded_barycentric(rng.random(len(owner)), rng.random(len(owner)))
    corners = np.asarray(mesh.triangles, dtype=np.float64)[owner]
    points = corners[:, 0] + (corners[:, 1] - corners[:, 0]) * u[:, None] + (corners[:, 2] - corners[:, 0]) * v[:, None]
    if not len(owner):
        # A target too small for any sample gets one at the centroid of its largest triangle.
        largest = int(np.argmax(mesh.area_faces))
        owner = np.array([largest])
        points = np.asarray(mesh.triangles, dtype=np.float64)[largest].mean(axis=0, keepdims=True)
    return points, owner


def _all_samples(meshes: Sequence[trimesh.Trimesh], spacing: float, seed: int):
    return [_sample_one_target(mesh, spacing, seed) for mesh in meshes]


def _estimated_count(meshes: Sequence[trimesh.Trimesh], spacing: float) -> float:
    """About how many samples *meshes* get at *spacing*, from their areas: ``area / spacing**2`` for each target, at least 1.

    It does not exceed the mean count of the counting rule, as each target gets at least one sample.
    """
    return sum(max(float(mesh.area) / (spacing * spacing), 1.0) for mesh in meshes)


def _drawing_quads(points: np.ndarray, normals: np.ndarray, spacing: float) -> np.ndarray:
    """The square patch of side *spacing* in each normal's plane, centred on its point (the rule of ``sample_triangles``)."""
    # An axis in the plane: across the normal from up, or from x for a face that faces up or down.
    reference = np.where(np.abs(normals[:, 2:3]) > 0.9, [[1.0, 0.0, 0.0]], [[0.0, 0.0, 1.0]])
    first = np.cross(reference, normals)
    first /= np.linalg.norm(first, axis=1, keepdims=True)
    second = np.cross(normals, first)
    half = spacing / 2.0
    return np.stack([points + (sx * first + sy * second) * half
                     for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], axis=1)


def target_samples(meshes: Sequence[trimesh.Trimesh], spacing: float, seed: int = 0) -> TargetSamples:
    """Samples spread over *meshes* (one per target), about one per ``spacing**2`` of area, ordered by target.

    When the count estimated from the areas (``_estimated_count``) is over ``MAX_TARGET_SAMPLES``, the spacing is scaled
    by ``sqrt(estimate / MAX_TARGET_SAMPLES)`` before any sample is built.  When the samples still number more than the
    limit, the spacing is scaled by ``sqrt(count / MAX_TARGET_SAMPLES)``, then by 1.05 until the count is at or below the
    limit (the fallback sample of a target that gets none counts).  The spacing used is in ``spacing``, the one asked for
    in ``spacing_wanted``.

    Raises
    ------
    ValueError
        When a mesh has no faces.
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
        # Coarsened before sampling: the samples at the wanted spacing could take memory without bound on a large target.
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
    """The lowbias32 integer hash of an int64 tensor holding 32-bit values (as ``warp_kernels._lowbias32``).

    A product of two 32-bit values may wrap around int64, which leaves its low 32 bits right, and only those are kept.
    """
    x = x ^ (x >> 16)
    x = (x * LOWBIAS32_M1) & _MASK_32
    x = x ^ (x >> 15)
    x = (x * LOWBIAS32_M2) & _MASK_32
    return x ^ (x >> 16)


def _jitter_values(point_ids: torch.Tensor, sample_ids: torch.Tensor):
    """Two values in [0, 1) for each (point id, sample id) pair, from the point's index into the whole point array and the
    sample's index into the whole sample list, so a pair gets the same values in whatever part it is built."""
    first = _lowbias32(((point_ids * _POINT_MULTIPLIER) & _MASK_32) ^ _lowbias32(sample_ids))
    second = _lowbias32(first ^ _SECOND_VALUE_XOR)
    scale = 2.0 ** 32
    return first.double() / scale, second.double() / scale


def target_ray_set(device, points, normals, samples: TargetSamples, sample_range: "tuple[int, int]",
                   point_weights=None) -> SkyPatchRaySet:
    """The rays from each test point to each sample of ``sample_range[0]`` to ``sample_range[1] - 1``, on *device*.

    A ray goes to the jittered end of its sample (see the module docstring) and is kept when the point's surface faces it
    (``dot(n_point, d) > 0``, or its normal is zero: a standing person) and the sample's face faces the point (``dot(n_sample, -d) > 0``), *d* being the direction to
    the end.  Rays of points whose *point_weights* (edge_taper) entry is 0 are dropped.  Rays are ordered by sample, then
    by point.  ``patch_ids`` index the whole sample list, ``patch_weights`` are those of all the samples, ``lengths`` the
    distance from the point to the end (not capped by the ``ray_length`` setting), and there are no sub-rays.

    Raises
    ------
    ValueError
        If *point_weights* does not have one entry per test point.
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
    """The rays kept from the samples ``low`` to ``high - 1``, in float64 inside and float32 out, sample-major:
    ``(sample index into the whole list, point index, directions, lengths)``."""
    device = origins_f64.device
    point_ids = torch.arange(origins_f64.shape[0], dtype=torch.int64, device=device)
    sample_ids = torch.arange(low, high, dtype=torch.int64, device=device)
    centres = torch.as_tensor(samples.points[low:high], device=device)
    sample_normals = torch.as_tensor(samples.normals[low:high], device=device)
    corners = torch.as_tensor(samples.triangles[low:high], device=device)

    # Every (sample, point) pair, sample-major: the end of its ray, the direction to it and the distance.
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

    # A zero normal is a person standing at the point, who looks every way.
    keep = ((unit * normals_f64[None, :]).sum(dim=-1) > 0.0) | (normals_f64 == 0.0).all(dim=-1)[None, :]
    keep &= ((unit * sample_normals[:, None]).sum(dim=-1) < 0.0)
    keep &= distances > 0.0
    if weights_t is not None:
        keep &= (weights_t > 0.0)[None, :]
    sample_index, point_index = torch.nonzero(keep, as_tuple=True)
    return (sample_index + low, point_index, unit[sample_index, point_index].to(torch.float32),
            distances[sample_index, point_index].to(torch.float32))


def target_parts(target_of_sample: np.ndarray, num_points: int, max_rays: int) -> "list[tuple[int, int]]":
    """Sample ranges ``(start, end)`` of at most ``max(1, max_rays // num_points)`` samples each, none spanning two targets."""
    target_of_sample = np.asarray(target_of_sample)
    per_part = max(1, int(max_rays) // max(1, int(num_points)))
    bounds = [0, *(np.flatnonzero(np.diff(target_of_sample)) + 1).tolist(), len(target_of_sample)]
    return [(start, min(start + per_part, end))
            for begin, end in zip(bounds[:-1], bounds[1:])
            for start in range(begin, end, per_part)]
