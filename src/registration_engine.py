"""Point-cloud ingestion, rigid control-point registration, and element labelling.

Purpose:
    Reads actual as-built LiDAR scans (CSV, PLY, or optional LAS/LAZ), filters
    non-finite coordinates, aligns the scan into the design coordinate frame
    via Kabsch rigid transformation when `<scan>.control_points.json` is present,
    estimates surface normals if missing, and attaches planned element IDs
    (either from an `element_id` column or via a spatial nearest-element fallback).
"""
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import trimesh
from scipy.spatial import cKDTree

from . import config as cfg
from .schema_loader import adapt

log = logging.getLogger("module2")
EXTENSIONS = (".csv", ".ply", ".las", ".laz")


# ---------------------------------------------------------------------------
# Format-specific point cloud readers
# ---------------------------------------------------------------------------

def _read_csv_points(path):
    """Read XYZ coordinates plus optional (nx, ny, nz) normals and element_id labels."""
    f = pd.read_csv(path).rename(columns={"x": "X_m", "y": "Y_m", "z": "Z_m"})
    f = adapt(f, ["X_m", "Y_m", "Z_m"], path)
    lower = {c.lower(): c for c in f.columns}
    nrm = f[[lower[k] for k in ("nx", "ny", "nz")]].values if {"nx", "ny", "nz"} <= set(lower) else None
    key = next((lower[k] for k in ("element_id", "element", "component_id") if k in lower), None)
    ids = f[key].fillna("").astype(str).values if key else None
    return f[["X_m", "Y_m", "Z_m"]].values.astype(float), nrm, ids


def _read_ply_points(path):
    """Read XYZ vertices from a PLY file (normals and element labels unavailable)."""
    return np.asarray(trimesh.load(path, process=False).vertices, float), None, None


def _read_las_points(path):
    """Read XYZ coordinates from a LAS/LAZ file using optional `laspy` dependency."""
    import laspy
    las = laspy.read(path)
    return np.column_stack((las.x, las.y, las.z)).astype(float), None, None


def read_points(path):
    """Dispatch reader by file extension.

    Returns:
        (xyz (N, 3), normals (N, 3) or None, element_id strings (N,) or None)
    """
    path = Path(path)
    ext = path.suffix.lower()
    readers = {
        ".csv": _read_csv_points,
        ".ply": _read_ply_points,
        ".las": _read_las_points,
        ".laz": _read_las_points,
    }
    if ext not in readers:
        raise ValueError(f"Unsupported LiDAR format {ext}; use {EXTENSIONS}")
    return readers[ext](path)


# ---------------------------------------------------------------------------
# Rigid scan-to-design registration (Kabsch algorithm)
# ---------------------------------------------------------------------------

def register(control, max_rmse_mm=cfg.QUALITY["max_registration_rmse_mm"]):
    """Compute a rigid 3D transform (R, t) from control points via Kabsch SVD.

    Iteratively screens out the worst residual control point when it exceeds
    `3 * max_rmse_mm` (stopping before fewer than 3 points remain). Ensures a
    proper right-handed rotation (det(R) = +1, no reflection).

    Returns:
        (R (3, 3), t (3,), diagnostics_dict)
    """
    if len(control) < 3:
        raise ValueError("At least three control points are required")
    s = np.array([c["scan"] for c in control])
    d = np.array([c["design"] for c in control])
    use = np.ones(len(s), bool)
    while True:
        cs, cd = s[use].mean(0), d[use].mean(0)
        U, _, Vt = np.linalg.svd((s[use] - cs).T @ (d[use] - cd))
        # Enforce proper rotation matrix (det = +1)
        R = Vt.T @ np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))]) @ U.T
        t = cd - R @ cs
        res = np.linalg.norm(s @ R.T + t - d, axis=1) * 1000
        if res[use].max() <= 3 * max_rmse_mm or use.sum() <= 3:
            break
        use[np.where(use)[0][res[use].argmax()]] = False
    rmse = float(np.sqrt(np.mean(res[use] ** 2)))
    return R, t, dict(
        method="control points (Kabsch)",
        points=len(s),
        used=int(use.sum()),
        rmse_mm=rmse,
        max_mm=float(res[use].max()),
        acceptable=rmse <= max_rmse_mm,
        residuals_mm={c["id"]: float(r) for c, r in zip(control, res)},
        rotation=R.tolist(),
        translation_m=t.tolist(),
        round_trip_error_mm=float(np.abs((s @ R.T + t - t) @ R - s).max() * 1000),
    )


# ---------------------------------------------------------------------------
# Normal estimation and spatial nearest-element fallback
# ---------------------------------------------------------------------------

def estimate_normals(P, k=12):
    """Estimate unoriented surface normals via chunked local k-NN PCA."""
    tree = cKDTree(P)
    out = np.empty_like(P)
    # Process in 50k-point batches to bound peak memory usage on large clouds
    for i in range(0, len(P), 50000):
        q = P[tree.query(P[i:i + 50000], k=k)[1]]
        q = q - q.mean(1, keepdims=True)
        # Smallest eigenvector of local covariance matrix corresponds to the surface normal
        out[i:i + 50000] = np.linalg.eigh(np.einsum("nki,nkj->nij", q, q))[1][:, :, 0]
    return out


def assign(elements, names, P, N=None):
    """Assign each point to its nearest planned element sample within `GATE_M`.

    Also estimates and orients normals towards the matched design face normal
    when input normals are absent.
    """
    pts, nrm, lab = [], [], []
    for i, n in enumerate(names):
        m = elements[n].mesh
        s, f = trimesh.sample.sample_surface(m, int(np.clip(m.area * 60, 300, 40000)), seed=i)
        pts.append(s), nrm.append(m.face_normals[f]), lab.append(np.full(len(s), i))
    pts, nrm, lab = np.vstack(pts), np.vstack(nrm), np.concatenate(lab)
    d, j = cKDTree(pts).query(P)
    L = np.where(d < cfg.GATE_M, lab[j], -1)
    if N is None:
        N = estimate_normals(P)
        # Flip estimated normals whose sign opposes the nearest design face normal
        N *= np.where((N * nrm[j]).sum(1) < 0, -1, 1)[:, None]
    return L, N


# ---------------------------------------------------------------------------
# End-to-end scan loading, registration, and label resolution
# ---------------------------------------------------------------------------

def _apply_registration(path, P, N):
    """Apply sidecar control-point registration if available; otherwise assume design frame."""
    side = path.with_suffix(".control_points.json")
    if side.exists():
        R, t, reg = register(json.loads(side.read_text()))
        P = P @ R.T + t
        N = None if N is None else N @ R.T
    else:
        log.warning("No %s: the scan is ASSUMED to be in the design frame already", side.name)
        reg = dict(
            method="none (assumed design frame)",
            rmse_mm=0.0,
            acceptable=True,
            points=0,
            used=0,
            residuals_mm={},
            round_trip_error_mm=0.0,
            rotation=np.eye(3).tolist(),
            translation_m=[0, 0, 0],
            verified=False,
        )
    if not reg["acceptable"]:
        raise RuntimeError(f"Registration rejected: RMSE {reg['rmse_mm']:.1f} mm")
    return P, N, reg


def _resolve_labels_and_normals(elements, names, ids, P, N):
    """Map string element IDs to integer indices, or fall back to spatial matching."""
    index = {n: i for i, n in enumerate(names)}
    if ids is not None and any(i in index for i in ids):
        L = np.array([index.get(i, -1) for i in ids])
        if N is None:
            N = assign(elements, names, P)[1]
        return L, N, "element_id column"
    log.warning("No usable element_id: points assigned to the nearest planned element (less reliable)")
    L, N = assign(elements, names, P, N)
    return L, N, "spatial nearest-element fallback"


def load_and_register(elements, names, path):
    """Load, sanitise, register, and label an actual LiDAR scan against planned elements.

    Returns:
        (P (N, 3), N (N, 3), L (N,) int indices with -1 = unlabelled, registration_dict)
    """
    path = Path(path)
    P, N, ids = read_points(path)
    # Drop any rows containing NaN/Inf coordinates before registration
    finite = np.isfinite(P).all(1)
    P = P[finite]
    N = None if N is None else N[finite]
    ids = None if ids is None else ids[finite]

    P, N, reg = _apply_registration(path, P, N)
    L, N, label_source = _resolve_labels_and_normals(elements, names, ids, P, N)
    reg["labels"] = label_source
    reg["scan_file"] = path.name
    return P, N, L, reg
