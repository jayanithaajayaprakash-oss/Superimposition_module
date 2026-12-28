"""Synthetic as-built LiDAR generator with an independent ground-truth manifest.

Purpose:
    Produces a realistic demo point cloud simulating a flyover under active
    construction (completed elements, out-of-tolerance deviations, partially
    built elements, missing bearings, unstarted far spans, clutter, Gaussian
    noise, dropout, and a shifted scan coordinate frame).

    Outputs written alongside `<path>.csv`:
      - `<path>.control_points.json`  Used by registration_engine.py.
      - `<path>.ground_truth.json`    Used ONLY by quality.benchmark(), never by analysis.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import trimesh

from . import config as cfg
from .geometry import apply, rot, truncate

# Construction sequence ordering so lower/earlier elements finish before upper ones
LEVEL = {
    "Pile": 0.0, "PileCap": 0.1, "Pier": 0.2, "Abutment": 0.2, "PierCap": 0.3,
    "Pedestal": 0.4, "Bearing": 0.45, "I-Girder": 0.5, "Deck": 0.6,
    "Pavement": 0.7, "Barrier": 0.75,
}


def scenario(elements, supports, rng):
    """Assign each planned element a synthetic construction and deviation state.

    Elements are ordered along the route and vertically by `LEVEL` so that
    completed work sits near the start, in-progress work sits at the active
    front, and unstarted work sits at the far end.
    """
    order = list(supports.support)

    def rank(e):
        parts = e.id.split("_")
        where = int(parts[0][5:]) - 0.5 if e.id.startswith("SPAN") else order.index(parts[0]) if parts[0] in order else 0
        return where + 2.0 * LEVEL.get(e.type, 0.8)

    ids = sorted(elements, key=lambda k: rank(elements[k]))
    n = len(ids)
    n_new, n_part = round(n * cfg.MOCK["unstarted"]), round(n * cfg.MOCK["in_progress"])
    built = ids[:n - n_new - n_part]
    n_dev = min(len(built), round(n * cfg.MOCK["deviated"]))

    deviated = {str(k): deviation(elements[k], rng) for k in rng.choice(built, n_dev, replace=False)}
    partial = {k: float(rng.uniform(0.30, 0.75)) for k in ids[len(built):n - n_new]}
    # Omit up to 2 non-deviated built bearings to exercise "expected but missing" detection
    missing = set([k for k in built if elements[k].type == "Bearing" and k not in deviated][:2])
    return deviated, partial, missing, set(ids[n - n_new:])


def deviation(e, rng):
    """Sample one clearly out-of-tolerance geometric error suited to element type `e.type`."""
    u = lambda lo, hi: float(rng.uniform(lo, hi))
    sign = lambda: float(rng.choice([-1, 1]))
    shift = dict(t=(0, sign() * u(0.075, 0.12), 0))
    lift = dict(t=(0, 0, sign() * u(0.045, 0.07)))
    wider = dict(d=(u(0.06, 0.09), 0, 0))
    tilt = dict(r=(sign() * u(0.8, 1.1), 0, 0))
    options = {
        "Pier": [shift, tilt, wider],
        "PierCap": [shift, lift],
        "I-Girder": [shift, lift],
        "Deck": [shift, lift],
        "PileCap": [shift, wider],
        "Pedestal": [shift, wider],
        "Pile": [shift],
        "LaneLine": [dict(t=(0, sign() * u(0.11, 0.15), 0))],
        "EdgeLine": [dict(t=(0, sign() * u(0.11, 0.15), 0))],
    }
    opts = options.get(e.type, [shift])
    return opts[int(rng.integers(len(opts)))]


def sample(mesh, rng):
    """Sample surface points with normals, guaranteeing coverage on every triangle face."""
    n = int(np.clip(mesh.area * cfg.POINTS_PER_M2, cfg.MIN_POINTS, cfg.MAX_POINTS))
    pts, fid = trimesh.sample.sample_surface(mesh, n, seed=int(rng.integers(1 << 31)))
    # Add 14 Dirichlet-distributed returns per face so even narrow/thin faces are resolved
    k = 14
    weights = rng.dirichlet((1, 1, 1), (len(mesh.faces), k))
    extra = np.einsum("fki,fij->fkj", weights, mesh.triangles).reshape(-1, 3)
    pts = np.vstack((pts, extra))
    fid = np.concatenate((fid, np.repeat(np.arange(len(mesh.faces)), k)))
    keep = rng.random(len(pts)) > cfg.DROPOUT
    return pts[keep], mesh.face_normals[fid][keep]


def to_scan_frame(p, centre):
    """Transform design coordinates into the simulated raw scan frame (yaw + translation)."""
    R = rot(np.array([0, 0, np.radians(cfg.SCAN_OFFSET["yaw_deg"])]))
    return (p - centre) @ R.T + centre + np.array(cfg.SCAN_OFFSET["t"])


def _generate_clutter(P, N, L, rng):
    """Synthesise stray scaffolding/plant clutter points near the structure.

    Half are unlabelled (-1) and half carry an erroneous neighbouring element label
    to test clutter rejection inside deviation_analyzer.py.
    """
    n = int(len(P) * cfg.CLUTTER_FRACTION)
    base = rng.integers(len(P), size=n)
    junk = P[base] + rng.uniform(0.4, 2.0, (n, 3)) * rng.choice([-1, 1], (n, 3))
    jn = rng.normal(size=(n, 3))
    jn /= np.linalg.norm(jn, axis=1)[:, None]
    jl = np.where(rng.random(n) < 0.5, -1, L[base])
    return junk, jn, jl, n


def _generate_control_points(supports, centre, rng):
    """Sample ~8 survey control points along the route and transform them to scan frame."""
    control = []
    for i, row in supports.iloc[::max(1, len(supports) // 8)].iterrows():
        design = np.array([row.X_m + 3 * (-1) ** (i // 2), row.Y_m, 0.0 if i % 4 else 2.0])
        noisy_scan = to_scan_frame(design, centre) + rng.normal(0, cfg.CONTROL_NOISE_M, 3)
        control.append(dict(id=f"CP{len(control) + 1:02d}", design=design.tolist(), scan=noisy_scan.tolist()))
    return control


def _sample_element_cloud(elements, names, rng, deviations, partial, missing, unstarted):
    """Generate per-element point clouds and the ground-truth manifest dictionary."""
    P, N, L, manifest = [], [], [], {}
    for idx, key in enumerate(names):
        e = elements[key]
        rec = dict(
            type=e.type, scenario="AS_DESIGNED", completion=1.0, expected_status="COMPLETED_OK",
            t_mm=[0, 0, 0], r_deg=[0, 0, 0], d_mm=[0, 0, 0],
        )
        manifest[key] = rec
        if key in missing or key in unstarted:
            rec.update(
                scenario="MISSING" if key in missing else "NOT_STARTED",
                completion=0.0,
                expected_status="NOT_OBSERVED",
            )
            continue

        mesh = e.mesh
        if key in partial:
            a = e.build_axis
            mesh = truncate(e.mesh, e.R[:, a], partial[key] * e.size[a])
            rec.update(
                scenario="PARTIAL",
                completion=float(mesh.volume / e.mesh.volume),
                build_fraction=partial[key],
                expected_status="IN_PROGRESS",
            )

        pts, nrm = sample(mesh, rng)
        if key in deviations:
            dv = deviations[key]
            t, r, d = (np.array(dv.get(k, (0, 0, 0)), float) for k in "trd")
            pts = apply(pts, e.c, e.R, e.size, t, np.radians(r), d)
            nrm = (nrm @ e.R) @ rot(np.radians(r)).T @ e.R.T
            rec.update(
                scenario="DEVIATION",
                expected_status="DEVIATION",
                t_mm=(t * 1000).tolist(),
                r_deg=r.tolist(),
                d_mm=(d * 1000).tolist(),
            )

        pts = pts + rng.normal(0, cfg.NOISE_SIGMA_M, pts.shape)
        P.append(pts), N.append(nrm), L.append(np.full(len(pts), idx))
    return np.vstack(P), np.vstack(N), np.concatenate(L), manifest


def generate(elements, supports, path, seed=cfg.SEED):
    """Write synthetic LiDAR CSV plus `.control_points.json` and `.ground_truth.json` sidecars.

    Using a separate `seed` with fixed `cfg.SEED` for the scenario yields an
    independent repeat scan epoch of the exact same construction state.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    # Scenario assignment uses cfg.SEED so repeatability epochs share the same ground truth
    deviations, partial, missing, unstarted = scenario(elements, supports, np.random.default_rng(cfg.SEED))
    names = list(elements)

    P, N, L, manifest = _sample_element_cloud(elements, names, rng, deviations, partial, missing, unstarted)
    junk, jn, jl, n_clutter = _generate_clutter(P, N, L, rng)
    P, N, L = np.vstack((P, junk)), np.vstack((N, jn)), np.concatenate((L, jl))

    centre = np.array([supports.X_m.mean(), supports.Y_m.mean(), 0])
    control = _generate_control_points(supports, centre, rng)

    xyz = to_scan_frame(P, centre)
    nrm = N @ rot(np.array([0, 0, np.radians(cfg.SCAN_OFFSET["yaw_deg"])])).T
    ids = np.array(names + [""])[L]  # Index -1 wraps to the trailing empty string
    frame = pd.DataFrame(np.column_stack((xyz, nrm)).round(4), columns=["x", "y", "z", "nx", "ny", "nz"])
    frame.assign(element_id=ids).to_csv(path, index=False)

    path.with_suffix(".control_points.json").write_text(json.dumps(control, indent=1))
    path.with_suffix(".ground_truth.json").write_text(json.dumps(
        dict(
            synthetic=True,
            seed=seed,
            noise_sigma_mm=cfg.NOISE_SIGMA_M * 1000,
            points=len(P),
            clutter_points=n_clutter,
            elements=manifest,
        ),
        indent=1,
    ))
    return manifest
