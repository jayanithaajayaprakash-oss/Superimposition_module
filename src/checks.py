"""Automated sanity checks for Stage 7 and Stage 8 user stories.

Purpose:
    Executes one concise verification check per IMPLEMENTED or PARTIAL story
    against the latest outputs in `cfg.OUT` and a few isolated unit scenarios
    (revision governance, Kabsch outlier screening, hash-chain tamper detection).
    Results feed directly into `traceability.py` to build `stage_7_8_traceability.md`.

Note:
    These are baseline smoke checks, not full replacements for formal workbook TCs.
"""
import csv
import json
import tempfile
from pathlib import Path

import openpyxl

from . import config as cfg
from . import quality, review
from .deviation_analyzer import decide
from .registration_engine import register
from .schema_loader import load, select_revision


def outcome(fn):
    """Execute check callable `fn` and translate result to PASS / FAIL / NOT RUN."""
    try:
        value = fn()
    except Exception as error:
        return f"FAIL ({type(error).__name__})"
    return "NOT RUN (needs mock ground truth)" if value is None else "PASS" if value else "FAIL"


def _raises(fn):
    """Return True if calling `fn()` raises ValueError or FileNotFoundError."""
    try:
        fn()
    except (ValueError, FileNotFoundError):
        return True
    return False


def _setup_audit_probe(tmp):
    """Create a temporary hash-chained review log and return (log_ok, tamper_detected_fn)."""
    log_path = tmp / "log.jsonl"
    review.record("approve", "P1_Pier", "tester", path=log_path)
    review.record("override", "P1_Pier", "tester", "why", "DEVIATION", path=log_path)
    log_ok = review.verify_chain(log_path) and _raises(
        lambda: review.record("reject", "P1_Pier", "tester", path=log_path)
    )

    def audit_tamper():
        log_path.write_text(log_path.read_text().replace("why", "changed"))
        return not review.verify_chain(log_path)

    return log_ok, audit_tamper


def _stage7_checks(ctx):
    """Return dict mapping Stage 7 story number (1..40) to its verification callable."""
    C = ctx["C"]
    res, proj, feats, run = ctx["res"], ctx["proj"], ctx["feats"], ctx["run"]
    seen, col, has = ctx["seen"], ctx["col"], ctx["has"]
    all_seen, control, rev, tmp = ctx["all_seen"], ctx["control"], ctx["rev"], ctx["tmp"]
    log_ok, audit_tamper = ctx["log_ok"], ctx["audit_tamper"]

    return {
        1: lambda: _raises(lambda: select_revision([rev("a", "UNAPPROVED")], "2026-12-26"))
        and _raises(lambda: select_revision([rev("a", "SUPERSEDED")], "2026-12-26", True)),  # Reject unapproved/superseded
        2: lambda: len(feats) == len(res) and all(f["centreline_start"] and f["surface_groups"] for f in feats),
        3: lambda: {f["requirement"] for f in feats} == {"REQUIRED", "CONDITIONAL"},
        4: lambda: not run["baseline"]["issues"] and _raises(lambda: load(tmp / "none.csv")),
        5: lambda: select_revision([rev(1, "APPROVED"), rev(2, "APPROVED", "2026-06-01"), rev(3, "UNAPPROVED", "2026-07-01")],
                                   "2026-12-26")["revision"] == 2
        and select_revision([rev(1, "APPROVED"), rev(2, "APPROVED", "2026-06-01")], "2026-03-01")["revision"] == 1,
        6: lambda: any("crs" in w for w in run["baseline"]["warnings"]),
        7: lambda: register(control)[2]["round_trip_error_mm"] < 0.01,        # Rigid transform invertibility
        8: lambda: _raises(lambda: register(control[:2])) and len(register(control)[2]["residuals_mm"]) == 5,
        9: lambda: register([dict(control[0], scan=[v + 2 for v in control[0]["scan"]])] + control[1:])[2]["used"] < len(control),
        10: lambda: has("superimposition_visual.glb") and "rotation" in proj["registration"],
        11: lambda: all_seen(lambda r: r["association"]["candidates"]),
        12: lambda: all_seen(lambda r: set(r["actual"]) == {"length", "width", "height"}),
        13: lambda: any(r["planes"] for r in seen.values()),
        14: lambda: all_seen(lambda r: len(r["r_deg"]) == 3 and len(r["shift_mm"]) == 3),
        15: lambda: has("superimposition_visual.glb") and log_ok,
        16: lambda: all_seen(lambda r: r["stats"]["min_mm"] <= r["stats"]["max_mm"]),
        17: lambda: all_seen(lambda r: r["stats"]["rmse_mm"] >= 0),
        18: lambda: all_seen(lambda r: "tilt_mm" in r and len(r["t_local_mm"]) == 3),
        19: lambda: all_seen(lambda r: len(r["d_pct"]) == 3),
        20: lambda: all_seen(lambda r: {"min_mm", "max_mm", "mean_mm", "median_mm", "std_mm", "rmse_mm", "p95_abs_mm"} <= set(r["stats"])),
        21: lambda: any(r["status"] == "COMPARED" for r in C("profiles_pavement.csv")),
        22: lambda: all(r["chainage_m"] for r in C("profiles_deck.csv")),
        23: lambda: any(r["actual_width_m"] for r in C("cross_sections_pavement.csv")),
        24: lambda: any(r["actual_crossfall_pct"] for r in C("cross_sections_deck.csv")),
        25: lambda: has("deviation_heatmap.glb", "deviation_heatmap_legend.png"),
        26: lambda: all_seen(lambda r: r["design_plan_area_m2"] >= 0 and r["actual_plan_area_m2"] >= 0),
        27: lambda: all("difference_pct" in c for c in proj["summary"]["categories"].values()),
        28: lambda: "Pavement" in proj["summary"]["categories"],
        29: lambda: all_seen(lambda r: r["actual"]["length"] > 0),
        30: lambda: abs(sum(c["count"] for c in proj["summary"]["categories"].values()) - len(res)) == 0,
        31: lambda: all(t["dim_lower_mm"] < t["dim_upper_mm"] for t in cfg.TOLERANCES.values()),
        32: lambda: decide(18, -10, 20, 1) == "WITHIN_TOLERANCE" and decide(-18, -10, 20, 1) == "OUT_OF_TOLERANCE",
        33: lambda: decide(None, 0, 1, 0) == "NOT_EVALUATED" and decide(10, -10, 10, 2) == "REVIEW_REQUIRED",
        34: lambda: all_seen(lambda r: all(c["uncertainty"] > 0 for c in r["checks"])),
        35: lambda: len(col("06 Validation Report", 7)) > 0 and log_ok,
        36: lambda: has("superimposition_visual.glb"),
        37: lambda: log_ok,
        38: lambda: audit_tamper() and len(list(cfg.OUT.glob("runs/*"))) >= 1,
        39: lambda: run["baseline"]["sha256"] and run["scan_sha256"] and run["tolerances"] and run["transformation"],
        40: lambda: len(C("element_deviations.csv")) == len(res) and "review_status" in C("element_deviations.csv")[0],
    }


def _stage8_checks(ctx):
    """Return dict mapping Stage 8 story number (4..40) to its verification callable."""
    J, C = ctx["J"], ctx["C"]
    res, proj, seen, col, has = ctx["res"], ctx["proj"], ctx["seen"], ctx["col"], ctx["has"]
    all_seen = ctx["all_seen"]

    return {
        4: lambda: all_seen(lambda r: r["association"]["status"] in ("MATCHED", "AMBIGUOUS", "MISMATCH", "NO_MATCH")),
        6: lambda: proj["dataset_quality"]["non_finite"] == 0 and proj["dataset_quality"]["median_density_pts_m2"] > 0,
        8: lambda: proj["registration"]["rmse_mm"] < cfg.QUALITY["max_registration_rmse_mm"],
        10: lambda: proj["dataset_quality"]["state"] in ("ACCEPTABLE", "DEGRADED", "INSUFFICIENT", "REJECTED"),
        11: lambda: None if not proj["benchmark"] else proj["benchmark"]["classification_accuracy"] >= 0.98,
        12: lambda: all_seen(lambda r: 0 <= r["coverage_pct"] <= 100),
        13: lambda: all_seen(lambda r: r["residual_rmse_mm"] >= 0 and r["inlier_ratio"] > 0),
        14: lambda: None if not proj["repeatability"] else proj["repeatability"]["compared"] > 0,
        15: lambda: has("deviation_heatmap.glb"),
        16: lambda: None if not proj["benchmark"] else proj["benchmark"]["max_translation_error_mm"] <= 10 and proj["benchmark"]["max_size_error_mm"] <= 10,
        17: lambda: all_seen(lambda r: all(c["uncertainty"] >= cfg.REGISTRATION_U_M for c in r["checks"])),
        18: lambda: None if not proj["repeatability"] else proj["repeatability"]["shift_difference_p95_mm"] < 10,
        19: lambda: any("built extent" in x for r in seen.values() for x in r["reasons"]),
        20: lambda: quality.state(None) == "UNVERIFIED" and quality.state(0.5) == "INSUFFICIENT"
        and quality.state(0.7) == "DEGRADED" and quality.state(0.9) == "ACCEPTABLE",
        21: lambda: all_seen(lambda r: r["association"]["status"]),
        22: lambda: proj["registration"]["acceptable"],
        23: lambda: all(r["quality"]["score"] is None for r in res.values() if r["status"] == "NOT_OBSERVED"),
        24: lambda: all(r["quality"]["rule_version"] == cfg.RULE_VERSION for r in res.values()),
        25: lambda: len(col("05 Element Assessment", 3)) == len(res),
        26: lambda: len(col("08 Survey Evidence", 0)) == len(seen),
        28: lambda: set(col("08 Survey Evidence", 5)) == set(seen) and set(seen) <= set(col("03 Design vs Actual", 3)),
        29: lambda: None if not proj["repeatability"] else isinstance(proj["repeatability"]["status_conflicts"], list),
        30: lambda: len(col("09 Exception & Review", 0)) > 0,
        31: lambda: all_seen(lambda r: r["quality"]["indicators"] and r["quality"]["explanation"]),
        32: lambda: len(proj["quality"]["categories"]) > 5,
        33: lambda: proj["quality"]["project"]["elements"] == len(res),
        34: lambda: _raises(lambda: quality.score_element(next(iter(seen.values())), proj["registration"], {"coverage": 2.0})),
        35: lambda: all_seen(lambda r: r["quality"]["weights"]),
        36: lambda: len(C("quality_history.csv")) >= 1,
        37: lambda: "degraded" in C("quality_history.csv")[0],
        38: lambda: {a["severity"] for a in J("alerts.json")} <= {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
        and all(a["owner"] for a in J("alerts.json")),
        39: lambda: None if not proj["benchmark"] else proj["benchmark"]["release_gate"] == "PASS",
        40: lambda: all((p.parent / "deviation_metrics.json").exists() for p in cfg.OUT.glob("runs/*/run_record.json")),
    }


def run_checks():
    """Load latest pipeline artifacts and run all Stage 7 and Stage 8 checks."""
    J = lambda n: json.loads((cfg.OUT / n).read_text())
    C = lambda n: list(csv.DictReader((cfg.OUT / n).open()))
    metrics = J("deviation_metrics.json")
    res, proj, feats = metrics["elements"], metrics["project"], J("design_features.json")
    run = json.loads(sorted(cfg.OUT.glob("runs/*/run_record.json"))[-1].read_text())
    wb = openpyxl.load_workbook(cfg.OUT / "superimposition_report.xlsx", read_only=True)
    col = lambda sheet, i: [r[i] for r in wb[sheet].iter_rows(min_row=8, values_only=True) if len(r) > i and r[i]]
    seen = {k: r for k, r in res.items() if r["status"] != "NOT_OBSERVED"}
    control = [
        dict(id=f"C{i}", design=p, scan=[p[0] + .1, p[1], p[2]])
        for i, p in enumerate([[0, 0, 0], [50, 0, 1], [0, 60, 2], [40, 80, 0], [10, 30, 5]])
    ]
    tmp = Path(tempfile.mkdtemp())
    log_ok, audit_tamper = _setup_audit_probe(tmp)

    ctx = dict(
        J=J, C=C, res=res, proj=proj, feats=feats, run=run, seen=seen, col=col,
        all_seen=lambda f: all(f(r) for r in seen.values()),
        has=lambda *names: all((cfg.OUT / n).stat().st_size > 0 for n in names),
        control=control,
        rev=lambda d, a, e="2026-01-01": dict(revision=d, approval=a, effective=e),
        tmp=tmp,
        log_ok=log_ok,
        audit_tamper=audit_tamper,
    )
    stage_groups = ((7, _stage7_checks(ctx)), (8, _stage8_checks(ctx)))
    return {f"AEI-S{stage}-US-{n:03d}": outcome(fn) for stage, group in stage_groups for n, fn in group.items()}
