"""Element-level deviation fitting, progress assessment, classification, and surface profiles.

Purpose:
    Core geometric verification engine for Module 2. It never reads the mock
    ground-truth manifest. For each planned element, it executes a modular pipeline:
      1. `filter_clutter`        - Remove off-surface, misoriented, and isolated points.
      2. `detect_partial_extent` - Detect incomplete construction along the build axis
                                   and cap-slice the design mesh accordingly.
      3. `free_parameters`       - Select observable DOFs from the 9-parameter model.
      4. `fit`                   - Solve translation `t`, rotation `r`, and size change `d`
                                   via annealed Huber Gauss-Newton point-to-plane fitting.
      5. `evaluate_checks`       - Run uncertainty-aware tolerance checks against config.
      6. `classify_element`      - Assign nominal status, tolerance verdict, and reasons.
      7. `plane_checks`          - Measure offset and angle on the largest design facets.

    Additional module-level routines verify supplied segmentation labels (`associate`),
    aggregate category/project totals (`summarise`), and compute chainage profiles and
    mid-span cross-sections for Pavement and Deck elements (`surfaces`).
"""
import numpy as np
import trimesh
from scipy.spatial import cKDTree

from . import config as cfg
from . import registration_engine
from .geometry import AXES, apply, closest, rot, truncate
from .schema_loader import dependents


# ---------------------------------------------------------------------------
# Parametric Gauss-Newton fitting, uncertainty verdicts, and basic statistics
# ---------------------------------------------------------------------------

def fit(el, mesh, P, N, free):
    """Fit the 9-DOF deformation vector `[t(3), r(3), d(3)]` via point-to-plane Gauss-Newton.

    Uses an annealed Huber weight schedule so early iterations pull large offsets
    into alignment robustly, while later iterations converge on the clean inlier
    surface. Returns the parameter vector (m, rad, m) and k=2 (95%) expanded
    uncertainty combining parameter covariance with `REGISTRATION_U_M`.
    """
    if len(P) > 700:
        # Uniform index subsample bounds runtime while preserving spatial coverage
        pick = np.linspace(0, len(P) - 1, 700).astype(int)
        P, N = P[pick], N[pick]

    th, cov = np.zeros(9), np.zeros(9)
    keep = np.zeros(len(P), bool)
    res = w = H = damp = None

    for it in range(20):
        t, r, d = th[:3], th[3:6], th[6:]
        moved = trimesh.Trimesh(apply(mesh.vertices, el.c, el.R, el.size, t, r, d), mesh.faces, process=False)
        q, fn, dist, _ = closest(moved, P, N)
        # Wide gate during warm-up iterations, tightening to max(4*sigma, P97)
        gate = cfg.GATE_M if it < 4 else max(4 * cfg.NOISE_SIGMA_M, np.percentile(dist, 97))
        keep = dist < gate
        if keep.sum() < cfg.MIN_POINTS_EVAL:
            break

        # Express surface normals, lever arms, and signed point-to-plane residuals in element frame
        n = fn[keep] @ el.R
        y = (q[keep] - el.c) @ el.R - t
        res = ((P[keep] - q[keep]) @ el.R * n).sum(1)
        # Jacobian wrt [t, r, d]: [n, y x n, n * y / (size + d)]
        J = np.column_stack((n, np.cross(y, n), n * y / (el.size + d)))[:, free]
        scale = max(0.012, 0.15 * 0.7 ** it)  # Annealed Huber scale width (m)
        w = np.minimum(1, scale / np.maximum(np.abs(res), 1e-9))

        # Levenberg-Marquardt-style damping prevents ill-conditioned updates
        H = J.T @ (J * w[:, None])
        damp = np.diag(1e-6 * np.diag(H) + 1e-3)
        step = np.linalg.solve(H + damp, J.T @ (w * res))
        th[free] += step
        if it >= 8 and np.abs(step).max() < 1e-5:
            break

    if keep.sum() >= cfg.MIN_POINTS_EVAL and res is not None:
        # Propagate weighted residual variance through the damped normal matrix
        s2 = float(np.average(res ** 2, weights=w))
        cov[free] = np.sqrt(np.maximum(s2 * np.diag(np.linalg.inv(H + damp)), 0))
    return th, 2 * np.sqrt(cov ** 2 + cfg.REGISTRATION_U_M ** 2)


def decide(value, lo, up, U):
    """Return an uncertainty-aware tolerance verdict separate from nominal pass/fail.

    Rules:
        - `NOT_EVALUATED`:    metric is None (e.g. thin or partial axis).
        - `OUT_OF_TOLERANCE`: entire interval [value - U, value + U] lies outside [lo, up].
        - `WITHIN_TOLERANCE`: entire interval [value - U, value + U] lies inside [lo, up].
        - `REVIEW_REQUIRED`:  interval straddles a tolerance boundary.
    """
    if value is None:
        return "NOT_EVALUATED"
    if value - U > up or value + U < lo:
        return "OUT_OF_TOLERANCE"
    if value - U >= lo and value + U <= up:
        return "WITHIN_TOLERANCE"
    return "REVIEW_REQUIRED"


def coverage(mesh, pts, seed=0):
    """Fraction of 300 sampled surface points on `mesh` within `COVERAGE_RADIUS_M` of `pts`."""
    samples, _ = trimesh.sample.sample_surface(mesh, 300, seed=seed)
    return float((cKDTree(pts).query(samples)[0] < cfg.COVERAGE_RADIUS_M).mean())


def stats(x):
    """Compute signed and absolute summary statistics (in mm) for surface deviation array `x`."""
    a = np.abs(x)
    return dict(
        min_mm=x.min(),
        max_mm=x.max(),
        mean_mm=x.mean(),
        median_mm=np.median(x),
        std_mm=x.std(),
        mean_abs_mm=a.mean(),
        rmse_mm=np.sqrt(np.mean(x ** 2)),
        p95_abs_mm=np.percentile(a, 95),
        max_abs_p995_mm=np.percentile(a, 99.5),
    )


# ---------------------------------------------------------------------------
# Modular stages inside per-element analysis
# ---------------------------------------------------------------------------

def filter_clutter(el, P, N):
    """Reject clutter points that are far from design, misoriented, or spatially isolated.

    Returns:
        (inlier_P, inlier_N, outlier_count, inlier_ratio)
    """
    _, _, dist, _ = closest(el.mesh, P)
    # Require proximity within GATE_M and normal aligned (cos > 0.9, ~26 deg) with some design face
    ok = (dist < cfg.GATE_M) & ((N @ el.mesh.face_normals.T).max(1) > 0.9)
    if ok.sum() > 20:
        # Remove sparse isolated points via 8th-neighbour distance (> 2.5x median)
        kth = cKDTree(P[ok]).query(P[ok], k=9)[0][:, -1]
        ok[np.where(ok)[0][kth > 2.5 * np.median(kth)]] = False
    return P[ok], N[ok], int((~ok).sum()), float(ok.mean())


def detect_partial_extent(el, P):
    """Determine whether an element is partially constructed along its primary build axis.

    Horizontal elements (`build_axis == 0`) may be built from either the start or
    far end; the end closest to observed points anchors the truncated design solid.

    Returns:
        (reference_mesh, partial_flag, built_fraction, build_direction)
    """
    a = el.build_axis
    axis = el.R[:, a]
    proj, dproj = P @ axis, el.mesh.vertices @ axis
    lo, hi = np.percentile(proj, [0.3, 99.7])
    partial = ((hi - lo) / el.size[a]) < cfg.PARTIAL_EXTENT_RATIO
    if not partial:
        return el.mesh, False, 1.0, axis

    direction = axis
    if a == 0 and abs(hi - dproj.max()) < abs(lo - dproj.min()):
        direction = -axis  # Horizontal element constructed from the far end
    built_length = hi - dproj.min() if direction @ axis > 0 else dproj.max() - lo
    frac = float(np.clip(built_length / el.size[a], 0.01, 1.0))
    return truncate(el.mesh, direction, frac * el.size[a]), True, frac, direction


def free_parameters(el, partial):
    """Build the 9-element boolean mask selecting observable DOFs for `fit()`.

    Parameter ordering: `[tx, ty, tz, rx, ry, rz, dx, dy, dz]`.
    Unobservable parameters are held fixed to avoid rank deficiency:
      - Axes thinner than `THIN_AXIS_M` cannot be size-fitted.
      - Circular piles have unobservable yaw (`rz`).
      - Incomplete elements freeze build-axis shift and size (captured as progress).
      - Incomplete flared PierCaps also freeze width (`dy`).
    """
    a = el.build_axis
    free = np.ones(9, bool)
    free[6:] = el.size > cfg.THIN_AXIS_M
    free[5] = el.type != "Pile"
    if partial:
        free[6 + a] = False
        free[a] = False
        if el.type == "PierCap":
            free[7] = False
    return free


def evaluate_checks(el, t, r, d, U, free, residual, tol):
    """Evaluate all tolerance checks for a fitted element.

    Returns:
        (checks_list, global_shift_mm, worst_edge_tilt_mm)
    """
    shift = el.R @ t * 1000  # Convert local translation to global dX, dY, dZ (mm)
    half = el.size / 2
    tilt = max(abs(r[0]) * max(half[1], half[2]), abs(r[1]) * max(half[0], half[2])) * 1000
    yaw = abs(r[2]) * np.hypot(*half[:2]) * 1000
    Um = U * 1000

    checks = []

    def add_check(name, value, low, up, u, unit="mm"):
        checks.append(dict(
            name=name,
            value=None if value is None else float(value),
            lower=low,
            upper=up,
            uncertainty=float(u),
            unit=unit,
            result=decide(value, low, up, u),
            nominal_fail=bool(value is not None and not low <= value <= up),
        ))

    H, V = tol["horizontal_mm"], tol["vertical_mm"]
    add_check("horizontal_offset", np.hypot(shift[0], shift[1]), -H, H, np.hypot(Um[0], Um[1]))
    add_check("vertical_offset", shift[2], -V, V, Um[2])
    for i, ax in enumerate(AXES):
        add_check(
            f"{ax}_change",
            d[i] * 1000 if free[6 + i] else None,
            tol["dim_lower_mm"],
            tol["dim_upper_mm"],
            Um[6 + i],
        )
    # Convert angular uncertainty (rad) to edge displacement (mm), capped at a 4 m lever arm
    lever = np.linalg.norm(half) * 1000
    add_check("tilt", tilt, -tol["tilt_mm"], tol["tilt_mm"], U[3:5].max() * min(lever, 4000))
    add_check("yaw", yaw, -tol["tilt_mm"], tol["tilt_mm"], U[5] * min(lever, 4000))
    add_check("fit_residual_rmse", residual, 0, tol["rmse_mm"], 1.0)
    return checks, shift, tilt


def classify_element(checks, partial, frac, build_axis, cov_pct):
    """Derive nominal element status, uncertainty verdict, review flag, and reason list."""
    bad = [c["name"] for c in checks if c["nominal_fail"]]
    results = {c["result"] for c in checks}
    status = "DEVIATION" if bad else "IN_PROGRESS" if partial else "COMPLETED_OK"
    reasons = (
        [f"{n} outside tolerance" for n in bad]
        + ([f"built extent {frac:.0%} of design {AXES[build_axis]}"] if partial else [])
    )
    tolerance_result = (
        "OUT_OF_TOLERANCE" if "OUT_OF_TOLERANCE" in results
        else "REVIEW_REQUIRED" if "REVIEW_REQUIRED" in results
        else "WITHIN_TOLERANCE"
    )
    review_required = tolerance_result != "WITHIN_TOLERANCE" or cov_pct < 100 * cfg.MIN_COVERAGE
    return status, tolerance_result, review_required, reasons


def _empty_record(el):
    """Create the default NOT_OBSERVED result dictionary for an element."""
    return dict(
        id=el.id,
        type=el.type,
        requirement=el.requirement,
        status="NOT_OBSERVED",
        progress_pct=0.0,
        coverage_pct=0.0,
        points=0,
        outlier_points=0,
        inlier_ratio=None,
        planned=dict(zip(AXES, el.size.tolist())),
        planned_volume_m3=float(el.mesh.volume),
        built_volume_m3=0.0,
        design_centre=el.c.tolist(),
        actual_centre=None,
        checks=[],
        stats=None,
        tolerance_result="NOT_EVALUATED",
        review_required=False,
        reasons=[],
    )


def analyse_element(el, P, N):
    """Run full geometric verification for a single element and its assigned points.

    Returns:
        (result_dict, reconstructed_actual_mesh_or_None)
    """
    tol = cfg.TOLERANCES.get(el.type, cfg.TOLERANCES["default"])
    rec = _empty_record(el)
    if len(P) == 0:
        rec["reasons"] = ["No scan points; absence is NOT verified"]
        return rec, None

    P, N, n_out, inlier_ratio = filter_clutter(el, P, N)
    rec["outlier_points"] = n_out
    rec["inlier_ratio"] = inlier_ratio
    rec["points"] = len(P)
    if len(P) < cfg.MIN_POINTS_EVAL:
        rec["reasons"] = ["Too few points to evaluate"]
        return rec, None

    mesh, partial, frac, _ = detect_partial_extent(el, P)
    free = free_parameters(el, partial)
    th, U = fit(el, mesh, P, N, free)
    t, r, d = th[:3], th[3:6], th[6:]
    actual = trimesh.Trimesh(apply(mesh.vertices, el.c, el.R, el.size, t, r, d), mesh.faces, process=False)

    # Signed surface deviation vs. DESIGN mesh (positive = outside design solid)
    q, fn, dist, _ = closest(mesh, P, N)
    signed = np.sign(((P - q) * fn).sum(1)) * dist * 1000
    # Fit residual vs. reconstructed ACTUAL mesh (capped at 50 mm to limit isolated spikes)
    _, _, rd, _ = closest(actual, P, N)
    residual = np.sqrt(np.mean(np.minimum(rd, 0.05) ** 2)) * 1000

    checks, shift, tilt = evaluate_checks(el, t, r, d, U, free, residual, tol)
    cov_pct = 100 * coverage(actual, P)
    status, tol_result, review_req, reasons = classify_element(checks, partial, frac, el.build_axis, cov_pct)

    local = (actual.vertices - el.c) @ el.R
    rec.update(
        checks=checks,
        coverage_pct=cov_pct,
        built_volume_m3=float(actual.volume),
        progress_pct=float(100 * mesh.volume / el.mesh.volume) if partial else 100.0,
        status=status,
        reasons=reasons,
        tolerance_result=tol_result,
        review_required=review_req,
        actual_centre=actual.bounds.mean(0).tolist() if partial else (el.c + el.R @ t).tolist(),
        position_centre=(el.c + el.R @ t).tolist(),
        actual=dict(zip(AXES, np.ptp((local - t) @ rot(r), axis=0).tolist())),
        shift_mm=shift.tolist(),
        t_local_mm=(t * 1000).tolist(),
        r_deg=np.degrees(r).tolist(),
        d_mm=(d * 1000).tolist(),
        d_pct=(100 * d / el.size).tolist(),
        design_plan_area_m2=float(el.mesh.area_faces[el.mesh.face_normals[:, 2] > .7].sum()),
        actual_plan_area_m2=float(actual.area_faces[actual.face_normals[:, 2] > .7].sum()),
        tilt_mm=float(tilt),
        stats={k: float(v) for k, v in stats(signed).items()},
        residual_rmse_mm=float(residual),
        built_fraction=frac,
        build_axis=AXES[el.build_axis],
        actual_z=[float(actual.bounds[0, 2]), float(actual.bounds[1, 2])],
        density_pts_m2=float(len(P) / actual.area),
        params=dict(t=t.tolist(), r=r.tolist(), d=d.tolist()),
        planes=plane_checks(mesh, actual, P, N),
    )
    return rec, actual


# ---------------------------------------------------------------------------
# Facet plane checks and label association verification
# ---------------------------------------------------------------------------

def plane_checks(design, actual, P, N, top=3):
    """Fit best-fit planes to scan points on the `top` largest design facets.

    Reports normal offset (mm) and angular tilt (deg) relative to each design plane.
    """
    _, _, _, fid = closest(actual, P, N)
    facets = sorted(zip(design.facets_area, design.facets), key=lambda x: -x[0])[:top]
    out = []
    for area, faces in facets:
        pts = P[np.isin(fid, faces)]
        if len(pts) < cfg.MIN_POINTS_EVAL:
            continue
        centre = pts.mean(0)
        # Smallest right singular vector of centred points is the fitted plane normal
        normal = np.linalg.svd(pts - centre, full_matrices=False)[2][2]
        n0 = design.face_normals[faces[0]]
        normal = normal if normal @ n0 > 0 else -normal
        out.append(dict(
            area_m2=float(area),
            offset_mm=float((centre - design.triangles[faces[0]][0]) @ n0 * 1000),
            angle_deg=float(np.degrees(np.arccos(min(1, normal @ n0)))),
        ))
    return out


def _score_association(name, candidates):
    """Classify a labelled cluster as MATCHED, AMBIGUOUS, MISMATCH, or NO_MATCH."""
    if not candidates:
        return "NO_MATCH"
    best_score, best_name = candidates[0]
    own_score = dict((n, v) for v, n in candidates).get(name, 0.0)
    if best_score < 0.2:
        return "NO_MATCH"
    if best_name != name and best_score > own_score + 0.1:
        return "MISMATCH"
    if any(n != name and v > 0.9 * max(own_score, 1e-9) for v, n in candidates):
        return "AMBIGUOUS"
    return "MATCHED"


def associate(elements, P, L, names):
    """Verify each labelled point cluster against nearby design elements via proximity score.

    Similarity score per candidate element is `mean(exp(-dist / 0.08))` on a
    subsample of up to ~50 points. Returns candidate rankings and match status.
    """
    boxes = np.array([elements[n].mesh.bounds for n in names])
    out = {}
    for i, name in enumerate(names):
        pts = P[L == i]
        if not len(pts):
            continue
        lo, hi = np.percentile(pts, [1, 99], axis=0)
        # Filter to elements whose AABB (expanded by 0.2 m) overlaps the cluster
        overlap = np.minimum(hi, boxes[:, 1] + 0.2) - np.maximum(lo, boxes[:, 0] - 0.2)
        near = np.where((overlap > 0).all(1))[0]
        sub = pts[:: max(1, len(pts) // 50)]
        cands = [
            (float(np.exp(-closest(elements[names[j]].mesh, sub)[2] / 0.08).mean()), names[j])
            for j in near
        ]
        cands.sort(key=lambda c: (-c[0], c[1] != name))
        status = _score_association(name, cands)
        method = (
            "point-to-mesh proximity" if not cands
            else "point-to-mesh proximity score (verifies the supplied segmentation label)"
        )
        out[name] = dict(
            method=method,
            candidates=[dict(id=n, score=v) for v, n in cands[:3]],
            status=status,
        )
    return out


# ---------------------------------------------------------------------------
# Full-model orchestration, project summary, and road/deck surface profiles
# ---------------------------------------------------------------------------

def analyse(elements, supports, scan_path):
    """Load/register the scan, analyse every element, check associations and dependencies.

    Returns:
        (analysis_dict, actual_meshes_dict, (P, N, L, names))
    """
    names = list(elements)
    P, N, L, reg = registration_engine.load_and_register(elements, names, scan_path)
    # Sort points once by label index so each element receives a contiguous slice
    order = np.argsort(L, kind="stable")
    P, N, L = P[order], N[order], L[order]
    bounds = np.searchsorted(L, np.arange(len(names) + 1))

    results, meshes = {}, {}
    for i, key in enumerate(names):
        s, e = bounds[i], bounds[i + 1]
        results[key], meshes[key] = analyse_element(elements[key], P[s:e], N[s:e])

    assoc = associate(elements, P, L, names)
    deps = dependents(elements, supports)
    for key, r in results.items():
        r["association"] = assoc.get(key, dict(status="NOT_OBSERVED", candidates=[], method=None))
        # Flag missing evidence when a supported superstructure element is already visible
        seen = [d for d in deps[key] if results[d]["status"] != "NOT_OBSERVED"]
        r["expected_but_not_observed"] = r["status"] == "NOT_OBSERVED" and bool(seen)
        if r["expected_but_not_observed"]:
            r["review_required"] = True
            r["reasons"].append(f"Dependent element observed: {seen[0]}")

    lo, hi = P.min(0), P.max(0)
    cloud = dict(
        points=len(P),
        unlabelled_points=int((L < 0).sum()),
        non_finite=int((~np.isfinite(P)).sum()),
        extent_m=(hi - lo).tolist(),
        rejected_outliers=int(sum(r["outlier_points"] for r in results.values())),
    )
    return dict(elements=results, registration=reg, cloud=cloud), meshes, (P, N, L, names)


def summarise(results):
    """Aggregate element counts, status distribution, volume-weighted progress, and category volumes."""
    els = list(results.values())
    vol = sum(r["planned_volume_m3"] for r in els)
    out = dict(
        elements=len(els),
        status={
            s: sum(r["status"] == s for r in els)
            for s in ("COMPLETED_OK", "DEVIATION", "IN_PROGRESS", "NOT_OBSERVED")
        },
        expected_but_not_observed=sum(r["expected_but_not_observed"] for r in els),
        volume_weighted_progress_pct=100 * sum(r["planned_volume_m3"] * r["progress_pct"] / 100 for r in els) / vol,
        categories={},
    )
    for k in sorted({r["type"] for r in els}):
        g = [r for r in els if r["type"] == k]
        pv = sum(r["planned_volume_m3"] for r in g)
        bv = sum(r["built_volume_m3"] for r in g)
        out["categories"][k] = dict(
            count=len(g),
            observed=sum(r["status"] != "NOT_OBSERVED" for r in g),
            deviation=sum(r["status"] == "DEVIATION" for r in g),
            design_m3=pv,
            actual_m3=bv,
            difference_m3=bv - pv,
            difference_pct=100 * (bv - pv) / pv,
        )
    return out


def _fit_plane(local_xyz):
    """Least-squares plane coefficients `[a, b, c]` for `z = a + b*s + c*y`."""
    design_matrix = np.column_stack((np.ones(len(local_xyz)), local_xyz[:, 0], local_xyz[:, 1]))
    return np.linalg.lstsq(design_matrix, local_xyz[:, 2], rcond=None)[0]


def _eval_plane(coeffs, local_xyz):
    """Evaluate plane `z = a + b*s + c*y` at local coordinates `local_xyz`."""
    return coeffs[0] + coeffs[1] * local_xyz[:, 0] + coeffs[2] * local_xyz[:, 1]


def surfaces(elements, results, supports, scan, station_step=5.0, kind="Pavement"):
    """Compute longitudinal chainage profiles and mid-span cross-sections for `kind` elements.

    Fits a linear surface plane `z = a + b*s + c*y` in each span's local frame to
    top-facing mesh vertices (design) and gated top-facing scan points (actual).
    Here `b * 100` is longitudinal slope (%) and `c * 100` is crossfall (%).
    """
    P, N, L, names = scan
    order = list(supports.support)
    profiles, sections = [], []

    for i, key in enumerate(names):
        el, r = elements[key], results[key]
        if el.type != kind:
            continue
        span = int(key.split("_")[0][5:])
        start = float(supports.cumulative_chord_m.iloc[span - 1])
        top_faces = el.mesh.faces[el.mesh.face_normals[:, 2] > 0.7]
        dv = (el.mesh.vertices[np.unique(top_faces)] - el.c) @ el.R
        plane_d = _fit_plane(dv)

        pts = (P[L == i][N[L == i][:, 2] > 0.7] - el.c) @ el.R
        plane_a = None
        if len(pts):
            pts = pts[np.abs(pts[:, 2] - _eval_plane(plane_d, pts)) < cfg.GATE_M]
        if len(pts) >= cfg.MIN_POINTS_EVAL:
            plane_a = _fit_plane(pts)

        half = el.size[0] / 2
        for s in np.arange(-half + 1, half - 0.5, station_step):
            near = pts[np.abs(pts[:, 0] - s) < 2.0] if len(pts) else pts
            design = float(plane_d @ [1, s, 0] + el.c[2])
            actual = float(plane_a @ [1, s, 0] + el.c[2]) if plane_a is not None and len(near) >= 10 else None
            profiles.append(dict(
                element=key,
                span=order[span - 1] + "-" + order[span],
                chainage_m=round(start + half + s, 3),
                design_z_m=design,
                actual_z_m=actual,
                difference_mm=None if actual is None else (actual - design) * 1000,
                status="NO_ACTUAL_SURFACE" if actual is None else "COMPARED",
            ))

        row = dict(
            element=key,
            chainage_m=round(start + half, 3),
            design_width_m=float(el.size[1]),
            design_crossfall_pct=float(plane_d[2] * 100),
            design_longitudinal_slope_pct=float(plane_d[1] * 100),
            actual_width_m=None,
            actual_crossfall_pct=None,
            actual_longitudinal_slope_pct=None,
            status="NO_ACTUAL_SURFACE",
        )
        if plane_a is not None:
            complete = r["status"] != "IN_PROGRESS"
            row.update(
                actual_width_m=float(el.size[1] + r["d_mm"][1] / 1000),
                actual_crossfall_pct=float(plane_a[2] * 100),
                actual_longitudinal_slope_pct=float(plane_a[1] * 100),
                status="COMPARED" if complete else "INCOMPLETE_SECTION",
            )
        sections.append(row)
    return profiles, sections
