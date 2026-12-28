"""Stage 8 quality assessment, alert generation, benchmarking, and repeatability.

Purpose:
    Implements Stage 8 verification metrics for Module 2:
      - Confidence registry schema check (no AI model is used, so scores stay None).
      - Per-element weighted quality scores and state classification
        (ACCEPTABLE / DEGRADED / INSUFFICIENT / UNVERIFIED).
      - Dataset-level quality diagnostics and completeness metrics.
      - Category/project quality aggregation with explicit denominators.
      - Deviation/missing/quality alert generation with occurrence tracking.
      - Ground-truth benchmark evaluation and release-gate check.
      - Cross-epoch repeatability comparison between two independent synthetic scans.
"""
import numpy as np

from . import config as cfg


def record_confidence(object_id, value=None, model_id=cfg.MODEL_ID, model_version=None, timestamp=None,
                      score_range=(0.0, 1.0)):
    """Record model confidence metadata while rejecting out-of-range or unattributed scores.

    Because Module 2 is purely deterministic geometry, `value` remains `None`
    and is explicitly noted as non-applicable rather than fabricated.
    """
    if value is not None:
        if not score_range[0] <= value <= score_range[1]:
            raise ValueError("Confidence outside configured range")
        if not (model_id and model_version and timestamp):
            raise ValueError("A confidence value needs model id, version and timestamp")
    return dict(
        object_id=object_id,
        confidence=value,
        model_id=model_id,
        model_version=model_version,
        timestamp=timestamp,
        note=None if value is not None else "No AI model used; no confidence exists",
    )


def state(score, missing_mandatory=False):
    """Map a numeric quality score in [0, 1] to its categorical Stage 8 state."""
    q = cfg.QUALITY
    if score is None or missing_mandatory:
        return "UNVERIFIED"
    if score >= q["acceptable"]:
        return "ACCEPTABLE"
    if score >= q["degraded"]:
        return "DEGRADED"
    return "INSUFFICIENT"


def score_element(r, registration, weights=None):
    """Compute a weighted quality score across five normalised indicators [0, 1].

    Indicators:
        coverage     - Built-surface coverage ratio (mandatory).
        density      - Point density divided by target `min_density`, capped at 1.0.
        registration - Linearly decays from 1.0 at 0 mm RMSE to 0.0 at 2x threshold (mandatory).
        residual     - Linearly decays from 1.0 at 0 mm residual to 0.0 at 45 mm.
        inlier       - Fraction of assigned points retained after clutter rejection.
    """
    q = cfg.QUALITY
    weights = weights or q["weights"]
    if abs(sum(weights.values()) - 1) > 1e-9 or min(weights.values()) < 0:
        raise ValueError("Quality weights must be non-negative and sum to 1")

    seen = r["status"] != "NOT_OBSERVED"
    ind = dict(
        coverage=r["coverage_pct"] / 100 if seen else None,
        density=min(1.0, r["density_pts_m2"] / q["min_density"]) if seen else None,
        registration=max(0.0, 1 - registration["rmse_mm"] / q["max_registration_rmse_mm"] / 2),
        residual=max(0.0, 1 - r["residual_rmse_mm"] / 45) if seen else None,
        inlier=r["inlier_ratio"] if seen else None,
    )
    missing = [k for k, v in ind.items() if v is None]
    have = {k: v for k, v in ind.items() if v is not None}
    blocked = any(k in missing for k in q["mandatory"])
    score = None if blocked else sum(weights[k] * v for k, v in have.items()) / sum(weights[k] for k in have)
    status = state(score, blocked)
    why = (
        f"missing: {', '.join(missing)}" if missing
        else f"lowest indicator {min(have, key=have.get)}={min(have.values()):.2f}"
    )
    return dict(
        score=score,
        status=status,
        indicators=ind,
        weights=weights,
        missing=missing,
        explanation=why,
        rule_version=cfg.RULE_VERSION,
    )


def dataset_quality(cloud, results, registration):
    """Evaluate whole-dataset quality across density, noise, outliers, completeness, and registration."""
    seen = [r for r in results.values() if r["status"] != "NOT_OBSERVED"]
    out = dict(
        points=cloud["points"],
        non_finite=cloud["non_finite"],
        median_density_pts_m2=float(np.median([r["density_pts_m2"] for r in seen])) if seen else 0.0,
        median_noise_mm=float(np.median([r["residual_rmse_mm"] for r in seen])) if seen else None,
        outlier_ratio=(cloud["rejected_outliers"] + cloud["unlabelled_points"]) / cloud["points"],
        extent_m=cloud["extent_m"],
        element_completeness=len(seen) / len(results),
        image_quality="NOT_APPLICABLE: no imagery supplied",
        document_quality=dict(
            revision=cfg.DESIGN["revision"],
            approval=cfg.DESIGN["approval"],
            drawings="NOT_APPLICABLE: no drawing files supplied",
        ),
    )
    if cloud["non_finite"]:
        out["state"] = "REJECTED"
    elif out["median_density_pts_m2"] < cfg.QUALITY["min_density"] / 2:
        out["state"] = "INSUFFICIENT"
    elif out["outlier_ratio"] > 0.10 or not registration["acceptable"]:
        out["state"] = "DEGRADED"
    else:
        out["state"] = "ACCEPTABLE"
    return out


def aggregate(results):
    """Aggregate element quality scores by component category and across the whole project.

    Explicitly records both total elements and scored elements so unobserved items
    remain visible in the denominator.
    """
    def roll(group):
        scores = [r["quality"]["score"] for r in group if r["quality"]["score"] is not None]
        return dict(
            elements=len(group),
            scored=len(scores),
            coverage_of_denominator=len(scores) / len(group) if group else 0,
            mean_score=float(np.mean(scores)) if scores else None,
        )

    els = list(results.values())
    return dict(
        method="unweighted mean of element scores; unobserved excluded and counted in denominator",
        project=roll(els),
        categories={k: roll([r for r in els if r["type"] == k]) for k in sorted({r["type"] for r in els})},
    )


def severity(r):
    """Assign alert/exception severity tier based on worst failed check ratio to tolerance limit."""
    if r["type"] in ("LaneLine", "EdgeLine"):
        return "LOW"
    ratios = [
        abs(c["value"]) / c["upper"]
        for c in r["checks"]
        if c["nominal_fail"] and c["value"] is not None and c["upper"]
    ]
    ratio = max(ratios or [1.0])
    if ratio > 4:
        return "CRITICAL"
    if ratio > 2:
        return "HIGH"
    return "MEDIUM"


def alerts(results, previous=()):
    """Generate actionable alerts for deviations, missing elements, and degraded quality.

    Preserves `acknowledged_by` and increments `occurrences` across repeated runs
    when an alert shares the same `element|category` key.
    """
    owner = dict(DEVIATION="Survey Engineer", MISSING="Site Engineer", QUALITY="Drone Operations Engineer")
    old = {a["key"]: a for a in previous}
    out = {}
    for k, r in results.items():
        found = []
        if r["status"] == "DEVIATION":
            found.append(("DEVIATION", severity(r), "; ".join(r["reasons"])))
        if r["expected_but_not_observed"]:
            found.append(("MISSING", "HIGH", "; ".join(r["reasons"])))
        if r["quality"]["status"] in ("DEGRADED", "INSUFFICIENT"):
            found.append(("QUALITY", "MEDIUM", r["quality"]["explanation"]))
        for kind, sev, message in found:
            key = f"{k}|{kind}"
            out[key] = dict(
                key=key,
                element=k,
                category=kind,
                severity=sev,
                message=message,
                owner=owner[kind],
                acknowledged_by=old.get(key, {}).get("acknowledged_by"),
                occurrences=old.get(key, {}).get("occurrences", 0) + 1,
            )
    return list(out.values())


def benchmark(results, manifest, scan_labels, P, elements):
    """Evaluate classification accuracy and parameter recovery against mock ground truth.

    Release gate passes when classification accuracy >= 98% and both maximum
    translation and size errors are <= 10 mm.
    """
    truth = manifest["elements"]
    ok = [truth[k]["expected_status"] == r["status"] for k, r in results.items()]
    confusion = {}
    for k, r in results.items():
        pair = f"{truth[k]['expected_status']} -> {r['status']}"
        confusion[pair] = confusion.get(pair, 0) + 1

    t_err, d_err, r_err, p_err = [], [], [], []
    for k, r in results.items():
        g = truth[k]
        if r["status"] == "NOT_OBSERVED":
            continue
        p_err.append(abs(r["progress_pct"] / 100 - g["completion"]) * 100)
        if g["scenario"] == "DEVIATION":
            t_err.append(float(np.abs(np.subtract(r["t_local_mm"], g["t_mm"])).max()))
            d_err.append(float(np.abs(np.subtract(r["d_mm"], g["d_mm"])).max()))
            r_err.append(float(np.abs(np.subtract(r["r_deg"], g["r_deg"])).max()))

    out = dict(
        classification_accuracy=float(np.mean(ok)),
        confusion=confusion,
        max_translation_error_mm=max(t_err),
        max_size_error_mm=max(d_err),
        max_rotation_error_deg=max(r_err),
        mean_progress_error_pct=float(np.mean(p_err)),
        max_progress_error_pct=max(p_err),
    )
    out["release_gate"] = (
        "PASS"
        if (out["classification_accuracy"] >= 0.98 and out["max_translation_error_mm"] <= 10
            and out["max_size_error_mm"] <= 10)
        else "FAIL"
    )
    return out


def repeatability(a, b):
    """Compare results from two independent scan epochs of the same construction state."""
    conflicts, shift, size = [], [], []
    for k, r in a.items():
        s = b[k]
        if r["status"] != s["status"]:
            conflicts.append(dict(element=k, first=r["status"], second=s["status"]))
        if r["status"] != "NOT_OBSERVED" and s["status"] != "NOT_OBSERVED":
            shift.append(float(np.linalg.norm(np.subtract(r["shift_mm"], s["shift_mm"]))))
            size.append(float(np.abs(np.subtract(r["d_mm"], s["d_mm"])).max()))
    return dict(
        compared=len(shift),
        status_conflicts=conflicts,
        shift_difference_p95_mm=float(np.percentile(shift, 95)),
        size_difference_p95_mm=float(np.percentile(size, 95)),
    )
