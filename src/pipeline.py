"""End-to-end orchestration pipeline for one planned baseline and one actual LiDAR scan.

Purpose:
    Coordinates all Module 2 verification stages in order:
      1. Load & validate planned baseline (`schema_loader.load`).
      2. Register scan, fit elements, compute deviations & progress (`deviation_analyzer.analyse`).
      3. Score element/dataset quality, confidence metadata, and alerts (`score_and_alert`).
      4. Optionally benchmark against mock ground truth and run a repeat epoch (`run_benchmark`).
      5. Write ONLY the 5 required outputs to `cfg.OUT`:
         - `alerts.json`
         - `deviation_metrics.json`
         - `element_deviations.csv`
         - `superimposition_report.xlsx`
         - `superimposition_visual.glb`
      6. Remove any other leftover files/folders in `cfg.OUT` and print console summary.
"""
import csv
import json
import shutil
import tempfile
import time
from pathlib import Path

from . import config as cfg
from . import excel_reporter, glb_exporter, quality, review
from .deviation_analyzer import analyse, summarise
from .mock_lidar_generator import generate
from .schema_loader import load

# Strict allow-list of files permitted inside cfg.OUT after every pipeline run
ALLOWED_OUTPUTS = frozenset({
    "alerts.json",
    "deviation_metrics.json",
    "element_deviations.csv",
    "superimposition_report.xlsx",
    "superimposition_visual.glb",
})


# ---------------------------------------------------------------------------
# Generic output writers and console summary table
# ---------------------------------------------------------------------------

def dump(name, obj):
    """Write `obj` as indented JSON inside `cfg.OUT/<name>`."""
    (cfg.OUT / name).write_text(json.dumps(obj, indent=1, default=float))


def table(name, rows):
    """Write a non-empty list of equal-schema dicts to `cfg.OUT/<name>` as CSV."""
    if rows:
        with (cfg.OUT / name).open("w", newline="") as f:
            writer = csv.DictWriter(f, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def console(summary, results):
    """Print a compact per-component status and volume-weighted progress table."""
    print("\n" + "-" * 74)
    print(f"{'Component':<12}{'Total':>7}{'OK':>7}{'Deviation':>11}{'In progress':>13}{'Not seen':>10}{'Progress':>11}")
    print("-" * 74)
    for kind in sorted(summary["categories"]) + [None]:
        group = [r for r in results.values() if kind in (None, r["type"])]
        count = lambda status: sum(r["status"] == status for r in group)
        vol = sum(r["planned_volume_m3"] for r in group)
        done = sum(r["planned_volume_m3"] * r["progress_pct"] for r in group) / vol if vol else 0.0
        print(
            f"{kind or 'ALL':<12}{len(group):>7}{count('COMPLETED_OK'):>7}{count('DEVIATION'):>11}"
            f"{count('IN_PROGRESS'):>13}{count('NOT_OBSERVED'):>10}{done:>10.1f}%"
        )
    print("-" * 74)
    print(f"Progress is volume-weighted. Expected but missing: {summary['expected_but_not_observed']}")


# ---------------------------------------------------------------------------
# Modular pipeline stage helpers
# ---------------------------------------------------------------------------

def score_and_alert(results, reg, log):
    """Attach Stage 8 quality scores/confidence entries and reconcile alert acknowledgements."""
    for key, r in results.items():
        r["quality"] = quality.score_element(r, reg)
        r["confidence"] = quality.record_confidence(key)

    alerts_path = cfg.OUT / "alerts.json"
    old_alerts = json.loads(alerts_path.read_text()) if alerts_path.exists() else []
    alert_list = quality.alerts(results, old_alerts)
    for alert in alert_list:
        for entry in log:
            if entry["action"] == "ack" and entry["element"] == alert["element"]:
                alert["acknowledged_by"] = entry["reviewer"]
    return alert_list


def run_benchmark(actual, elements, supports, results, scan, repeat, say):
    """Run optional ground-truth benchmarking and second-epoch repeatability test.

    Only executes when `<actual>.ground_truth.json` exists and matches all element IDs.
    """
    truth_file = actual.with_suffix(".ground_truth.json")
    if not truth_file.exists():
        return None, None
    truth = json.loads(truth_file.read_text())
    if set(truth["elements"]) != set(results):
        return None, None

    bench = quality.benchmark(results, truth, scan[2], scan[0], elements)
    repeat_result = None
    if repeat:
        say("Second mock epoch for repeatability")
        with tempfile.TemporaryDirectory() as tmp:
            epoch = Path(tmp) / "repeat.csv"
            generate(elements, supports, epoch, seed=cfg.SEED + 1)
            second = analyse(elements, supports, epoch)[0]["elements"]
        repeat_result = quality.repeatability(results, second)
    return bench, repeat_result


def write_tabular_outputs(results, log, project, alert_list):
    """Persist only the required JSON/CSV outputs (`deviation_metrics.json`, `alerts.json`, `element_deviations.csv`)."""
    dump("deviation_metrics.json", dict(project=project, elements=results))
    dump("alerts.json", alert_list)
    table("element_deviations.csv", [
        dict(
            element_id=k,
            type=r["type"],
            status=r["status"],
            progress_pct=round(r["progress_pct"], 2),
            coverage_pct=round(r["coverage_pct"], 1),
            tolerance_result=r["tolerance_result"],
            **{f"d{a}_mm": round(r["shift_mm"][i], 1) if "shift_mm" in r else "" for i, a in enumerate("XYZ")},
            **{m: round(r["stats"][m], 2) if r["stats"] else "" for m in ("mean_mm", "rmse_mm", "max_abs_p995_mm")},
            review_status=next((e["action"] for e in reversed(log) if e["element"] == k), "PENDING"),
            design_revision=cfg.DESIGN["revision"],
            rule_version=cfg.RULE_VERSION,
        )
        for k, r in results.items()
    ])


def export_visuals_and_report(elements, results, meshes, reg, supports, log, say):
    """Export only the main superimposition GLB and the 10-sheet Excel workbook."""
    say("Exporting GLB file")
    glb_exporter.export(elements, results, meshes, cfg.OUT / "superimposition_visual.glb")
    say("Writing workbook")
    return excel_reporter.build(elements, results, reg, supports, log, cfg.OUT / "superimposition_report.xlsx")


def enforce_output_allowlist():
    """Remove any file or subfolder in `cfg.OUT` not in `ALLOWED_OUTPUTS`."""
    for entry in cfg.OUT.iterdir():
        if entry.name in ALLOWED_OUTPUTS:
            continue
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()


# ---------------------------------------------------------------------------
# Public pipeline entry point
# ---------------------------------------------------------------------------

def run(planned, actual, repeat=True):
    """Execute the full Module 2 verification pipeline and return project summary metrics."""
    start = time.time()
    say = lambda m: print(f"[{time.time() - start:6.1f}s] {m}", flush=True)
    cfg.OUT.mkdir(parents=True, exist_ok=True)
    actual = Path(actual)

    # 1. Design baseline loading & validation
    elements, supports, meta = load(planned)
    say(f"Planned: {meta['elements']} elements. Warnings: {meta['warnings']}")

    # 2. Scan registration & element deviation analysis
    analysis, meshes, scan = analyse(elements, supports, actual)
    results, reg = analysis["elements"], analysis["registration"]
    say(f"Analysed {analysis['cloud']['points']:,} points; {reg['labels']}")

    # 3. Quality scoring, confidence registry, review log, and alerts
    log = review.read()
    alert_list = score_and_alert(results, reg, log)

    # 4. Optional ground-truth benchmark and repeatability epoch
    bench, repeat_result = run_benchmark(actual, elements, supports, results, scan, repeat, say)

    # 5. Summary aggregation & required JSON/CSV export
    summary = summarise(results)
    project = dict(
        summary=summary,
        dataset_quality=quality.dataset_quality(analysis["cloud"], results, reg),
        quality=quality.aggregate(results),
        registration=reg,
        benchmark=bench,
        repeatability=repeat_result,
        alerts=len(alert_list),
    )
    write_tabular_outputs(results, log, project, alert_list)

    # 6. Required 3D GLB & Excel report export
    export_visuals_and_report(elements, results, meshes, reg, supports, log, say)

    # 7. Keep only the 5 allowed output files in cfg.OUT and print summary
    enforce_output_allowlist()
    console(summary, results)
    if bench:
        say(f"Benchmark against mock ground truth: {bench['classification_accuracy']:.1%} ({bench['release_gate']})")
    return project
