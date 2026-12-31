"""A length per ray: the four DDA wrappers and the mesh test stop each ray at its own length when given one.

The scene is a 16^3 grid of 1 m voxels from the origin. Rays 0 to 3 run along +x from x = 0.5; rays 4 and 5 are
oblique, so the walks step along every axis. The shared length RAY_LENGTH ends the rays inside the grid, so lengths
equal to it must cut the walks exactly where the shared length does.
"""
import pytest
import torch

from _geometry import box_between
from urbansolarcarver.rays.context_geometry import build_blocking_mesh
from urbansolarcarver.rays.ray_tracing import (
    SkySubRays, follow_mass_behind_skin_dda, mesh_blocks_rays, trace_and_score_dda, trace_min_bin_dda,
    trace_point_access_dda,
)

RES = 16
SCALE = 16.0  # 1 m voxels
CORNER = (0.0, 0.0, 0.0)
RAY_LENGTH = 10.0
# A ray from x = 0.5 of this length ends at x = 4.9, inside voxel 4. (At 4.5 it would end on the face of voxel 5,
# and a walk enters a voxel whose face lies exactly at its end, with a shared length as with its own.)
SHORT = 4.4
BIN_COUNT = 3

DEVICES = [
    "cpu",
    pytest.param("cuda", marks=pytest.mark.skipif(not torch.cuda.is_available(), reason="no CUDA device")),
]


def _rays(device):
    """Origins, unit directions, patch ids and point ids of the six rays (one point and one patch per ray)."""
    origins = torch.tensor([(0.5, 8.5, 8.5), (0.5, 3.5, 2.5), (0.5, 12.5, 6.5), (0.5, 5.5, 13.5),
                            (0.5, 2.5, 3.5), (1.5, 14.5, 4.5)], dtype=torch.float32, device=device)
    directions = torch.tensor([(1.0, 0.0, 0.0)] * 4 + [(1.0, 0.6, 0.3), (1.0, -0.5, 0.8)],
                              dtype=torch.float32, device=device)
    directions = directions / directions.norm(dim=1, keepdim=True)
    ids = torch.arange(6, dtype=torch.int32, device=device)
    return origins, directions, ids, ids


def _patch_weights(device):
    return torch.tensor([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], dtype=torch.float32, device=device)


def _normals(device, normal):
    return torch.tensor([normal] * 6, dtype=torch.float32, device=device)


def _random_occupancy(device, seed=0):
    generator = torch.Generator().manual_seed(seed)
    return (torch.rand(RES ** 3, generator=generator) < 0.2).to(torch.uint8).to(device)


def _voxel(x, y, z):
    return x * RES * RES + y * RES + z


def _row(volume, y, z):
    """The values of the voxels (x, y, z) for x = 0 to 15, on the host."""
    return volume.reshape(RES, RES, RES)[:, y, z].cpu()


def _sync(device):
    if device == "cuda":
        torch.cuda.synchronize()


def _lengths(device, *first, rest=RAY_LENGTH):
    """Per-ray lengths: *first* for the first rays, *rest* for the others."""
    values = list(first) + [rest] * (6 - len(first))
    return torch.tensor(values, dtype=torch.float32, device=device)


# --- One call of each wrapper -----------------------------------------------------------------------------------

def _score(device, occupancy=None, normal=None, **kwargs):
    """Scores and maxima of the six rays (the wrapper with max_values)."""
    origins, directions, patch_ids, point_ids = _rays(device)
    scores = torch.zeros(RES ** 3, dtype=torch.float32, device=device)
    max_values = torch.zeros(RES ** 3, dtype=torch.float32, device=device)
    point_values = torch.tensor([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], device=device)
    trace_and_score_dda(
        CORNER, SCALE, RES, origins, directions, patch_ids, _patch_weights(device), scores, RAY_LENGTH,
        point_ids=point_ids, point_weights=torch.tensor([1.0, 0.5, 0.25, 1.0, 0.75, 1.0], device=device),
        surface_normals=None if normal is None else _normals(device, normal), occupancy=occupancy,
        max_values=max_values, point_values=point_values, **kwargs)
    _sync(device)
    return scores, max_values


def _access(device, occupancy, normal=None, **kwargs):
    """The accessible then blocked weight of each of the six points."""
    origins, directions, patch_ids, point_ids = _rays(device)
    access = torch.zeros(12, dtype=torch.float64, device=device)
    trace_point_access_dda(
        CORNER, SCALE, RES, origins, directions, patch_ids, _patch_weights(device), access, RAY_LENGTH,
        occupancy, point_ids, surface_normals=None if normal is None else _normals(device, normal), **kwargs)
    _sync(device)
    return access


def _min_bin(device, bins, normal=None, **kwargs):
    """The histogram by smallest bin, then the accessible weight of each point."""
    origins, directions, patch_ids, point_ids = _rays(device)
    out = torch.zeros(BIN_COUNT + 1 + 6, dtype=torch.float64, device=device)
    trace_min_bin_dda(
        CORNER, SCALE, RES, origins, directions, patch_ids, _patch_weights(device), out, RAY_LENGTH,
        bins, BIN_COUNT, point_ids, surface_normals=None if normal is None else _normals(device, normal), **kwargs)
    _sync(device)
    return out


def _skin(device, occupancy, values, **kwargs):
    """The skin pass of the six rays, from test surfaces facing +y (the rays along +x run in their planes)."""
    origins, directions, _, point_ids = _rays(device)
    return follow_mass_behind_skin_dda(
        CORNER, SCALE, RES, origins, directions, point_ids, _normals(device, (0.0, 1.0, 0.0)), occupancy, values,
        RAY_LENGTH, **kwargs)


def _mesh(device, **kwargs):
    """Which of the six rays a slab filling x = 8 to 9 blocks."""
    origins, directions, _, point_ids = _rays(device)
    blocking = build_blocking_mesh([box_between((8.0, -20.0, -20.0), (9.0, 40.0, 40.0))], torch.device(device))
    return mesh_blocks_rays(blocking, origins, directions, point_ids, _normals(device, (1.0, 0.0, 0.0)),
                            RAY_LENGTH, **kwargs).cpu()


def _random_bins(device):
    generator = torch.Generator().manual_seed(1)
    return torch.randint(0, BIN_COUNT + 1, (RES ** 3,), generator=generator, dtype=torch.int32).to(device)


def _random_values(device):
    generator = torch.Generator().manual_seed(2)
    return torch.rand(RES ** 3, generator=generator).to(device)


_FULL_SCENE = {
    "score": lambda device, **kw: _score(device, occupancy=_random_occupancy(device), normal=(1.0, 0.0, 0.0), **kw),
    "access": lambda device, **kw: _access(device, _random_occupancy(device), normal=(1.0, 0.0, 0.0), **kw),
    "min_bin": lambda device, **kw: _min_bin(device, _random_bins(device), normal=(1.0, 0.0, 0.0), **kw),
    "skin": lambda device, **kw: _skin(device, _random_occupancy(device), _random_values(device), **kw),
    "mesh": lambda device, **kw: _mesh(device, **kw),
}


# --- Tests ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("device", DEVICES)
@pytest.mark.parametrize("wrapper", sorted(_FULL_SCENE))
def test_lengths_equal_to_max_t_change_nothing(device, wrapper):
    without = _FULL_SCENE[wrapper](device)
    with_lengths = _FULL_SCENE[wrapper](device, ray_lengths=_lengths(device))
    without = without if isinstance(without, tuple) else (without,)
    with_lengths = with_lengths if isinstance(with_lengths, tuple) else (with_lengths,)
    for a, b in zip(without, with_lengths):
        assert a.any()  # the scene gives the wrapper something to compute
        assert torch.equal(a, b)


@pytest.mark.parametrize("device", DEVICES)
def test_a_short_ray_stops_before_a_voxel(device):
    lengths = _lengths(device, SHORT)

    # Scores and maxima: ray 0 reaches voxels x = 0..4; ray 1, of the shared length, x = 0..10.
    scores, max_values = _score(device, ray_lengths=lengths)
    for volume in (scores, max_values):
        assert (_row(volume, 8, 8)[:5] > 0).all() and (_row(volume, 8, 8)[5:] == 0).all()
        assert (_row(volume, 3, 2)[:11] > 0).all() and (_row(volume, 3, 2)[11:] == 0).all()

    # Access: an occupied voxel at x = 8 on the rows of rays 0 and 1 blocks only ray 1.
    occupancy = torch.zeros(RES ** 3, dtype=torch.uint8, device=device)
    occupancy[_voxel(8, 8, 8)] = 1
    occupancy[_voxel(8, 3, 2)] = 1
    access = _access(device, occupancy, ray_lengths=lengths).cpu()
    assert access[0] == 1.0 and access[6 + 0] == 0.0  # ray 0 open
    assert access[1] == 0.0 and access[6 + 1] == 2.0  # ray 1 blocked
    blocked = _access(device, occupancy).cpu()
    assert blocked[6 + 0] == 1.0  # without its length, ray 0 is blocked

    # Min bin: bin 0 at x = 8 on the same rows; ray 0 counts as open, ray 1 in bin 0.
    bins = torch.full((RES ** 3,), BIN_COUNT, dtype=torch.int32, device=device)
    bins[_voxel(8, 8, 8)] = 0
    bins[_voxel(8, 3, 2)] = 0
    out = _min_bin(device, bins, ray_lengths=lengths).cpu()
    assert out[0] == 2.0  # ray 1 alone
    assert out[BIN_COUNT] == 1.0 + 3.0 + 4.0 + 5.0 + 6.0
    assert out[BIN_COUNT + 1 + 0] == 1.0  # point 0 open

    # Skin: on full mass, the skin row of ray 0 takes the values behind it (y = 7) only up to its length.
    values = torch.zeros(RES ** 3, dtype=torch.float32, device=device)
    for x in range(RES):
        values[_voxel(x, 7, 8)] = 7.0
        values[_voxel(x, 2, 2)] = 5.0
    full = torch.ones(RES ** 3, dtype=torch.uint8, device=device)
    raised = _skin(device, full, values, ray_lengths=lengths)
    assert (_row(raised, 8, 8)[:5] == 7.0).all() and (_row(raised, 8, 8)[5:] == 0.0).all()
    assert (_row(raised, 3, 2)[:11] == 5.0).all() and (_row(raised, 3, 2)[11:] == 0.0).all()

    # Mesh: the slab at x = 8 does not block a ray of length 4.4 and blocks one of 12.
    assert _mesh(device, ray_lengths=_lengths(device, SHORT, rest=12.0)).tolist() == [False] + [True] * 5
    assert _mesh(device, ray_lengths=_lengths(device, 12.0, rest=SHORT)).tolist() == [True] + [False] * 5


@pytest.mark.parametrize("device", DEVICES)
def test_a_ray_ending_on_a_voxel_face_enters_it_as_with_the_shared_length(device):
    """At 4.5 m from x = 0.5 a ray ends on the face of voxel 5: its own length enters it as max_t = 4.5 does."""
    origins, directions, patch_ids, point_ids = _rays(device)

    def _scores(ray_length, ray_lengths=None):
        scores = torch.zeros(RES ** 3, dtype=torch.float32, device=device)
        trace_and_score_dda(
            CORNER, SCALE, RES, origins[:1], directions[:1], patch_ids[:1], _patch_weights(device), scores,
            ray_length, point_ids=point_ids[:1], point_weights=torch.ones(6, device=device),
            max_values=torch.zeros_like(scores),
            point_values=torch.ones(6, device=device), ray_lengths=ray_lengths)
        _sync(device)
        return scores

    shared = _scores(4.5)
    own = _scores(RAY_LENGTH, ray_lengths=torch.tensor([4.5], device=device))
    assert torch.equal(shared, own)
    assert (_row(own, 8, 8)[:6] > 0).all() and (_row(own, 8, 8)[6:] == 0).all()


def _sub_rays():
    return SkySubRays(side=2, patch_cells=torch.zeros((6, 4), dtype=torch.float32))


_CPU_SCENE_WITH_NORMALS = {
    "score": lambda **kw: _score("cpu", normal=(1.0, 0.0, 0.0), **kw),
    "access": lambda **kw: _access("cpu", _random_occupancy("cpu"), normal=(1.0, 0.0, 0.0), **kw),
    "min_bin": lambda **kw: _min_bin("cpu", _random_bins("cpu"), normal=(1.0, 0.0, 0.0), **kw),
    "skin": lambda **kw: _skin("cpu", _random_occupancy("cpu"), _random_values("cpu"),
                               patch_ids=torch.arange(6, dtype=torch.int32), **kw),
}


@pytest.mark.parametrize("wrapper", sorted(_CPU_SCENE_WITH_NORMALS))
def test_ray_lengths_refused_with_sub_rays(wrapper):
    with pytest.raises(ValueError, match="ray_lengths"):
        _CPU_SCENE_WITH_NORMALS[wrapper](ray_lengths=_lengths("cpu"), sub_rays=_sub_rays())


@pytest.mark.parametrize("wrapper", sorted(_CPU_SCENE_WITH_NORMALS) + ["mesh"])
def test_ray_lengths_refused_with_wrong_count(wrapper):
    call = _mesh if wrapper == "mesh" else (lambda device, **kw: _CPU_SCENE_WITH_NORMALS[wrapper](**kw))
    with pytest.raises(ValueError, match="ray_lengths"):
        call("cpu", ray_lengths=torch.full((5,), RAY_LENGTH))


def test_score_ray_lengths_need_max_values():
    """Only the scoring kernel with maxima reads lengths, so the other scoring calls refuse them."""
    origins, directions, patch_ids, point_ids = _rays("cpu")
    with pytest.raises(ValueError, match="ray_lengths"):
        trace_and_score_dda(
            CORNER, SCALE, RES, origins, directions, patch_ids, _patch_weights("cpu"),
            torch.zeros(RES ** 3, dtype=torch.float32), RAY_LENGTH, ray_lengths=_lengths("cpu"))
