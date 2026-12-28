# Flyover Planned-vs-Actual 3D Verification

A deterministic geometric verification pipeline that compares a **planned 3D flyover/bridge baseline** against an **actual as-built LiDAR point cloud** to quantify positional/dimensional deviations, construction progress, tolerance compliance, and survey quality.

> **Notice:** The tolerance limits in `config.yaml` are illustrative defaults and should be replaced with approved project specifications before production sign-off.

---

## Table of Contents

1. [Setup & Installation](#setup--installation)
2. [Quick Start & CLI Reference](#quick-start--cli-reference)
3. [Repository Structure & Purpose of Each File](#repository-structure--purpose-of-each-file)
4. [Methodology: How the Pipeline Works](#methodology-how-the-pipeline-works)
5. [Reading the 3D Models & Excel Report](#reading-the-3d-models--excel-report)
6. [Input Data Formats & Configuration](#input-data-formats--configuration)
7. [Quality & Review Audit Log](#quality--review-audit-log)
8. [Known Limitations](#known-limitations)

---

## Setup & Installation

### macOS / Linux

```bash
cd module_2_superimposition
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

All required dependencies (including `laspy[lazrs]>=2.5` for `.las` / `.laz` LiDAR input) are listed in `requirements.txt`.

---

## Quick Start & CLI Reference

### 1. Run the verification pipeline

```bash
python -m src.cli
```

The CLI prompts for two files and then executes the pipeline:

1. **Planned data file** (`.csv` containing planned vertex coordinates, with `triangles.csv` and optional `support_centres.csv` alongside it).
2. **Actual LiDAR data file** (`.csv`, `.ply`, `.las`, or `.laz`).

Surrounding quotes are stripped automatically, so you can drag and drop file paths into the terminal. Each prompt validates the file before proceeding.

#### CLI Options

| Flag | Default | Purpose |
|---|---|---|
| `--output DIR` | `output/` | Root folder where all reports, GLBs, CSVs, and JSON artifacts are written. |
| `--timestamped` | `False` | Writes outputs inside `DIR/YYYYMMDD_HHMMSS/` instead of overwriting `DIR`. |

### 2. Inspect the outputs

```bash
open output/superimposition_visual.glb       # Colour-coded 3D superimposition (or open via Blender)
open output/superimposition_report.xlsx      # 10-sheet AEI engineering workbook
python3 -m pytest -q                         # Automated unit & integration tests
```

To build a pre-configured `.blend` scene from any exported GLB (Blender 4.2+):

```bash
# Headless CLI:
blender --python open_in_blender.py -- output/superimposition_visual.glb output/superimposition_visual.blend
```

Or open `open_in_blender.py` inside Blender's **Scripting** tab and click **Run Script**.

### 3. Record human engineering review decisions

```bash
python -m src.review approve P1_Pier --reviewer "A. Kumar" --reason "Checked on site"
python -m src.review override P2_Pier --reviewer "A. Kumar" --reason "Survey confirmed" --value "DEVIATION"
```

Supported actions: `approve`, `reject`, `reprocess`, `override`, `correct`, `ack`.  
Re-run `python -m src.cli` afterwards to propagate review decisions into the Excel workbook and alerts.

---

## Repository Structure & Purpose of Each File

### Root Files

| File | Purpose |
|---|---|
| `README.md` | This documentation: setup, usage, file-by-file index, methodology, and interpretation guide. |
| `config.yaml` | User-editable project metadata, illustrative tolerance limits (mm), GLB sRGB colours, Excel status fills, and CSV column aliases. |
| `requirements.txt` | All required Python package dependencies (including `laspy[lazrs]>=2.5` for LAS/LAZ scans); notes that `bpy`/`mathutils` ship with Blender. |
| `open_in_blender.py` | Blender helper script that imports a GLB, applies `Standard` colour management, promotes groups into Collections, sets opaque matte materials, tunes `clip_start=1.0` to stop flickering, frames the camera, and optionally saves a `.blend` file. |

### Source Package (`src/`)

| File | Purpose | Key Functions / Classes |
|---|---|---|
| `src/__init__.py` | Package docstring and high-level module index. | — |
| `src/config.py` | Loads `config.yaml` and defines shared engineering constants (paths, design revision metadata, uncertainty constants, geometry gates, tolerance inheritance, quality weights). | `ROOT`, `DESIGN`, `TOLERANCES`, `QUALITY`, `STATUS_COLORS`, `EXCEL_FILLS` |
| `src/cli.py` | Interactive CLI entry point: prompts for and validates the planned CSV and actual scan path, parses `--output`/`--timestamped`, and launches the pipeline. | `check_planned`, `check_actual`, `ask`, `main` |
| `src/pipeline.py` | End-to-end orchestrator running load → analyse → score & alert → export ONLY the 5 required outputs → enforce allow-list & console summary. | `ALLOWED_OUTPUTS`, `run`, `score_and_alert`, `write_tabular_outputs`, `export_visuals_and_report`, `enforce_output_allowlist`, `console` |
| `src/geometry.py` | Shared stateless 3D primitives: minimum-area-rectangle local frames aligned to the route, Rodrigues rotation matrices, 9-DOF mesh/point deformation, earcut-capped mesh truncation, and normal-gated closest-point queries. | `frame_for`, `rot`, `apply`, `truncate`, `closest` |
| `src/schema_loader.py` | Baseline ingestion: enforces revision governance, normalises CSV column aliases, loads `triangles.csv` (with convex-hull fallback) and `support_centres.csv`, validates watertight solids, extracts features, and builds the structural dependency graph. | `Element`, `select_revision`, `adapt`, `supports_from`, `load`, `features`, `dependents` |
| `src/registration_engine.py` | Reads CSV, PLY, or LAS/LAZ point clouds; drops non-finite points; aligns scan to design frame via Kabsch SVD with iterative outlier screening; estimates PCA normals; and resolves element IDs (column or spatial nearest-element fallback). | `read_points`, `register`, `estimate_normals`, `assign`, `load_and_register` |
| `src/deviation_analyzer.py` | Core geometric verification engine: clutter filtering, partial-extent detection and truncation, observable DOF selection, annealed Huber Gauss-Newton point-to-plane fitting, uncertainty propagation, tolerance checks, classification, facet plane checks, label verification, summaries, and chainage profiles/cross-sections. | `filter_clutter`, `detect_partial_extent`, `free_parameters`, `fit`, `evaluate_checks`, `classify_element`, `analyse_element`, `plane_checks`, `associate`, `analyse`, `summarise`, `surfaces` |
| `src/quality.py` | Quality metrics: confidence registry validation (always `None` for non-AI), weighted element quality scores and states, dataset-level quality, category/project aggregation, and alert generation/deduplication. | `record_confidence`, `state`, `score_element`, `dataset_quality`, `aggregate`, `severity`, `alerts` |
| `src/glb_exporter.py` | Exports glTF/GLB assets in Y-up `(X, Z, -Y)` coordinates with sRGB-to-linear PBR conversion, opaque non-overlapping status materials, display-only road lifts, planned edge-bar outlines, `10×` exaggeration mode, and a vertex-coloured signed-deviation heatmap + PNG legend. | `linear_rgba`, `outline`, `export`, `export_heatmap` |
| `src/excel_reporter.py` | Populates the 10-sheet AEI Excel workbook template via modular per-register row builders (`02`–`09`), translates template formulas, extends validations/autofilters beyond row 507, updates `01 Executive Summary` references, and applies solid status row shading. | `fill`, `shade`, `build` |
| `src/review.py` | Append-only, SHA-256 hash-chained JSONL audit log for human engineering decisions (`approve`, `reject`, `reprocess`, `override`, `correct`, `ack`) with tamper verification. | `read`, `record`, `verify_chain` |

### Tests (`tests/`)

| File | Purpose |
|---|---|
| `tests/test_module2.py` | `pytest` suite running against a compact 2-span slice (`A1`, `P1`, `P2`, `P4`, `SPAN-01`, `SPAN-02`): verifies CLI prompting/rejection, Gauss-Newton shift recovery under noise, unobserved element safety, Excel formulas & status colours, GLB binary validity/opacity/materials, and output allow-list enforcement. |

### Inputs (`input/`) & Templates (`templates/`)

| File | Purpose |
|---|---|
| `input/planned_3dvertices.csv` | Planned vertex coordinates (`element`, `type`, `vertex`, `X_m`, `Y_m`, `Z_m`, `datum_Z_m`, and optional GLB columns). |
| `input/triangles.csv` | Triangle face connectivity (`element`, `face`, `v0`, `v1`, `v2`) referencing vertex indices per element. |
| `input/support_centres.csv` | Optional support table mapping local `(X_m, Y_m)` to project `(Easting_m, Northing_m)` and `cumulative_chord_m`. |
| `templates/AEI_Engineering_Assessment_Validation_Progress_Consolidated.xlsx` | Master 10-sheet Excel report template preserving layout, styling, validations, and live formulas. |

### Generated Outputs (`output/`)

Every pipeline run saves **only** these 5 files in `output/` and deletes any other leftover files or subfolders (`pipeline.enforce_output_allowlist()`):

| File | Purpose |
|---|---|
| `alerts.json` | Deduplicated deviation, missing-element, and quality alerts with severity tiers, owners, acknowledgements, and occurrence counts. |
| `deviation_metrics.json` | Full per-element and project-level metrics, checks, uncertainties, and quality scores. |
| `element_deviations.csv` | Flat one-row-per-element summary table (`dX/dY/dZ`, `mean/rmse/p995`, progress, coverage, review status). |
| `superimposition_report.xlsx` | Populated 10-sheet engineering report workbook with formulas and status-shaded rows. |
| `superimposition_visual.glb` | True-scale colour-coded 3D superimposition (opaque status solids + planned outlines/remainders). |

---

## Methodology: How the Pipeline Works

```mermaid
flowchart TD
    A["Planned Baseline CSV<br/>(+ triangles.csv, support_centres.csv)"] --> B["Stage 1: Schema Loading & Validation<br/>(schema_loader.py)"]
    C["Actual LiDAR Scan<br/>(CSV / PLY / LAS / LAZ)"] --> D["Stage 2: Scan Ingestion & Kabsch Registration<br/>(registration_engine.py)"]
    B --> D
    D --> E["Stage 3: Per-Element Geometric Analysis<br/>(deviation_analyzer.py)"]
    E --> F["3a. Clutter Rejection<br/>(gate + normal + k-NN)"]
    F --> G["3b. Partial-Extent Detection<br/>& Earcut Mesh Truncation"]
    G --> H["3c. Annealed Huber Gauss-Newton<br/>Point-to-Plane Fit (t, r, d)"]
    H --> I["3d. Uncertainty Propagation,<br/>Tolerance Checks & Classification"]
    I --> J["Stage 4: Profiles, Cross-Sections,<br/>Association & Dependency Flags"]
    J --> K["Stage 5: Quality Scoring & Alerts<br/>(quality.py)"]
    K --> L["Stage 6: JSON/CSV, 3D GLB &<br/>Excel Reporting<br/>(glb_exporter.py, excel_reporter.py)"]
```

### Stage 1 — Design Baseline Loading & Local Frames (`schema_loader.py`, `geometry.py`)
1. **Revision governance:** `select_revision()` rejects `SUPERSEDED` revisions and rejects `UNAPPROVED` baselines unless `ALLOW_UNAPPROVED_BASELINE = True`.
2. **Schema validation:** Column aliases from `config.yaml` are normalised case-insensitively; missing coordinates or duplicate `(element, vertex)` keys raise errors immediately.
3. **Mesh & frame construction:** Each element mesh is validated for watertightness and positive volume. Its local orthonormal frame $R = [u, v, w]$ is derived from the **minimum-area rotated rectangle** of its XY convex hull:
   - $u$ (length): edge most aligned with the overall route vector from first to last support.
   - $v$ (width): transverse horizontal axis ($u$ rotated $+90^\circ$ CCW).
   - $w$ (height): global $+Z$.
4. **Dependency graph:** `dependents()` encodes physical support relationships (e.g., `Pile → PileCap → Pier/Abutment → PierCap`, `I-Girder → Deck → Pavement`).

### Stage 2 — Point-Cloud Registration & Element Labelling (`registration_engine.py`)
1. **Sanitisation:** Non-finite (`NaN`/`Inf`) coordinate rows are dropped before alignment.
2. **Kabsch rigid registration:** If `<scan>.control_points.json` exists, `register()` computes the optimal proper rigid transform $(R, t)$ minimising RMSE between scan and design control points via SVD:
   - Forces $\det(R) = +1$ (no reflection).
   - Iteratively removes any outlier control point exceeding $3 \times \text{max\_rmse\_mm}$ (keeping at least 3 points).
   - Rejects the entire scan if final RMSE exceeds `QUALITY["max_registration_rmse_mm"]` (`10 mm`).
   - If no control-point sidecar exists, the scan is assumed to already be in the design frame and a warning is logged.
3. **Label resolution:** Uses the `element_id` column when present and matching baseline IDs. Otherwise falls back to nearest sampled design surface within `GATE_M = 0.30 m` (with chunked PCA normal estimation oriented toward the nearest design face).

### Stage 3 — Per-Element Deviation Fitting & Classification (`deviation_analyzer.py`)
1. **Clutter rejection (`filter_clutter`):** Retains points within `GATE_M = 0.30 m` of the design mesh whose normal aligns with at least one design face ($\cos\theta > 0.9$, i.e. $\approx 26^\circ$), then removes sparse isolated points whose 8th-nearest-neighbour distance exceeds $2.5\times$ the median. Elements with fewer than `30` inliers cannot be fitted.
2. **Partial-extent detection (`detect_partial_extent`):** Projects inliers onto the element's primary build axis (`height` for vertical types like `Pier`/`Pile`, `length` for horizontal types like `I-Girder`/`Deck`). If the $0.3\text{rd}$–$99.7\text{th}$ percentile span is under `95%` of design size, the element is treated as `IN_PROGRESS` and the design mesh is cap-sliced (`truncate()`) from its starting end using `earcut`.
3. **Parametric deformation model (`geometry.apply`):** Each as-built element is modelled in its local frame by 9 parameters $\theta = [t_x, t_y, t_z, r_x, r_y, r_z, d_x, d_y, d_z]$:
   $$\mathbf{x}_{\text{local}}^{\text{actual}} = \left(\mathbf{x}_{\text{local}}^{\text{design}} \odot \left(1 + \frac{\mathbf{d}}{\mathbf{s}}\right)\right) R_{\text{rot}}(\mathbf{r})^\top + \mathbf{t}$$
   $$\mathbf{x}_{\text{world}}^{\text{actual}} = \mathbf{x}_{\text{local}}^{\text{actual}} R^\top + \mathbf{c}$$
   where $R_{\text{rot}}(\mathbf{r})$ uses Rodrigues' rotation formula. Unobservable DOFs are frozen (`free_parameters`): axes thinner than `100 mm`, circular `Pile` yaw, build-axis translation/size on partial elements, and `PierCap` width while partial.
4. **Robust Gauss-Newton fitting (`fit`):** Up to 20 iterations of damped point-to-plane Gauss-Newton with Jacobian columns $[\mathbf{n},\; \mathbf{y}\times\mathbf{n},\; \mathbf{n}\odot\mathbf{y}/(\mathbf{s}+\mathbf{d})]$ and an annealed Huber weight schedule (starting at `0.15 m`, decaying by `0.7^it` down to `0.012 m`).
5. **Expanded uncertainty ($k = 2$, ~95%):**
   $$U_i = 2\sqrt{\sigma_{\theta,i}^2 + u_{\text{reg}}^2}$$
   combining weighted residual covariance $\sigma_{\theta,i}^2$ with baseline registration uncertainty $u_{\text{reg}} = 3\text{ mm}$.
6. **Tolerance verdicts (`decide`):** Separate from nominal pass/fail, every check gets an uncertainty-aware verdict:
   - `WITHIN_TOLERANCE`: $[v - U,\; v + U] \subseteq [\text{lo},\; \text{up}]$
   - `OUT_OF_TOLERANCE`: $[v - U,\; v + U]$ lies completely outside $[\text{lo},\; \text{up}]$
   - `REVIEW_REQUIRED`: uncertainty band straddles a tolerance boundary
   - `NOT_EVALUATED`: axis unobservable or element unobserved
7. **Status classification (`classify_element`):**
   - `DEVIATION` if any check fails nominally (`nominal_fail=True`).
   - `IN_PROGRESS` if no nominal failure and `partial=True`.
   - `COMPLETED_OK` if complete and within all nominal tolerances.
   - `NOT_OBSERVED` if no usable points were assigned.
8. **Signed surface stats & plane checks:** Computes signed point-to-design distances (positive = outside design solid) and fits best-fit SVD planes to the 3 largest design facets (`plane_checks`).

### Stage 4 — Label Verification, Dependencies & Road Surfaces
- **Association check (`associate`):** Scores each labelled cluster against overlapping design bounding boxes using $\text{mean}\!\left(e^{-d/0.08}\right)$ to detect `MATCHED`, `AMBIGUOUS`, `MISMATCH`, or `NO_MATCH`.
- **Missing-evidence check:** Flags `expected_but_not_observed = True` when an unobserved element supports a visible superstructure element (e.g., an unobserved `Bearing` beneath an observed `I-Girder`).
- **Longitudinal profiles & cross-sections (`surfaces`):** For `Pavement` and `Deck`, fits least-squares planes $z = a + b\cdot s + c\cdot y$ to top-facing vertices/points in each span, exporting chainage elevations every `5.0 m`, width, longitudinal slope ($b \times 100\%$), and crossfall ($c \times 100\%$).

### Stage 5 — Quality Scoring & Alerts (`quality.py`)
- **Element quality score:** Weighted sum of five normalised indicators (`coverage` 0.30, `density` 0.20, `registration` 0.20, `residual` 0.20, `inlier` 0.10). Missing mandatory indicators (`coverage`, `registration`) produce `UNVERIFIED`; otherwise $\ge 0.80$ = `ACCEPTABLE`, $\ge 0.60$ = `DEGRADED`, $< 0.60$ = `INSUFFICIENT`.
- **Dataset quality:** Evaluates finite-coordinate integrity, median density, median fit residual noise, outlier/unlabelled ratio, completeness, and registration status.
- **Alerts:** Generated for deviations (severity `LOW`–`CRITICAL` by ratio to tolerance limit), expected-but-missing elements (`HIGH`), and degraded/insufficient quality (`MEDIUM`). Occurrence counts and acknowledgements persist across runs.

### Stage 6 — 3D GLB & Excel Reporting
- **GLB export (`glb_exporter.py`):** Converts Z-up to glTF Y-up `(X, Z, -Y)` and sRGB hex to linear PBR RGBA; patches JSON chunks directly to guarantee exact float colours, `OPAQUE` mode, and rich per-node metadata (`extras`).
- **Excel report (`excel_reporter.py`):** Preserves template formatting, data validations, and formulas while dynamically extending rows beyond 507 and updating `01 Executive Summary` references.

---

## Reading the 3D Models & Excel Report

### 3D GLB Colour Legend

| Colour | Hex | Meaning |
|---|---|---|
| Green | `#2ECC71` | `COMPLETED_OK` — built and within illustrative tolerances. |
| Red | `#E74C3C` | `DEVIATION` — at least one geometric check outside nominal tolerance. |
| Blue | `#3498DB` | `IN_PROGRESS` — built portion of a partially constructed element. |
| Gray | `#808080` | `PLANNED` — unobserved/unstarted elements, unbuilt tails of partial elements, and thin edge bars showing the planned position of deviated elements. |

**Display-only vertical lifts** (to prevent flickering/z-fighting between thin stacked layers):
- `Pavement`: `+40 mm`
- `LaneLine` / `EdgeLine`: `+90 mm`

**Manual Blender import tips** (if not using `open_in_blender.py`):
- Set viewport **Clip Start** to `1.0 m` (and Clip End to `3000 m`).
- Set **Color Management → View Transform** to `Standard` (so AgX/Filmic do not desaturate status colours).

### Excel Report (`output/superimposition_report.xlsx`)

Row status fills:
- **Green** (`92D050`): `COMPLETED_OK`
- **Red** (`FF6B6B`): `DEVIATION`
- **Yellow** (`FFE066`): `IN_PROGRESS`
- **Orange** (`F4B183`): `MISSING` (expected because a dependent element is observed)
- **No fill**: `NOT_OBSERVED` (not expected yet)

Sheets: `01 Executive Summary`, `02 Design Reference`, `03 Design vs Actual`, `04 Pier Assessment`, `05 Element Assessment`, `06 Validation Report`, `07 Progress Completion`, `08 Survey Evidence`, `09 Exception & Review`, `10 Instructions & Basis`.

---

## Input Data Formats & Configuration

### Planned Baseline
- Vertex CSV with canonical columns `element`, `type`, `vertex`, `X_m`, `Y_m`, `Z_m` (and optional `datum_Z_m`).
- Sidecar `triangles.csv` (or `<name>.triangles.csv`) alongside the vertex CSV. If absent, the loader falls back to convex hulls (concave sections will be approximated).
- Optional `support_centres.csv` mapping local `(X_m, Y_m)` to project `(Easting_m, Northing_m)` and `cumulative_chord_m`.
- Accepted alternative column names can be customised under `column_aliases` in `config.yaml`.

### Actual LiDAR Scan
- Supported formats: `.csv` (`x, y, z` and optional `nx, ny, nz, element_id`), `.ply`, or `.las` / `.laz` (with `laspy[lazrs]`).
- Optional `<name>.control_points.json` registers the scan into the design frame; without it, the scan is assumed to already be in the design frame.
- Without an `element_id` column, points are assigned to the nearest planned element surface (less reliable near joints).

---

## Quality & Review Audit Log

- **Audit Log (`audit_log.jsonl`):** Every entry written by `src.review` stores `seq`, UTC `time`, `action`, `element`, `reviewer`, `reason`, optional `value`, `previous_hash`, and its canonical SHA-256 `hash`. Editing or deleting any prior line invalidates `review.verify_chain()`.
- **No AI Confidence Scores:** Because the pipeline is purely geometric, `confidence` entries in `deviation_metrics.json` intentionally stay `null` with an explanatory note rather than fabricating scores.

---

## Known Limitations

- **Illustrative tolerances & unconfirmed datum:** Default tolerances in `config.yaml`, CRS, and vertical datum should be updated with approved project specifications prior to formal engineering sign-off.
- **No raw point-cloud segmentation:** Without supplied `element_id` labels, association relies on nearest-surface proximity.
- **No interactive alignment/mapping UI:** Review overrides and mapping corrections are logged in `audit_log.jsonl` rather than interactively recomputing element mappings.
- **Single-plane surface fits:** Deck and pavement profiles/cross-sections fit one linear plane per span rather than full multi-segment cross-section polylines or 50 mm wearing-course thickness maps.
