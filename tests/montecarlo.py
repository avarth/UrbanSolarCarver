"""Monte Carlo end-to-end checks: random scenes x random settings.

Every case draws a typology, dimensions, orientation, georeferenced offset,
voxel size, mode and mode parameters from a seeded RNG, runs the full
pipeline, and checks it against oracle.py and a set of invariants. A failing
case is reproducible from its seed alone:

    .venv/Scripts/python tests/montecarlo.py --n 300 --seed 0 --device auto
    .venv/Scripts/python tests/montecarlo.py --case 1234      # rerun one case

Writes one JSON line per case (settings, metrics, failed checks) and exits
non-zero when any case fails.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
import traceback
import warnings
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cases  # noqa: E402
import oracle  # noqa: E402
from typologies import build, random_spec  # noqa: E402

MODES = ("tilted_plane", "time-based", "benefit", "irradiance", "daylight")
WEIGHTED = ("benefit", "irradiance", "daylight")


# ----------------------------------------------------------------- sampling
def _random_period(rng):
    month = int(rng.integers(1, 13))
    day = int(rng.integers(1, 28))
    start = int(rng.integers(7, 13))
    end = min(start + int(rng.integers(1, 7)), 18)
    end_day = min(day + int(rng.choice([0, 0, 0, 2, 6])), 28)
    return dict(start_month=month, start_day=day, start_hour=start,
                end_month=month, end_day=end_day, end_hour=end)


def _draw_carve_above(rng) -> dict:
    if rng.random() < 0.4:
        return dict(carve_above=True, carve_above_min_consecutive=int(rng.integers(1, 4)))
    return {}


def _draw_mode_settings(rng, mode: str) -> dict:
    """The settings of one criterion that depend on its mode: angles, analysis period, threshold. ``score_share`` is no engine
    setting: it is the share of the score to carve, by the cutoff that :func:`_cutoffs.cutoff_removing` gives (cases.run)."""
    over = {}
    if mode == "tilted_plane":
        over["tilted_plane_angle_deg"] = (float(rng.uniform(25, 70)) if rng.random() < 0.6
                                          else [float(a) for a in rng.uniform(25, 70, 8)])
    elif mode == "time-based":
        over.update(_random_period(rng))
        over["sun_steps_per_hour"] = int(rng.choice([4, 6, 12]))
        over["threshold"] = float(rng.choice([0.0, 0.0, 0.0, 2.0]))
    else:
        if mode != "daylight":
            over.update(_random_period(rng))
            if mode == "benefit":
                over.update(start_hour=7, end_hour=18, end_day=min(over["start_day"] + 20, 28))
        if rng.random() < 0.5:
            over.update(threshold="performance_kept", performance_kept=float(rng.uniform(0.5, 0.98)), performance_readout=True)
        else:
            over["score_share"] = float(rng.uniform(0.2, 0.85))     # carved at the cutoff of cutoff_removing
        over["score_smoothing"] = None if rng.random() < 0.7 else 0.0
        if mode == "benefit" and rng.random() < 0.25:
            over["edge_taper"] = float(rng.uniform(0.5, 4.0))
    return over


def draw_case(seed: int, device: str) -> tuple:
    rng = np.random.default_rng(seed)
    spec = random_spec(rng)
    mode = str(rng.choice(MODES))
    voxel = float(rng.choice([1.0, 1.5, 2.0]))
    drawn_device = str(rng.choice(["cpu", "cuda"]))  # always drawn: a seed means the same case on any --device
    over = dict(
        voxel=voxel,
        grid_step=float(voxel if rng.random() < 0.7 else voxel / 2),
        north_deg=float(rng.uniform(0, 360)) if rng.random() < 0.5 else 0.0,
        margin_frac=float(rng.choice([0.01, 0.01, 0.15])),
        device=drawn_device if device == "auto" else device,
    )
    over.update(_draw_carve_above(rng))
    over.update(_draw_mode_settings(rng, mode))
    return spec, mode, over


# ----------------------------------------------------------------- checks
def _threshold_again(run, root, **cfg_over):
    """The result of thresholding the run's analysis again into *root*, with *cfg_over* over its settings."""
    from urbansolarcarver.api_core.thresholding import thresholding
    from urbansolarcarver.settings.load_config import user_config
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return thresholding(run.pre, user_config(**dict(run.cfg, **cfg_over)), root)


def _rethreshold(run, root, **cfg_over):
    return np.load(_threshold_again(run, root, **cfg_over).mask_path).reshape(run.shape)


def _check_performance_kept(run, root, metrics: dict, failed: list) -> None:
    """The share reached is the one asked, unless no cutoff reaches it, and a higher share keeps no voxel that this one carved. A run
    without a performance block must have said that nothing reaches the test surfaces."""
    asked, performance = run.cfg["performance_kept"], run.diag("thr").get("performance")
    if performance is not None:
        metrics.update(performance_asked=round(asked, 4), performance_reached=round(performance["performance"], 4),
                       performance_outcome=performance["outcome"])
        if performance["outcome"] != "not_reached" and performance["performance"] < asked - 1e-3:
            failed.append("performance_not_kept")
    elif not any(issue.code == "performance_no_open_rays" for issue in _threshold_again(run, root / "no_block").issues):
        failed.append("performance_block_missing")
    higher = _rethreshold(run, root / "nest", performance_kept=min(asked + 0.05, 1.0))
    if (higher & ~run.mask).any():
        failed.append("performance_kept_not_nested")


def _check_score_agreement(run, metrics: dict, failed: list) -> None:
    """The raw scores of a weighted-mode run against the reference marcher."""
    agree = oracle.score_agreement(run)
    if agree["ref_mass"] > 0:
        metrics.update(score_shortfall_voxels=agree["shortfall_voxels"],
                       score_excess=round(agree["excess"], 4))
        if "excess_fine" in agree:
            metrics["score_excess_fine"] = round(agree["excess_fine"], 4)
        if agree["shortfall_voxels"] > max(2, 1e-4 * int(run.occ.sum())):
            failed.append("score_shortfall")
        if agree.get("excess_fine", 0.0) > 0.05:
            failed.append("score_excess")


def check(run, mode, epw, root: Path, rng, export: bool = True) -> tuple[dict, list]:
    """Check one run against the reference and the invariants. With ``export=False`` the run has no exporting folder
    (a criterion of a chain other than the last), so the exporting diagnostics and the mesh are left out."""
    metrics, failed = {}, []
    occ = run.occ
    metrics["occupied"] = int(occ.sum())
    metrics["retention_pct"] = round(100.0 * float((run.mask & occ).sum()) / max(int(occ.sum()), 1), 2)

    # 1. reference agreement
    if mode == "tilted_plane":
        must = oracle.column_above(oracle.tilted_hits(run))
    elif mode == "time-based":
        steps = run.cfg["sun_steps_per_hour"]
        shading = oracle.time_based_shading(run, epw, minutes=60 // steps)
        must = shading > run.cfg["threshold"] + 1e-6
    else:
        must = None
    if must is not None:
        kept_bad = int((run.occ & run.mask & must).sum())
        explained = must
        if run.cfg.get("carve_above"):
            # mask.npy includes carve_above: apply it to the reference too.
            expected = oracle.carve_above(occ & ~must, occ, run.cfg.get("carve_above_min_consecutive", 1))
            explained = must | (occ & ~expected)
        unexplained, carved = oracle.unexplained_carving(run, explained)
        metrics.update(must_carve_kept=kept_bad, unexplained=unexplained, carved=carved)
        if kept_bad:
            failed.append("soundness")
        if unexplained:
            failed.append("tightness")
    elif not run.cfg.get("edge_taper"):
        _check_score_agreement(run, metrics, failed)

    # 2. thresholding ignores empty cells
    noisy = run.scores.copy()
    noisy[~occ] = rng.uniform(0, 10 * float(max(run.scores.max(), 1.0)), int((~occ).sum()))
    np.save(run.pre / "scores.npy", noisy)
    try:
        if not np.array_equal(_rethreshold(run, root / "air"), run.mask):
            failed.append("air_dependence")
    finally:
        np.save(run.pre / "scores.npy", run.scores)
    if run.mask[~occ].any():
        failed.append("mask_true_on_air")

    # 3. performance_kept: the share asked is kept
    if run.cfg.get("threshold") == "performance_kept":
        _check_performance_kept(run, root, metrics, failed)

    # 4. carve_above: no floating mass, and it only ever removes voxels
    if run.cfg.get("carve_above"):
        kept = oracle.kept_grid(run)
        metrics["floating"] = oracle.floating_voxels(kept, occ, run.cfg.get("carve_above_min_consecutive", 1))
        metrics["refilled"] = int((kept & ~run.mask).sum())
        if metrics["floating"]:
            failed.append("floating_mass")
        if metrics["refilled"]:
            failed.append("carve_above_refill")
        if run.diag("thr")["carve_above_applied"] is not True:
            failed.append("diag_carve_above")

    # 5. diagnostics agree across stages
    pre, thr = run.diag("pre"), run.diag("thr")
    exp = run.diag("exp") if export else None
    counts = [pre["voxels_filled"], thr["voxels_occupied"]] + ([exp["voxels_original"]] if export else [])
    if any(count != int(occ.sum()) for count in counts):
        failed.append("diag_occupied")
    if thr["voxels_kept"] != int(run.mask.sum()) or thr["voxels_kept"] + thr["voxels_removed"] != int(occ.sum()):
        failed.append("diag_threshold")
    if not export:
        return metrics, failed  # a criterion of a chain before the last has no exporting folder
    if exp["voxels_retained"] + exp["voxels_removed"] != exp["voxels_original"]:
        failed.append("diag_export")

    # 6. exported mesh: volume matches voxels, and it sits inside the max volume
    import trimesh
    mesh_path = Path(exp["mesh_path"])
    if exp["voxels_retained"] > 0 and mesh_path.is_file():
        mesh = trimesh.load(mesh_path, force="mesh")
        vol = trimesh.load(run.cfg["max_volume_path"], force="mesh")
        if len(mesh.vertices):
            tol = run.vs * 1.01
            if (mesh.bounds[0] < vol.bounds[0] - tol).any() or (mesh.bounds[1] > vol.bounds[1] + tol).any():
                failed.append("export_outside_volume")
            if exp["mesh_volume_m3"] is not None:
                metrics["mesh_volume_err"] = round(
                    abs(exp["mesh_volume_m3"] / (exp["voxels_retained"] * run.vs ** 3) - 1), 5)
                if metrics["mesh_volume_err"] > 1e-3:
                    failed.append("mesh_volume")
    return metrics, failed


def run_case(seed: int, epw: str, device: str, workdir: Path, translate_prob: float = 0.15) -> dict:
    spec, mode, over = draw_case(seed, device)
    root = workdir / f"case_{seed}"
    rec = dict(seed=seed, mode=mode, spec=asdict(spec), settings=over, failed=[], metrics={})
    t0 = time.perf_counter()
    try:
        run = cases.run(build(spec), root, epw, mode, **over)
        rng = np.random.default_rng(seed + 1)
        rec["metrics"], rec["failed"] = check(run, mode, epw, root, rng)
        if rng.random() < translate_prob:
            moved = replace(spec, offset=(500000.0 + 123.0, 4500000.0 + 456.0, spec.offset[2] + 10.0))
            run2 = cases.run(build(moved), root / "moved", epw, mode, **over)
            differ = int((run.mask ^ run2.mask).sum()) if run.shape == run2.shape else -1
            rec["metrics"]["translated_mask_diff"] = differ
            if differ < 0 or differ > 0.002 * max(int(run.occ.sum()), 1):
                rec["failed"].append("translation")
    except Exception as exc:
        rec["failed"].append("exception")
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc(limit=6)
    rec["seconds"] = round(time.perf_counter() - t0, 2)
    if not rec["failed"]:
        shutil.rmtree(root, ignore_errors=True)
    return rec


def _write_chain_scene(scene, panel_sets, folder: Path) -> tuple[Path, list[Path]]:
    """The max volume and, for each set of panel indices, a test surface file made of those panels."""
    import trimesh
    from typologies import _panel_mesh
    from urbansolarcarver.geometry.io import _export_ply_double
    folder.mkdir(parents=True, exist_ok=True)
    volume = folder / "max_volume.ply"
    _export_ply_double(scene.volume, str(volume))
    surfaces = []
    for position, indices in enumerate(panel_sets, start=1):
        path = folder / f"test_surfaces_{position}.ply"
        _export_ply_double(trimesh.util.concatenate([_panel_mesh(*scene.panels[i]) for i in indices]), str(path))
        surfaces.append(path)
    return volume, surfaces


def draw_chain_case(seed: int, device: str, modes: tuple) -> tuple:
    """A scene, the settings its criteria share, and for each criterion in *modes* the panels it protects and its own
    settings (carve_above, threshold, analysis period, mode parameters)."""
    from typologies import build
    rng = np.random.default_rng(seed)
    spec = random_spec(rng)
    scene = build(spec)
    voxel = float(rng.choice([1.0, 1.5, 2.0]))
    drawn_device = str(rng.choice(["cpu", "cuda"]))
    shared = dict(
        voxel=voxel,
        grid_step=float(voxel if rng.random() < 0.7 else voxel / 2),
        north_deg=float(rng.uniform(0, 360)) if rng.random() < 0.5 else 0.0,
        margin_frac=float(rng.choice([0.01, 0.01, 0.15])),
        device=drawn_device if device == "auto" else device,
    )
    panel_sets, criteria = [], []
    for mode in modes:
        count = int(rng.integers(1, len(scene.panels) + 1))
        panel_sets.append(sorted(int(i) for i in rng.choice(len(scene.panels), count, replace=False)))
        criteria.append({**_draw_carve_above(rng), **_draw_mode_settings(rng, mode)})
    return scene, shared, panel_sets, criteria


def run_chain_case(seed: int, epw: str, device: str, workdir: Path, modes: tuple) -> dict:
    """A chain of criteria (one per entry of *modes*) on the random scene of *seed*, checked against the reference.

    Each criterion protects its own random set of panels and has its own random settings. The first criterion gets the
    checks of :func:`run_case`, minus the exporting ones. Every later criterion is checked for score agreement with the
    reference on its own preprocessing (weighted modes only), for a mask inside the previous criterion's, and for
    a mask equal to thresholding its preprocessing, with the occupancy cut down to the previous mask, as an ordinary run.
    A failed check is named ``criterion <id>: <check>``, and the files of a failing case are kept in *workdir*.
    """
    import yaml
    from _chain_scene import copy_preprocessing_with_occupancy
    from _cutoffs import cutoff_removing
    from urbansolarcarver import preprocessing, run_chain
    from urbansolarcarver.api_core.thresholding import thresholding
    from urbansolarcarver.settings.chain_config import CRITERION_KEYS, load_chain
    from urbansolarcarver.settings.load_config import user_config

    modes = tuple(modes)
    root = workdir / f"chain_case_{seed}"
    rec = dict(seed=seed, mode=">".join(modes), failed=[], metrics={})
    t0 = time.perf_counter()
    try:
        if len(modes) < 2 or not set(modes) <= set(MODES) or not set(modes[1:]) <= set(WEIGHTED):
            raise ValueError(f"modes must be two or more known modes, the later ones weighted, got {modes}")
        scene, shared, panel_sets, drawn = draw_chain_case(seed, device, modes)
        rec["spec"] = asdict(scene.spec)
        rec["settings"] = dict(shared=shared, criteria=drawn, panels=panel_sets)
        volume, surfaces = _write_chain_scene(scene, panel_sets, root / "scene")
        out = root / "out"
        # One config dict per criterion as a single run would take it; the chain file splits it into the settings
        # the criteria share and the ones each decides.
        shares = [over.get("score_share") for over in drawn]
        cfgs = [cases.config((volume, surface), out, epw, mode, **shared,
                             **{key: value for key, value in over.items() if key != "score_share"})
                for mode, surface, over in zip(modes, surfaces, drawn)]
        # The measure is a setting the criteria share: on when one of them carves by it.
        with_measure = any(cfg["performance_readout"] for cfg in cfgs)
        for position, (cfg, share) in enumerate(zip(cfgs, shares), start=1):
            cfg["performance_readout"] = with_measure
            if share is not None:       # the cutoff comes from the scores of the criterion's own analysis
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    cfg["threshold"] = cutoff_removing(preprocessing(user_config(**cfg), root / f"scores_{position}"), share)
        top = {key: value for key, value in cfgs[0].items() if key not in CRITERION_KEYS}
        top["epw_path"] = epw
        data = dict(top, criteria=[{key: value for key, value in cfg.items() if key in CRITERION_KEYS}
                                   for cfg in cfgs])
        chain_file = root / "chain.yaml"
        chain_file.write_text(yaml.safe_dump(data), encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            chain = load_chain(str(chain_file))
            result = run_chain(chain, out, produce=("thresholding",))

        runs = [oracle.Run.load(out / "criteria" / criterion.id, cfg) for criterion, cfg in zip(chain.criteria, cfgs)]
        for position, (criterion, run) in enumerate(zip(chain.criteria, runs)):
            label = f"criterion {criterion.id}"
            metrics, failed = {}, []
            if position == 0:
                metrics, failed = check(run, modes[0], epw, root / "check_first", np.random.default_rng(seed + 1),
                                        export=False)
            else:
                previous = runs[position - 1]
                if not run.cfg.get("edge_taper"):
                    _check_score_agreement(run, metrics, failed)
                metrics["decided_among"] = int(previous.mask.sum())
                metrics["kept"] = int(run.mask.sum())
                if (run.mask & ~previous.mask).any():
                    failed.append("mask_outside_previous")
                # The same decision made by an ordinary run on the voxels the previous criterion kept.
                cut = copy_preprocessing_with_occupancy(result.criteria[position].preprocessing, previous.mask,
                                                        root / f"cut_{criterion.id}")
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    alone = thresholding(cut, user_config(**run.cfg), root / f"alone_{criterion.id}")
                alone_mask = np.load(alone.mask_path).reshape(run.shape)
                metrics["differs_from_cut_run"] = int((alone_mask ^ run.mask).sum())
                if metrics["differs_from_cut_run"]:
                    failed.append("differs_from_cut_run")
            rec["metrics"].update({f"{criterion.id}_{key}": value for key, value in metrics.items()})
            rec["failed"] += [f"{label}: {name}" for name in failed]
    except Exception as exc:
        rec["failed"].append("exception")
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["traceback"] = traceback.format_exc(limit=6)
    rec["seconds"] = round(time.perf_counter() - t0, 2)
    if not rec["failed"]:
        shutil.rmtree(root, ignore_errors=True)
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0, help="first case seed")
    ap.add_argument("--case", type=int, help="run a single case seed and keep its files")
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    ap.add_argument("--out", default=str(HERE.parent / "runs" / "montecarlo.jsonl"))
    ap.add_argument("--workdir", default=None)
    a = ap.parse_args(argv)

    from _epw import resolve_epw
    epw = resolve_epw()
    if not epw:
        sys.exit("No EPW available (set USC_EPW_PATH)")
    if a.device in ("auto", "cuda"):
        import torch
        if not torch.cuda.is_available():
            a.device = "cpu"
    workdir = Path(a.workdir or tempfile.mkdtemp(prefix="usc_mc_"))
    seeds = [a.case] if a.case is not None else list(range(a.seed, a.seed + a.n))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_fail = 0
    by_check: dict[str, int] = {}
    with out.open("w", encoding="utf-8") as fh:
        for s in seeds:
            rec = run_case(s, epw, a.device, workdir)
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            status = "FAIL " + ",".join(rec["failed"]) if rec["failed"] else "ok"
            print(f"seed {s:5d} {rec['mode']:12s} {rec['spec']['typology']:9s} "
                  f"{rec['seconds']:6.1f}s  {status}  {rec.get('error', '')}", flush=True)
            if rec["failed"]:
                n_fail += 1
                for c in rec["failed"]:
                    by_check[c] = by_check.get(c, 0) + 1
    print(f"\n{len(seeds) - n_fail}/{len(seeds)} cases passed; failures by check: {by_check or 'none'}")
    print(f"report: {out}  (failed cases kept under {workdir})")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
