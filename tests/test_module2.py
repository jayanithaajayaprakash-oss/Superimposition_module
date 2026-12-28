"""End-to-end and unit test suite for Module 2 flyover verification.

Purpose:
    Verifies CLI prompting/validation, geometric deviation recovery accuracy,
    graceful handling of unobserved elements, Excel status colouring & formulas,
    and GLB binary structure, opacity, and material legends using a compact
    subset of the planned baseline (`A1`, `P1`, `P2`, `P4`, `SPAN-01`, `SPAN-02`).

Run with:
    pytest -q   (takes roughly 1 minute on the sliced fixture)
"""
import builtins
import json
import struct

import numpy as np
import openpyxl
import pandas as pd
import pytest
import trimesh

from src import cli, config as cfg, pipeline
from src.deviation_analyzer import analyse_element
from src.mock_lidar_generator import generate, sample
from src.schema_loader import load

PLANNED = cfg.ROOT / "input" / "planned_3dvertices.csv"


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """Build a small sliced baseline, generate mock LiDAR, and run the full pipeline once."""
    tmp = tmp_path_factory.mktemp("m2")
    for name in ("planned_3dvertices.csv", "triangles.csv", "support_centres.csv"):
        f = pd.read_csv(cfg.ROOT / "input" / name, encoding="utf-8-sig")
        key = f.support if name == "support_centres.csv" else f.element
        # Keep only a representative 2-span slice so tests finish quickly
        keep = key.str.match(r"^(A1|P1|P2|P4|SPAN-01|SPAN-02)(_|$)")
        f[keep].to_csv(tmp / name, index=False)

    els, sup, _ = load(tmp / "planned_3dvertices.csv")
    generate(els, sup, tmp / "actual.csv")
    old, cfg.OUT = cfg.OUT, tmp / "out"
    project = pipeline.run(tmp / "planned_3dvertices.csv", tmp / "actual.csv", repeat=False)
    yield tmp, project
    cfg.OUT = old


def test_cli_asks_for_exactly_two_files(monkeypatch, tmp_path):
    """CLI must prompt only for the planned file and actual scan, accepting defaults."""
    prompts, seen = [], {}
    monkeypatch.setattr(builtins, "input", lambda p="": prompts.append(p) or "")
    monkeypatch.setattr(cli, "check_planned", lambda p: None)
    monkeypatch.setattr(cli, "check_actual", lambda p: None)
    monkeypatch.setattr(cli, "DEFAULT_ACTUAL", PLANNED)
    monkeypatch.setattr(pipeline, "run", lambda planned, actual, repeat: seen.update(p=planned, a=actual))
    old = cfg.OUT
    cli.main(["--output", str(tmp_path)])
    cfg.OUT = old
    assert len(prompts) == 2 and seen["p"] == PLANNED


def test_cli_rejects_bad_path(monkeypatch):
    """CLI file prompt must exit cleanly after repeated invalid file paths."""
    monkeypatch.setattr(builtins, "input", lambda p="": "nothing.csv")
    with pytest.raises(SystemExit):
        cli.ask("x", PLANNED, lambda p: None)


@pytest.mark.parametrize("shift_mm, status", [(0, "COMPLETED_OK"), (80, "DEVIATION")])
def test_deviation_math(shift_mm, status):
    """Gauss-Newton fit must recover a known transverse shift within +/- 4 mm under noise."""
    el = load(PLANNED)[0]["P1_Pier"]
    rng = np.random.default_rng(1)
    pts, nrm = sample(el.mesh, rng)
    # Shift along local width axis (R[:, 1]) and add 5 mm Gaussian scan noise
    pts = pts + el.R[:, 1] * shift_mm / 1000 + rng.normal(0, 0.005, pts.shape)
    r, _ = analyse_element(el, pts, nrm)
    assert r["status"] == status
    assert r["t_local_mm"][1] == pytest.approx(shift_mm, abs=4)


def test_no_points_is_safe():
    """Elements with zero scan points must report NOT_OBSERVED and 0% progress safely."""
    el = load(PLANNED)[0]["P1_Pier"]
    r, mesh = analyse_element(el, np.empty((0, 3)), np.empty((0, 3)))
    assert mesh is None and r["status"] == "NOT_OBSERVED" and r["progress_pct"] == 0


def test_excel_colours_and_formulas(run):
    """Workbook must keep 10 sheets, live formulas on sheet 03, and exact status fills on sheet 06."""
    tmp, _ = run
    wb = openpyxl.load_workbook(tmp / "out" / "superimposition_report.xlsx")
    metrics = json.loads((tmp / "out" / "deviation_metrics.json").read_text())["elements"]
    ws = wb["06 Validation Report"]
    checked = set()
    for row in ws.iter_rows(min_row=8):
        r = metrics.get(row[3].value)
        if r and r["status"] in cfg.EXCEL_FILLS:
            assert row[0].fill.fgColor.rgb.endswith(cfg.EXCEL_FILLS[r["status"]])
            checked.add(r["status"])
    assert {"COMPLETED_OK", "DEVIATION", "IN_PROGRESS"} <= checked
    assert wb["03 Design vs Actual"]["M8"].value.startswith("=")
    assert len(wb.sheetnames) == 10


def test_glb_is_valid_opaque_and_coloured(run):
    """Exported GLB must have a valid binary header, opaque status materials, and deviation nodes."""
    path = run[0] / "out" / "superimposition_visual.glb"
    data = path.read_bytes()
    assert data[:4] == b"glTF" and struct.unpack("<I", data[8:12])[0] == len(data)
    doc = json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])
    assert {m["name"] for m in doc["materials"]} == set(cfg.STATUS_COLORS)
    assert all(m["alphaMode"] == "OPAQUE" for m in doc["materials"])
    scene = trimesh.load(path)
    assert any(n.endswith("__DEVIATION") for n in scene.geometry)


def test_output_folder_contains_only_allowed_files(run):
    """Pipeline must keep strictly the 5 approved deliverable files in the output folder."""
    files = {p.name for p in (run[0] / "out").iterdir()}
    assert files == pipeline.ALLOWED_OUTPUTS
