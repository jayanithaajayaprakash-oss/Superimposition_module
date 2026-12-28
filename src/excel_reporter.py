"""Excel engineering workbook reporter populating the 10-sheet AEI template.

Purpose:
    Preserves the layout, styles, data validations, and formulas from
    `templates/AEI_Engineering_Assessment_Validation_Progress_Consolidated.xlsx`
    and fills registers `02` through `09`, expands formula/filter ranges if
    row counts exceed the 500-row template capacity, updates `01 Executive Summary`
    references, and shades rows by element verification status.

Sheets populated:
    01 Executive Summary   - Formula-driven KPI dashboard (auto-updated ranges).
    02 Design Reference    - Planned L/W/H dimensions, volumes, and world coordinates.
    03 Design vs Actual    - Parameter-by-parameter design vs measured comparisons.
    04 Pier Assessment     - Dedicated pier elevation and XYZ offset register.
    05 Element Assessment  - One row per element: status, coverage, quality, verdict.
    06 Validation Report   - Registration, design compliance, and tolerance checks.
    07 Progress Completion - Built quantities and percentage completion by element.
    08 Survey Evidence     - Scan metadata, density, coverage, and synthetic flags.
    09 Exception & Review  - Deviations, missing evidence, coverage gaps, sign-offs.
    10 Instructions & Basis- Static guidance sheet preserved directly from template.
"""
import datetime as dt
import re
from copy import copy

import openpyxl
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formula.translate import Translator
from openpyxl.styles import PatternFill
from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.cell_range import CellRange, MultiCellRange

from . import config as cfg
from .quality import severity

DATE = dt.datetime.fromisoformat(cfg.SURVEY_DATE)

# Mapping from internal component types to template vocabulary
TYPE = {
    "Pier": "Pier", "I-Girder": "Beam", "Deck": "Slab", "Pavement": "Road Layer",
    "Pile": "Foundation", "PileCap": "Foundation",
}
RESULT = {
    "COMPLETED_OK": "COMPLETED", "DEVIATION": "DEVIATION",
    "IN_PROGRESS": "IN PROGRESS", "NOT_OBSERVED": "NO EVIDENCE",
}
VERDICT = {
    "WITHIN_TOLERANCE": "PASS", "OUT_OF_TOLERANCE": "FAIL",
    "REVIEW_REQUIRED": "CONDITIONAL", "NOT_EVALUATED": "NOT ASSESSED",
}

# Mapping: sheet prefix -> (column holding element ID or pier station, last shaded column)
SHADE = {
    "03": ("D", "AE"), "04": ("C", "X"), "05": ("D", "AA"),
    "06": ("D", "T"), "07": ("E", "W"), "09": ("D", "V"),
}


# ---------------------------------------------------------------------------
# Template writing, range expansion, and status row shading
# ---------------------------------------------------------------------------

def fill(ws, rows):
    """Write column-letter-keyed dicts starting at row 8, translating template formulas.

    When `len(rows)` exceeds the template's 500-row register (rows 8..507), row
    styles, formulas, data validations, conditional formatting, and autofilters
    are extended automatically.
    """
    last = max(507, 7 + len(rows))
    cols = range(1, ws.max_column + 1)
    # Row 100 serves as the template prototype for formulas and overflow styling
    formulas = {
        c: (ws.cell(100, c).value, ws.cell(100, c).coordinate)
        for c in cols
        if str(ws.cell(100, c).value).startswith("=")
    }
    style = [copy(ws.cell(100, c)._style) for c in cols]
    formats = {c: ws.cell(8, c).number_format for c in cols}

    for r in range(8, last + 1):
        data = rows[r - 8] if r - 8 < len(rows) else {}
        for c in cols:
            cell = ws.cell(r, c)
            if r > 507:
                cell._style = copy(style[c - 1])
            cell.value = None
            if c in formulas:
                cell.value = Translator(formulas[c][0], origin=formulas[c][1]).translate_formula(cell.coordinate)
            if formats[c] != "General":
                cell.number_format = formats[c]
        for letter, value in data.items():
            ws[f"{letter}{r}"].value = value

    if last > 507:
        _expand_sheet_ranges(ws, last)
    return last


def _expand_sheet_ranges(ws, last):
    """Extend data validations, conditional formatting, and autofilter down to row `last`."""
    grow = lambda rng: " ".join(
        f"{a.split(':')[0]}:{a.split(':')[1].rstrip('0123456789')}{last}"
        for a in str(rng).split()
    )
    for dv in ws.data_validations.dataValidation:
        dv.sqref = MultiCellRange(grow(dv.sqref))
    old, new = ws.conditional_formatting, ConditionalFormattingList()
    for block in old:
        for rule in block.rules:
            new.add(grow(block.sqref), rule)
    ws.conditional_formatting = new
    area = CellRange(ws.auto_filter.ref)
    area.expand(down=last - area.max_row)
    ws.auto_filter.ref = area.coord


def _update_summary_ranges(summary, title, last):
    """Rewrite formula references in `01 Executive Summary` pointing to row 507 -> `last`."""
    pattern = rf"('{re.escape(title)}'!\w+)(\d*:[A-Z]+)507\b"
    for cell in (c for row in summary.iter_rows() for c in row):
        if str(cell.value).startswith("=") and f"'{title}'!" in cell.value:
            cell.value = re.sub(pattern, rf"\g<1>\g<2>{last}", cell.value)


def shade(wb, results):
    """Shade each report row by element status: green OK, red deviation, yellow partial, orange missing."""
    fills = {k: PatternFill("solid", fgColor=v) for k, v in cfg.EXCEL_FILLS.items()}
    counts = {}
    for ws in wb.worksheets:
        code = ws.title[:2]
        if code not in SHADE:
            continue
        key_col, last_col = SHADE[code]
        # Clear template conditional formatting so pastel rules do not override solid status fills
        ws.conditional_formatting = ConditionalFormattingList()
        key_idx = column_index_from_string(key_col) - 1
        for row in ws.iter_rows(min_row=8, max_col=column_index_from_string(last_col)):
            key = row[key_idx].value
            if code == "04" and key:
                key = f"{key}_Pier"
            r = results.get(key)
            status = None if r is None else "MISSING" if r["expected_but_not_observed"] else r["status"]
            if status in fills:
                for cell in row:
                    cell.fill = fills[status]
                counts[status] = counts.get(status, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Per-element context and modular register row builders (sheets 02 - 09)
# ---------------------------------------------------------------------------

def _header_validation_rows(pid, mid, registration):
    """Build project-level registration and design-compliance rows for sheet `06`."""
    return [
        dict(
            A=pid, B=mid, C=DATE, D="SURVEY", E="Other", F="Registration", G="Control-point registration",
            H=f"RMSE <= {cfg.QUALITY['max_registration_rmse_mm']} mm (illustrative)",
            I=f"RMSE {registration['rmse_mm']:.1f} mm on {registration['used']} points",
            J="PASS" if registration["acceptable"] else "FAIL", K="EVD-REG", L="RMSE",
            M=f"{registration['rmse_mm']:.1f} mm", N=f"<= {cfg.QUALITY['max_registration_rmse_mm']} mm", S="PENDING",
        ),
        dict(
            A=pid, B=mid, C=DATE, D="DESIGN", E="Other", F="Design Compliance", G="Baseline revision and CRS",
            H="Approved revision with confirmed CRS and vertical datum",
            I=f"{cfg.DESIGN['revision']} {cfg.DESIGN['approval']}; CRS {cfg.DESIGN['crs']}",
            J="CONDITIONAL", K="EVD-DESIGN", O="Demo geometry: not for engineering acceptance", S="PENDING",
        ),
    ]


def _element_context(key, r, el, origin, decisions):
    """Precompute shared display fields, world coordinates, and review metadata for one element."""
    world = lambda p: (round(p[0] + origin[0], 4), round(p[1] + origin[1], 4), round(p[2] + el.datum, 4))
    seen = r["status"] != "NOT_OBSERVED"
    tol = cfg.TOLERANCES.get(el.type, cfg.TOLERANCES["default"])
    decision = decisions.get(key, {})
    approval = {"approve": "APPROVED", "reject": "REJECTED"}.get(decision.get("action"), "PENDING")
    finding = "; ".join(r["reasons"]) or "Within illustrative tolerances"
    if decision:
        finding += f" | Review: {decision['action']} by {decision['reviewer']} - {decision['reason']}"
    result = decision["value"] if decision.get("action") == "override" and decision.get("value") else RESULT[r["status"]]
    return dict(
        seen=seen,
        tol=tol,
        etype=TYPE.get(el.type, "Other"),
        station=key.split("_")[0],
        eid=f"EVD-{key}" if seen else None,
        dc=world(el.c),
        ac=world(r["position_centre"]) if seen else (None, None, None),
        checks={c["name"]: c for c in r["checks"]},
        partial=seen and r["built_fraction"] < 1,
        lo=tol["dim_lower_mm"] / 1000,
        up=tol["dim_upper_mm"] / 1000,
        decision=decision,
        approval=approval,
        reviewer=decision.get("reviewer"),
        finding=finding,
        result=result,
    )


def _reference_rows(pid, key, el, ctx):
    """Sheet `02 Design Reference`: planned L/W/H dimensions and world centre coordinates."""
    dc = ctx["dc"]
    return [
        dict(
            A=pid, B=cfg.PROJECT_NAME, C=ctx["station"], D=cfg.DESIGN["drawing"], E=cfg.DESIGN["revision"],
            F=key, G=ctx["etype"], H=name, I="m", J=round(float(el.size[i]), 4), K=ctx["lo"], L=ctx["up"],
            M=dc[0], N=dc[1], O=dc[2], P="Height" if el.type == "Pier" else "Volume",
            Q=round(float(el.mesh.volume), 4), R=cfg.TOLERANCE_SOURCE, S="vertices_3D.csv / triangles.csv",
            T="DRAFT", W=f"Component: {el.type}; envelope dimension",
        )
        for i, name in enumerate(("Length", "Width", "Height"))
    ]


def _design_vs_actual_rows(pid, mid, key, r, el, ctx):
    """Sheet `03 Design vs Actual`: dimension, offset, and rotation comparisons."""
    dc, ac, tol, checks = ctx["dc"], ctx["ac"], ctx["tol"], ctx["checks"]

    def make_row(param, design, actual, low, up, unit, remark):
        d = dict(
            A=pid, B=mid, C=DATE, D=key, E=ctx["etype"], F=param, G=unit, H=design, I=actual, K=low, L=up,
            Y="LiDAR", AA=ctx["eid"], AC=ctx["reviewer"], AD=ctx["approval"], AE=remark,
        )
        if ctx["seen"]:
            d.update(
                N=dc[0], O=ac[0], Q=dc[1], R=ac[1], T=dc[2], U=ac[2],
                Z=f"±{max(c['uncertainty'] for c in r['checks'][:5]):.1f} mm (95%)",
            )
        return d

    if not ctx["seen"]:
        return [make_row("Presence", None, None, None, None, "-", f"{el.type}: NOT OBSERVED (absence not verified)")]

    rows = []
    for i, name in enumerate(("Length", "Width", "Height")):
        measured = None
        note = f"{el.type}; envelope dimension"
        if ctx["partial"] and name.lower() == r["build_axis"]:
            note = f"{el.type}; incomplete, built {r['built_fraction']:.0%} - size not assessed"
        elif checks[f"{name.lower()}_change"]["value"] is None:
            note = f"{el.type}; too thin to measure reliably"
        else:
            measured = round(float(el.size[i]) + r["d_mm"][i] / 1000, 4)
        rows.append(make_row(name, round(float(el.size[i]), 4), measured, ctx["lo"], ctx["up"], "m", note))

    H, V, T = (tol[k] / 1000 for k in ("horizontal_mm", "vertical_mm", "tilt_mm"))
    rows.append(make_row("Horizontal Offset", 0, round(checks["horizontal_offset"]["value"] / 1000, 4), -H, H, "m", el.type))
    rows.append(make_row("Vertical Offset", 0, round(checks["vertical_offset"]["value"] / 1000, 4), -V, V, "m", el.type))
    turn = max(checks["tilt"]["value"], checks["yaw"]["value"])
    rows.append(make_row("Rotation Displacement", 0, round(turn / 1000, 4), -T, T, "m", f"{el.type}; tilt or yaw at element edge"))
    return rows


def _element_assessment_row(pid, mid, key, r, el, ctx):
    """Sheet `05 Element Assessment`: one consolidated summary row per planned element."""
    seen, tol, dc, ac = ctx["seen"], ctx["tol"], ctx["dc"], ctx["ac"]
    work = "NOT OBSERVED" if not seen else "PARTIALLY CONSTRUCTED" if ctx["partial"] else "COMPLETED"
    row = dict(
        A=pid, B=mid, C=DATE, D=key, E=ctx["etype"], F=work, G=ctx["result"], H=dc[0], K=dc[1], N=dc[2],
        S=cfg.TOLERANCE_SOURCE, T=f"±{tol['horizontal_mm']} mm horizontal; ±{tol['vertical_mm']} mm vertical",
        U=r["coverage_pct"] / 100,
        V="NOT ASSESSED" if not seen else "CLEAR" if r["coverage_pct"] >= 100 * cfg.MIN_COVERAGE else "PARTIALLY OCCLUDED",
        W=ctx["eid"], X="Point-to-mesh fit of labelled LiDAR points", Y=ctx["finding"],
        Z=VERDICT[r["tolerance_result"]], AA=f"Component: {el.type}; quality {r['quality']['status']}",
    )
    if seen:
        row.update(I=ac[0], L=ac[1], O=ac[2])
    return row


def _progress_row(pid, mid, key, r, el, ctx):
    """Sheet `07 Progress Completion`: design quantity, built quantity, and % complete."""
    seen = ctx["seen"]
    basis = (
        "Height" if el.type in ("Pier", "Pile", "Pedestal", "Bearing")
        else "Volume" if el.type in ("PileCap", "PierCap", "Abutment")
        else "Length"
    )
    design_q = float(el.mesh.volume if basis == "Volume" else el.size[2 if basis == "Height" else 0])
    frac = r["progress_pct"] / 100 if basis == "Volume" or not seen else r["built_fraction"]
    current = round(design_q * frac, 4) if seen else None
    return dict(
        A=pid, B=cfg.PROJECT_NAME, C=f"As of {DATE:%d-%b-%Y}", D=ctx["station"], E=key, F=ctx["etype"],
        G=basis, H="m³" if basis == "Volume" else "m", I=round(design_q, 4), K=current,
        M=None if current is None else round(design_q - current, 4),
        N=None if current is None else frac, Q=r["coverage_pct"] / 100,
        R=f"{mid} / {ctx['eid']}" if seen else mid,
        S="NOT OBSERVED" if not seen else "PARTIALLY CONSTRUCTED" if ctx["partial"] else "COMPLETED",
        T=VERDICT[r["tolerance_result"]], U=f"{el.type}: {ctx['finding']}", W=DATE,
    )


def _validation_rows(pid, mid, key, r, ctx):
    """Sheet `06 Validation Report`: position, dimension, coverage, or missing-evidence checks."""
    if not ctx["seen"]:
        return [dict(
            A=pid, B=mid, C=DATE, D=key, E=ctx["etype"], F="Completeness", G="Element observed",
            H="Element present in scan", I="No scan points", J="NOT ASSESSED", S=ctx["approval"],
        )]
    tol, checks = ctx["tol"], ctx["checks"]
    specs = (
        ("Position", "Offset from design", f"<= {tol['horizontal_mm']} mm H / {tol['vertical_mm']} mm V",
         f"H {checks['horizontal_offset']['value']:.1f} mm, V {checks['vertical_offset']['value']:.1f} mm",
         [checks["horizontal_offset"], checks["vertical_offset"]]),
        ("Dimension", "Envelope size change", f"{tol['dim_lower_mm']} to +{tol['dim_upper_mm']} mm",
         "L/W/H change " + " / ".join(
             "n/a" if checks[f"{a}_change"]["value"] is None else f"{checks[f'{a}_change']['value']:.1f}"
             for a in ("length", "width", "height")
         ),
         [checks[f"{a}_change"] for a in ("length", "width", "height")]),
        ("Survey Coverage", "Built surface covered", f">= {cfg.MIN_COVERAGE:.0%}",
         f"{r['coverage_pct']:.0f}% of built surface",
         "PASS" if r["coverage_pct"] >= 100 * cfg.MIN_COVERAGE else "FAIL"),
    )
    rows = []
    for category, check_name, criterion, observed, status in specs:
        if not isinstance(status, str):
            got = {c["result"] for c in status}
            status = (
                "FAIL" if "OUT_OF_TOLERANCE" in got
                else "CONDITIONAL" if "REVIEW_REQUIRED" in got
                else "PASS" if "WITHIN_TOLERANCE" in got
                else "NOT ASSESSED"
            )
        rows.append(dict(
            A=pid, B=mid, C=DATE, D=key, E=ctx["etype"], F=category, G=check_name, H=criterion,
            I=observed, J=status, K=ctx["eid"], L=check_name, N=criterion,
            Q=ctx["reviewer"], S=ctx["approval"],
        ))
    return rows


def _evidence_row(pid, mid, key, r, registration, ctx):
    """Sheet `08 Survey Evidence`: provenance metadata for each observed element."""
    return dict(
        A=ctx["eid"], B=pid, C=mid, D="S-SIM-001", E=DATE, F=key, G="LiDAR", H="MULTI-VIEW",
        I=registration["scan_file"], J=registration["scan_file"], K=cfg.DESIGN["crs"],
        L=cfg.DESIGN["vertical_datum"], M="NA", N=r["coverage_pct"] / 100,
        O=f"{r['density_pts_m2']:.0f} pts/m²", P="NOT ASSESSED",
        Q="PASS" if registration["acceptable"] else "FAIL",
        R="CLEAR" if r["coverage_pct"] >= 100 * cfg.MIN_COVERAGE else "PARTIALLY OCCLUDED",
        S="Synthetic: no real occlusion modelled", T="SIMULATED", U="NOT ASSESSED",
        V="NOT ASSESSED", W="PENDING", X="mock_lidar_generator.py", Y="SYNTHETIC DATA",
    )


def _pier_row(pid, key, r, el, ctx):
    """Sheet `04 Pier Assessment`: base/top elevation and XYZ offset record for Pier elements."""
    seen = ctx["seen"]
    base, top = float(el.mesh.bounds[0, 2] + el.datum), float(el.mesh.bounds[1, 2] + el.datum)
    row = dict(
        A=pid, B=DATE, C=ctx["station"], D=f"{cfg.DESIGN['drawing']} / {cfg.DESIGN['revision']}",
        E=round(base, 4), F=round(top, 4), R=r["coverage_pct"] / 100,
        S="NOT ASSESSED" if not seen else "CLEAR" if r["coverage_pct"] >= 80 else "PARTIALLY OCCLUDED",
        T="NOT OBSERVED" if not seen else "PARTIALLY CONSTRUCTED" if ctx["partial"] else "COMPLETED",
        U=ctx["result"], V=ctx["eid"], W=VERDICT[r["tolerance_result"]], X=ctx["finding"],
    )
    if seen:
        row.update(
            H=round(r["actual_z"][0] + el.datum, 4), I=round(r["actual_z"][1] + el.datum, 4),
            M=round(r["shift_mm"][0], 1), N=round(r["shift_mm"][1], 1), P=round(r["shift_mm"][2], 1),
        )
    return row


def _exception_row(idx, pid, mid, key, r, ctx):
    """Sheet `09 Exception & Review`: create an exception record if review action is warranted."""
    seen, tol = ctx["seen"], ctx["tol"]
    category = (
        "Design Deviation" if r["status"] == "DEVIATION"
        else "Missing Element Evidence" if r["expected_but_not_observed"]
        else "Insufficient Coverage" if seen and r["coverage_pct"] < 100 * cfg.MIN_COVERAGE
        else "Other" if seen and r["tolerance_result"] == "REVIEW_REQUIRED"
        else None
    )
    if category is None:
        return None
    act = ctx["decision"].get("action")
    return dict(
        A=f"EXC-{idx:04d}", B=pid, C=mid, D=key, E=DATE, F=category, G=ctx["finding"],
        H=severity(r) if r["status"] == "DEVIATION" else "HIGH" if r["expected_but_not_observed"] else "MEDIUM",
        I=ctx["eid"], J=cfg.DESIGN["revision"],
        K=None if not seen else (
            f"offset {abs(r['shift_mm'][0]):.0f}/{abs(r['shift_mm'][1]):.0f}/{abs(r['shift_mm'][2]):.0f} mm XYZ; "
            f"size {max(r['d_mm'], key=abs):.0f} mm"
        ),
        L=f"H {tol['horizontal_mm']} / V {tol['vertical_mm']} mm (illustrative)",
        M="Requires engineering review before acceptance",
        N="Verify by total station" if category == "Design Deviation" else "Re-survey the element",
        O="Survey Engineer", P=DATE + dt.timedelta(days=2),
        Q={"approve": "CLOSED", "reprocess": "RE-SURVEY REQUIRED"}.get(act, "OPEN"),
        R={"approve": "ACCEPTED", "reject": "REJECTED", "correct": "CORRECTED", "reprocess": "RE-SURVEY"}.get(act),
        S=ctx["reviewer"], V=f"{cfg.ALGORITHM_VERSION}/{cfg.RULE_VERSION}",
    )


# ---------------------------------------------------------------------------
# Public workbook builder
# ---------------------------------------------------------------------------

def build(elements, results, registration, supports, log, out_path):
    """Populate the AEI Excel template, apply status fills, and save to `out_path`.

    Returns:
        Dict mapping register sheet prefix (`"02"`..`"09"`) to written row count.
    """
    wb = openpyxl.load_workbook(cfg.TEMPLATE)
    origin = (
        supports.Easting_m.iloc[0] - supports.X_m.iloc[0],
        supports.Northing_m.iloc[0] - supports.Y_m.iloc[0],
    )
    # Latest audit-log entry per element governs displayed approval/override state
    decisions = {e["element"]: e for e in log}
    pid, mid = cfg.PROJECT_ID, cfg.MISSION_ID

    ref, dva, pier, elem, val, prog, evid, exc = ([] for _ in range(8))
    val.extend(_header_validation_rows(pid, mid, registration))

    for key, r in results.items():
        el = elements[key]
        ctx = _element_context(key, r, el, origin, decisions)
        ref.extend(_reference_rows(pid, key, el, ctx))
        dva.extend(_design_vs_actual_rows(pid, mid, key, r, el, ctx))
        elem.append(_element_assessment_row(pid, mid, key, r, el, ctx))
        prog.append(_progress_row(pid, mid, key, r, el, ctx))
        val.extend(_validation_rows(pid, mid, key, r, ctx))
        if ctx["seen"]:
            evid.append(_evidence_row(pid, mid, key, r, registration, ctx))
        if el.type == "Pier":
            pier.append(_pier_row(pid, key, r, el, ctx))
        exc_row = _exception_row(len(exc) + 1, pid, mid, key, r, ctx)
        if exc_row is not None:
            exc.append(exc_row)

    registers = {"02": ref, "03": dva, "04": pier, "05": elem, "06": val, "07": prog, "08": evid, "09": exc}
    summary = wb["01 Executive Summary"]
    for ws in wb.worksheets:
        code = ws.title[:2]
        if code not in registers:
            continue
        last = fill(ws, registers[code])
        if last > 507:
            _update_summary_ranges(summary, ws.title, last)

    summary["A2"] = summary["A2"].value + " SYNTHETIC LiDAR demonstration; tolerances are illustrative, not approved."
    shade(wb, results)
    summary["A3"] = (
        (summary["A3"].value or "")
        + " Row colours: green = completed and correct, red = deviation, yellow = in progress, "
        "orange = expected but missing, none = not observed."
    ).strip()
    wb.save(out_path)
    return {k: len(v) for k, v in registers.items()}
