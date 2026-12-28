"""Stage 7-8 requirements traceability matrix generator.

Purpose:
    Maps every Stage 7 (40 stories) and Stage 8 (40 stories) requirement from
    `templates/3D_engine_Jainitha.xlsx` (or cached `stage7_8_stories.json`) to
    the implementing source module, its honest implementation status
    (`IMPLEMENTED`, `PARTIAL`, or `NOT_APPLICABLE`), the automated check outcome
    from `checks.run_checks()`, and any required manual engineering sign-off.
    Writes `output/stage_7_8_traceability.md`.
"""
import json

import openpyxl

from . import config as cfg
from .checks import run_checks

# Status labels and shorthand names for readability in the matrix tables below
I, P, N = "IMPLEMENTED", "PARTIAL", "NOT_APPLICABLE"
DL, DA, Q, R, G, RV, RUN = (
    "schema_loader.py", "deviation_analyzer.py", "quality.py",
    "excel_reporter.py", "glb_exporter.py", "review.py", "pipeline.py",
)
XL = "superimposition_report.xlsx"
JR = "deviation_metrics.json"
PS = "deviation_metrics.json"
GLB = "superimposition_visual.glb"

# Stage 7 traceability entries: (status, module/function, artifact, caveat note)
S7 = [
    (I, f"{DL}::load, select_revision", "runs/*/run_record.json", "Unapproved Module 1 geometry is used only via explicit flag"),
    (I, f"{DL}::features", "design_features.json", ""),
    (P, "config.py REQUIREMENT", "design_features.json", "Static table by element type; no engineering requirement source"),
    (I, f"{DL}::load", "runs/*/run_record.json", ""),
    (I, f"{DL}::select_revision", "runs/*/run_record.json", "Only one real revision exists"),
    (I, f"{DL}::load (warnings)", "runs/*/run_record.json", "CRS and vertical datum flagged UNCONFIRMED"),
    (I, "registration_engine.py::register", PS, "Scan file is never modified"),
    (I, "registration_engine.py::register", PS, ""),
    (P, "registration_engine.py::register", PS, "RMSE and bad-control-point screening; no localised misalignment test"),
    (P, f"{G}::export; {RV}", f"{GLB}; audit_log.jsonl", "No interactive UI or manual alignment correction"),
    (P, f"{DA}::associate", JR, "Verifies labels from the simulator; does not segment a raw cloud"),
    (I, f"{DA}::analyse_element", f"{XL} sheet 03", "Envelope length, width, height"),
    (P, f"{DA}::plane_checks, fit", JR, "Planes and element solids; no separate line or circle primitives"),
    (I, f"{DA}::fit", JR, ""),
    (P, f"{G}::export; {RV}", f"{GLB}; {XL}", "Corrections are logged, not applied to the mapping"),
    (I, f"{DA}::analyse_element (signed)", JR, "Sign: positive is outside the design solid"),
    (I, "geometry.py::closest", JR, "Scan points to design triangles with normal gating"),
    (P, f"{DA}::analyse_element", JR, "Offsets, tilt, yaw; endpoint differences not listed separately"),
    (I, f"{DA}::analyse_element (d_mm, d_pct)", JR, ""),
    (I, f"{DA}::analyse_element.stats", JR, ""),
    (I, f"{DA}::surfaces", "profiles_pavement.csv", ""),
    (I, f"{DA}::surfaces", "profiles_pavement.csv; profiles_deck.csv", "Chainage from support chords"),
    (P, f"{DA}::surfaces", "cross_sections_*.csv", "Mid-span plane fit; no full section polyline"),
    (I, f"{DA}::surfaces", "cross_sections_*.csv", "Single plane per span"),
    (I, f"{G}::export_heatmap", "deviation_heatmap.glb + legend png", ""),
    (I, f"{DA}::analyse_element (plan area)", JR, ""),
    (I, f"{DA}::summarise", PS, ""),
    (P, f"{DA}::summarise", PS, "Layer volume only; 50 mm wear-layer thickness not evaluated"),
    (I, f"{DA}::surfaces, analyse_element", JR, ""),
    (I, f"{DA}::summarise", PS, ""),
    (P, "config.py TOLERANCES", XL, "Illustrative values; no approved specification or clause"),
    (I, f"{DA}::decide", JR, "Asymmetric limits supported"),
    (I, f"{DA}::decide", JR, ""),
    (I, f"{DA}::decide", JR, ""),
    (I, f"{R}::build; {RV}::record", f"{XL}; audit_log.jsonl", ""),
    (P, f"{G}::export", GLB, "Values are node metadata, not on-model text"),
    (I, f"{RV}::record", "audit_log.jsonl", ""),
    (P, f"{RV}; {RUN}", "runs/*; audit_log.jsonl", "History preserved; mapping correction does not recompute"),
    (I, f"{RUN}::main (run record)", "runs/*/run_record.json", ""),
    (I, f"{RUN}::main", "element_deviations.csv; " + JR, ""),
]

# Stage 8 traceability entries (AI-specific stories are marked NOT_APPLICABLE)
NA_AI = "No AI model is used"
S8 = [
    (N, f"{Q}::record_confidence", JR, NA_AI + "; schema and range check only"),
    (N, "-", "-", NA_AI),
    (N, "-", "-", NA_AI + "; labels are simulated"),
    (I, f"{DA}::associate", JR, "Scores are similarity, not probability"),
    (N, "-", "-", NA_AI + "; nothing to calibrate"),
    (I, f"{Q}::dataset_quality", PS, ""),
    (N, f"{Q}::dataset_quality", PS, "No imagery supplied"),
    (I, f"{DA}::register; {Q}::dataset_quality", PS, ""),
    (N, f"{Q}::dataset_quality", PS, "No drawing files supplied"),
    (I, f"{Q}::dataset_quality", PS, ""),
    (P, f"{Q}::benchmark", PS, "Status and progress benchmarked; point-level segmentation metrics not computed"),
    (P, f"{DA}::coverage", JR, "Surface coverage only; occlusion is not simulated"),
    (I, f"{DA}::analyse_element", JR, ""),
    (I, f"{Q}::repeatability", PS, "Two synthetic epochs"),
    (P, f"{G}::export_heatmap", "deviation_heatmap.glb; mock_scan.ply", "No combined viewer"),
    (I, f"{Q}::benchmark", PS, "Reference is the ground-truth manifest"),
    (I, f"{DA}::fit (covariance)", JR, ""),
    (I, f"{Q}::repeatability", PS, ""),
    (P, f"{DA}::analyse_element", JR, "Partial and thin elements flagged; occlusion not modelled"),
    (I, f"{Q}::state, score_element", JR, ""),
    (I, f"{DA}::associate", JR, ""),
    (P, "registration_engine.py::register", PS, "Residuals only; no overlap or stability analysis"),
    (I, f"{Q}::score_element", JR, ""),
    (I, f"{DA}::decide", JR, ""),
    (I, f"{R}::build", XL, ""),
    (I, f"{DA}::coverage", f"{XL} sheets 05, 08", ""),
    (N, "-", "-", "One merged synthetic cloud; no viewpoints"),
    (I, f"{R}::build", f"{XL} sheets 02, 03, 08", ""),
    (P, f"{Q}::repeatability", PS, "Cross-epoch status conflicts only"),
    (I, f"{R}::build", f"{XL} sheets 08, 09", ""),
    (I, f"{Q}::score_element", JR, ""),
    (I, f"{Q}::aggregate", PS, ""),
    (I, f"{Q}::aggregate", PS, ""),
    (I, f"config.py QUALITY; {Q}::score_element", JR, ""),
    (I, f"{Q}::score_element", JR, ""),
    (I, f"{RUN}::main", "quality_history.csv", ""),
    (P, f"{RUN}::main", "quality_history.csv", "Compares with first run; no model"),
    (I, f"{Q}::alerts; {RV} ack", "alerts.json", "No external notification delivery"),
    (P, f"{Q}::benchmark (release_gate)", PS, "No human release approval step"),
    (I, f"{RUN}::main", "runs/*", ""),
]

# Stories requiring formal human sign-off or approved specification documents
SIGN_OFF = {
    "AEI-S7-US-001": "approved design revision",
    "AEI-S7-US-010": "alignment approval",
    "AEI-S7-US-015": "reviewer correction of mapping",
    "AEI-S7-US-031": "approved tolerance clauses",
    "AEI-S7-US-035": "reviewer override decision",
    "AEI-S7-US-037": "engineer approve/reject",
    "AEI-S8-US-039": "release approval",
}


def read_stories(path):
    """Extract Stage 7-8 story IDs and requirement descriptions from the source Excel sheet."""
    ws = openpyxl.load_workbook(path, data_only=True).active
    out = []
    for row in ws.iter_rows():
        sid = str(row[5].value or "").strip()
        if sid.startswith(("AEI-S7-US", "AEI-S8-US")):
            out.append(dict(id=sid, story=str(row[6].value or "").strip()))
    return out


def write():
    """Generate `output/stage_7_8_traceability.md` and return status count summary."""
    stories = json.loads((cfg.ROOT / "templates" / "stage7_8_stories.json").read_text())
    if cfg.STORIES.exists():
        stories = read_stories(cfg.STORIES)  # Prefer live workbook text when available

    evidence = run_checks()
    lines = [
        "# Stage 7-8 traceability",
        "",
        "Evidence is one basic automated check per story, not the workbook's TC test cases.",
        "",
        "| Story ID | Stage | Requirement | Module/File | Status | Verification Evidence |",
        "|---|---|---|---|---|---|",
    ]
    counts = {}
    for story, (status, code, artifact, note) in zip(stories, S7 + S8, strict=True):
        counts[status] = counts.get(status, 0) + 1
        sid = story["id"]
        proof = f"{evidence.get(sid, 'no check')}: {artifact}" + (f". {note}" if note else "")
        if sid in SIGN_OFF:
            proof += f". **MANUAL SIGN-OFF REQUIRED: {SIGN_OFF[sid]}**"
        lines.append(f"| {sid} | {sid[5]} | {story['story']} | {code} | {status} | {proof} |".replace("\n", " "))

    (cfg.OUT / "stage_7_8_traceability.md").write_text("\n".join(lines) + "\n")
    counts["check_failures"] = sum(v.startswith("FAIL") for v in evidence.values())
    return counts
