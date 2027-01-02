"""Check the effect of context and terrain on the carving.

The context is the buildings and trees around the plot. Run this script after a
change in the way they block rays or limit the maximum volume. It carves small
artificial scenes and compares the results with separate calculations. It is not
part of the test suite and takes a few minutes, on the processor.

    python benchmarks/context_sanity.py [--out <folder>] [--cases <names>]

The results are written to results.json and summary.md in the folder, by default
runs/context_sanity. The exit code is 1 if a check fails.

Notes
-----
The scenes are courtyard, rows and lshape of tests/typologies.py. Their test
surfaces are the facades of four neighbours and the lowest 6 m of the facades on
the plot itself. Each scene is carved for daylight with three sets of context:

neighbours
    Four buildings of 12 m behind the facades of the neighbours.
tall south
    The same, with the south building 30 % taller.
full
    The neighbours, a chimney in the plot, a tree crown above the maximum
    volume, and sloping terrain that rises above the ground in the east.

Three results are compared with a reference:

occupancy
    The voxels that are left of the maximum volume. The reference is calculated
    with trimesh, a Python library for meshes. A column is removed if the middle
    of one of its voxels is inside a body of the context, at any height. Voxels
    with their middle below the terrain are removed too.
rays dropped
    The number of rays that the context blocks. The reference uses trimesh.
scores
    The reference is the calculation in tests/oracle.py. It gets only the rays
    that the engine keeps, so it does not check the blocked rays again. Only
    scores that are too low fail. The reference misses voxels that a ray clips
    at a corner, so higher scores are expected and only printed.

The references use the same rays as the engine (see `sky_rays`). The occupancy
is compared only for the full set. The rays and the scores are compared for the
neighbours and the full set.

The script also checks what must be true of every result:

- With context, no score is higher than without it. At the same cutoff, the
  carving then removes no further voxel, apart from the columns that the context
  itself removes. Voxels next to columns that the context removed are an
  exception. A thin strip of the maximum volume can be left there, in front of a
  facade of the plot. It blocks the test points of that facade, so its scores
  rise.
- If the south building is taller, it blocks more rays and the carving keeps
  more voxels. Most of the additional ones are in the southern half of the plot.
  For the sun on 21 December, nearly all of them are there. Under an overcast
  sky, low rays from the south also cross the whole plot to the facades in the
  north.
- Context that blocks no ray changes nothing.
- A large roof 150 m above the ground blocks exactly the rays that reach it
  within their length of 200 m.
"""
import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import torch
import trimesh
from scipy import ndimage as ndi

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

import cases  # noqa: E402
import oracle  # noqa: E402
from typologies import SceneSpec, build, footprint, neighbour_masses  # noqa: E402
from urbansolarcarver.geometry.io import _export_ply_double  # noqa: E402
from urbansolarcarver.sun_and_sky.sky_patches import fetch_tregenza_patch_directions  # noqa: E402

EPW = str(REPO / "examples" / "weather" / "USA_CO_Golden-NREL.724666_TMY3.epw")
# Length of the rays in metres, as in `cases.config`.
RAY_LENGTH = 200.0
# Height of the taller south building, as a multiple of the others.
SOUTH_FACTOR = 1.3
# Carving rule of the daylight runs without a cutoff. The other daylight runs
# take the cutoff that the first run found. Sun hours are carved with cutoff 0.
KEEPING = dict(threshold="performance_kept", performance_kept=0.9, performance_readout=True)


def box(lo, hi):
    """Return a box from its lowest and its highest corner."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    mesh = trimesh.creation.box(extents=hi - lo)
    mesh.apply_translation((lo + hi) / 2)
    return mesh


def patch(x0, x1, y0, y1, z_of):
    """Return a rectangle in plan as a surface.

    `z_of` returns the height of a corner from its x and y.
    """
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return trimesh.Trimesh([(x, y, z_of(x, y)) for x, y in corners], [[0, 1, 2], [0, 2, 3]], process=False)


def combined(*meshes):
    """Return meshes joined to one. None is ignored."""
    return trimesh.util.concatenate([mesh for mesh in meshes if mesh is not None])


class Scene:
    """One of the scenes with its sets of context.

    Attributes
    ----------
    scene : typologies.Scene
        Maximum volume and test surfaces.
    chimney, crown, terrain : trimesh.Trimesh
        Chimney through the whole height of the maximum volume, tree crown above
        the maximum volume, and sloping ground.
    neighbours, tall_south : trimesh.Trimesh
        The four neighbours, as they are and with a taller south building.
    """

    def __init__(self, typology):
        self.typology = typology
        self.spec = SceneSpec(typology=typology, seed=0)
        self.scene = build(self.spec)
        fp = footprint(self.spec)
        px, py = np.asarray(fp.representative_point().coords[0])
        self.chimney = box((px - 1.7, py - 1.3, 0), (px + 1.9, py + 2.1, 30))
        from shapely.geometry import box as plan_box
        for dx, dy in ((8, 0), (-8, 0), (0, 8), (0, -8), (6, 6), (-6, -6), (4, 0)):
            if fp.contains(plan_box(px + dx - 1.7, py + dy - 2.3, px + dx + 1.7, py + dy + 2.3)):
                break
        h = self.spec.max_h
        self.crown = box((px + dx - 1.7, py + dy - 2.3, h + 1.1), (px + dx + 1.7, py + dy + 2.3, h + 4.3))
        plot = self.spec.plot + 2
        # At most 0.7 m above the ground at the east side. This is below the
        # centres of the lowest voxels, so no voxel is removed. Test points at
        # the foot of the facades are covered and lose some or all of their
        # rays.
        self.terrain = patch(-plot, plot, -plot, plot, lambda x, y: 0.1 * x - 1.5)
        # In the order north, south, east, west.
        masses = neighbour_masses(self.spec)
        south = masses[1].copy()
        v = south.vertices.copy()
        v[v[:, 2] > self.spec.neigh_h - 1e-6, 2] = SOUTH_FACTOR * self.spec.neigh_h
        south.vertices = v
        self.neighbours = self.scene.context
        self.tall_south = combined(masses[0], south, masses[2], masses[3])

    def run(self, root, name, mode, context=None, terrain=None, **over):
        """Carve the scene and return the result.

        Parameters
        ----------
        root : Path
            Folder for the results of all scenes.
        name : str
            Name of the run, used for its folder.
        mode : str
            Carving mode.
        context, terrain : trimesh.Trimesh, optional
            What blocks rays besides the maximum volume.
        **over
            Settings that replace those of `cases.config`.
        """
        folder = root / self.typology / name
        for key, mesh in (("context_path", context), ("terrain_path", terrain)):
            if mesh is not None:
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"{key[:-5]}.ply"
                _export_ply_double(mesh, str(path))
                over[key] = str(path)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return cases.run(self.scene, folder, EPW, mode, **over)


def first_hits(mesh, origins, normals, dirs, ray_length=RAY_LENGTH):
    """Return the distance along each ray to the first hit on a mesh.

    It is infinite if the ray hits nothing within `ray_length`. As in the
    engine, a ray starts 1 cm in front of its surface, and hits within 1 mm are
    ignored.
    """
    starts = origins + 0.01 * normals
    locations, ray_index, _ = mesh.ray.intersects_location(starts, dirs, multiple_hits=True)
    first = np.full(len(origins), np.inf)
    if len(ray_index):
        dist = np.einsum("ij,ij->i", locations - starts[ray_index], dirs[ray_index])
        ok = (dist >= 1e-3) & (dist <= ray_length)
        np.minimum.at(first, ray_index[ok], dist[ok])
    return first


def sky_rays(run):
    """Return the rays to the sky of a run, before the context blocks any.

    The engine divides each sky patch and sends several rays to it, 4 by
    default. Rays behind the test surface are left out.

    Returns
    -------
    origins, normals, directions : (R, 3) arrays
        Test point, normal of its surface and unit vector of each ray.
    weights : (R,) array
        Share of the patch weight.
    """
    dirs = fetch_tregenza_patch_directions(torch.device("cpu")).numpy().astype(float)
    patch_weights = np.load(run.pre / "patch_weights.npy").astype(float)
    o, n, d, w = oracle.sky_rays(run, dirs, patch_weights)
    return o, n, d / np.linalg.norm(d, axis=1, keepdims=True), w


def reference_scores(run, keep):
    """Return the reference scores of a run.

    `keep` is True for the rays that the context does not block.
    """
    o, n, d, w = sky_rays(run)
    scores, own = oracle.march(run, o[keep], n[keep], d[keep], weights=w[keep], ray_length=RAY_LENGTH)
    area = float(json.loads((run.pre / "manifest.json").read_text())["grid_step"]) ** 2
    return oracle.follow_own_skin(scores, own) * area


def cutoff(run):
    """Return the cutoff with which a run carved."""
    return json.loads((run.thr / "diagnostics" / "diagnostic.json").read_text())["threshold_value"]


def context_report(run):
    """Return what a run reports on its context."""
    return json.loads((run.pre / "diagnostics" / "diagnostic.json").read_text())["context"]


def column_centres(run):
    """Return x and y of the middle of each column of voxels."""
    R = run.occ.shape[0]
    c = run.origin[:2, None] + (np.arange(R) + 0.5)[None, :] * run.vs
    return np.meshgrid(c[0], c[1], indexing="ij")


def check_scene(s, root, results):
    """Carve one scene and add the result of each check to `results`.

    Parameters
    ----------
    s : Scene
        The scene.
    root : Path
        Folder for the results.
    results : list of dict
        Gets a record for each check, with `ok` and a text with the numbers.
    """
    def add(name, ok, detail):
        results.append({"scene": s.typology, "check": name, "ok": bool(ok) if ok is not None else None, "detail": detail})
        print(f"{'PASS' if ok else ('INFO' if ok is None else 'FAIL'):4}  {s.typology}: {name}: {detail}", flush=True)

    plain = s.run(root, "plain", "daylight", **KEEPING)
    cut = cutoff(plain)
    runs = {
        "neighbours": s.run(root, "neighbours", "daylight", context=s.neighbours, threshold=cut),
        "tall south": s.run(root, "tall_south", "daylight", context=s.tall_south, threshold=cut),
        "full": s.run(root, "full", "daylight", context=combined(s.neighbours, s.chimney, s.crown), terrain=s.terrain,
                      threshold=cut),
    }
    blockers = {"neighbours": s.neighbours, "tall south": s.tall_south,
                "full": combined(s.neighbours, s.chimney, s.crown, s.terrain)}

    # Voxels that should be left with the full set. trimesh tells which middles
    # of voxels are inside a body, and finds the ground with rays from above.
    full = runs["full"]
    occ0 = plain.occ
    R = occ0.shape[0]
    idx = np.stack(np.meshgrid(*[np.arange(R)] * 3, indexing="ij"), -1).reshape(-1, 3)
    centres = plain.origin + (idx + 0.5) * plain.vs
    inside = np.zeros(len(idx), bool)
    for body in list(s.neighbours.split(only_watertight=False)) + [s.chimney, s.crown]:
        lo, hi = body.bounds
        near = np.all((centres > lo) & (centres < hi), axis=1)
        if near.any():
            inside[near] |= body.contains(centres[near])
    inside = inside.reshape(occ0.shape)
    gx, gy = column_centres(plain)
    starts = np.stack([gx.ravel(), gy.ravel(), np.full(gx.size, 500.0)], 1)
    ground = np.full(gx.size, np.nan)
    loc, ray_i, _ = s.terrain.ray.intersects_location(starts, np.tile([0, 0, -1.0], (len(starts), 1)), multiple_hits=True)
    for i, z in zip(ray_i, loc[:, 2]):
        ground[i] = z if np.isnan(ground[i]) else max(ground[i], z)
    ground = ground.reshape(R, R)
    cz = plain.origin[2] + (np.arange(R) + 0.5) * plain.vs
    expected = occ0 & ~(inside.any(axis=2) & occ0.any(axis=2))[:, :, None]
    with np.errstate(invalid="ignore"):
        expected &= ~(cz[None, None, :] < ground[:, :, None] - 1e-3 * plain.vs)
    report = context_report(full)
    differ = int((expected != full.occ).sum())
    add("full: occupancy vs trimesh", differ == 0 and report["voxels_removed_below_ground"] > 0,
        f"{differ} voxels differ; removed by context {report['voxels_removed_by_context']}, "
        f"below ground {report['voxels_removed_below_ground']}")

    for name in ("neighbours", "full"):
        run, rep = runs[name], context_report(runs[name])
        o, n, d, _w = sky_rays(run)
        hit = np.isfinite(first_hits(blockers[name], o, n, d))
        add(f"{name}: rays dropped vs trimesh", abs(rep["rays_dropped"] - int(hit.sum())) <= 0.001 * len(o),
            f"engine {rep['rays_dropped']}, trimesh {int(hit.sum())} of {len(o)} (differences: exact edge grazes)")
        # The function of the engine tells which rays it keeps.
        from urbansolarcarver.rays.context_geometry import build_blocking_mesh
        from urbansolarcarver.rays.ray_tracing import mesh_blocks_rays
        frame = np.asarray(s.scene.volume.bounds[0])
        local = blockers[name].copy()
        local.vertices = np.round(local.vertices - frame, 6)
        blocking = build_blocking_mesh([local], torch.device("cpu"))
        dropped = mesh_blocks_rays(blocking, torch.tensor(o - frame, dtype=torch.float32), torch.tensor(d, dtype=torch.float32),
                                   torch.arange(len(o)), torch.tensor(n, dtype=torch.float32), RAY_LENGTH).numpy()
        ref = reference_scores(run, ~dropped)[run.occ]
        usc = run.scores[run.occ].astype(float)
        tol = 1e-4 * np.maximum(ref, usc) + 1e-9 * max(ref.max(), 1e-30)
        short = int(((ref - usc) > tol).sum())
        add(f"{name}: scores vs the CPU reference", short == 0,
            f"voxels short {short}; extra score {100 * (usc.sum() - ref.sum()) / ref.sum():.2f}% "
            f"(the reference's fixed steps miss corner clips)")

    kept0 = plain.mask.astype(bool)
    for name, run in runs.items():
        kept = run.mask.astype(bool)
        lost = kept0 & run.occ & ~kept
        removed = occ0 & ~run.occ
        beside_removed = ndi.binary_dilation(removed, structure=np.ones((3, 3, 3), bool))
        rises = run.occ & (run.scores > plain.scores * (1 + 1e-5) + 1e-9)
        far = rises & ~beside_removed
        # Beside a removed column, the score of a voxel can rise above the
        # cutoff. The loss of such a voxel is correct.
        lost_with_rise = lost & rises & beside_removed
        lost_otherwise = lost & ~lost_with_rise
        rep = context_report(run)
        add(f"{name}: same cutoff keeps a superset, no score rises", not lost_otherwise.any() and not far.any(),
            f"kept {int(kept0.sum())} -> {int(kept.sum())} (+{int((kept & ~kept0).sum())}), lost {int(lost.sum())} "
            f"({int(lost_with_rise.sum())} with a score that rose next to removed columns); "
            f"rises {int(rises.sum())} ({int((rises & ~far).sum())} next to removed columns); rays dropped "
            f"{rep['rays_dropped']}/{rep['rays_total']}; score on the max volume "
            f"{100 * (1 - run.scores[run.occ].sum() / plain.scores[run.occ].sum()):.1f}% lower; "
            f"test points fully blocked {rep['test_points_fully_blocked']}")

    tb_plain = s.run(root, "tb_plain", "time-based")
    pairs = {"daylight": (runs["neighbours"], runs["tall south"]),
             "sun hours 21 Dec": (s.run(root, "tb_neighbours", "time-based", context=s.neighbours),
                                  s.run(root, "tb_tall_south", "time-based", context=s.tall_south))}
    for label, (equal, tall) in pairs.items():
        extra = tall.mask.astype(bool) & ~equal.mask.astype(bool)
        lost = equal.mask.astype(bool) & ~tall.mask.astype(bool)
        y = plain.origin[1] + (np.argwhere(extra)[:, 1] + 0.5) * plain.vs if extra.any() else np.array([0.0])
        least = 0.9 if label.startswith("sun") else 0.5
        add(f"tall south vs neighbours, {label}", not lost.any() and extra.any() and (y < 0).mean() > least,
            f"+{int(extra.sum())} kept, {int(lost.sum())} lost; {100 * (y < 0).mean():.0f}% of the extra kept voxels on the "
            f"south half (y < 0; at least {100 * least:.0f}% expected)")
    del tb_plain

    buried = s.run(root, "buried", "daylight", context=box((-300, -300, -50), (300, 300, -30)), **KEEPING)
    same = np.array_equal(plain.scores, buried.scores) and np.array_equal(plain.occ, buried.occ)
    add("context that blocks nothing: bit for bit", same and context_report(buried)["rays_dropped"] == 0,
        f"identical {same}, rays dropped {context_report(buried)['rays_dropped']}")

    canopy = s.run(root, "canopy", "daylight", context=box((-2000, -2000, 150), (2000, 2000, 151)), **KEEPING)
    o, n, d, _w = sky_rays(canopy)
    reach = int(((150.0 - (o[:, 2] + 0.01 * n[:, 2])) / np.maximum(d[:, 2], 1e-12) <= RAY_LENGTH).sum())
    add("canopy within the ray length", context_report(canopy)["rays_dropped"] == reach,
        f"engine {context_report(canopy)['rays_dropped']}, rays that reach it {reach} of {len(o)}")


def main(argv=None):
    """Check the scenes and write the results. Return 1 if a check failed."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "runs" / "context_sanity"))
    ap.add_argument("--cases", default="courtyard,rows,lshape")
    args = ap.parse_args(argv)
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    results = []
    for typology in args.cases.split(","):
        check_scene(Scene(typology), root, results)
    (root / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    lines = ["# Context sanity checks", "", "| Scene | Check | Result | Detail |", "|---|---|---|---|"]
    lines += [f"| {r['scene']} | {r['check']} | {'pass' if r['ok'] else ('info' if r['ok'] is None else 'FAIL')} | {r['detail']} |"
              for r in results]
    (root / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    failed = [r for r in results if r["ok"] is False]
    print(f"\n{len(results)} checks, {len(failed)} failed; {root / 'summary.md'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
