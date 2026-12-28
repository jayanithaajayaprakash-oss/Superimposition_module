# Module 2: Flyover Planned-vs-Actual 3D Verification

A deterministic (non-AI) geometric verification pipeline that compares a **planned 3D flyover/bridge baseline** (from Module 1) against an **actual as-built LiDAR point cloud** to quantify positional/dimensional deviations, construction progress, tolerance compliance, survey quality, and full Stage 7–8 requirements traceability.

> **Illustrative demo notice:** The bundled geometry (`658` elements across 13 component types), synthetic LiDAR scan, and tolerance limits in `config.yaml` are **for demonstration only** and are **not** approved engineering specifications.

---

## Table of Contents

1. [Setup & Installation](#setup--installation)
2. [Quick Start & CLI Reference](#quick-start--cli-reference)
3. [Repository Structure & Purpose of Each File](#repository-structure--purpose-of-each-file)
4. [Methodology: How the Pipeline Works](#methodology-how-the-pipeline-works)
5. [Reading the 3D Models & Excel Report](#reading-the-3d-models--excel-report)
6. [Input Data Formats & Configuration](#input-data-formats--configuration)
7. [Quality, Review Audit Log & Traceability](#quality-review-audit-log--traceability)
8. [Known Limitations](#known-limitations)

---

## Setup & Installation

### macOS / Linux

```bash
cd "module_2_flyover_verification 2"
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

All required dependencies (including `laspy[lazrs]>=2.5` for `.las` / `.laz` LiDAR input) are listed in `requirements.txt`.

---

## Quick Start & CLI Reference

### 1. Run the verification pipeline

```bash
# First time (or to regenerate synthetic LiDAR + sidecars):
python -m src.cli --generate-mock

# Standard run (prompts for planned CSV and actual scan; press Enter for defaults):
python -m src.cli
```

A full run on the bundled `658`-element flyover takes roughly **3 to 4 minutes** (or roughly half as long with `--no-repeat`).

#### CLI Options

| Flag | Default | Purpose |
|---|---|---|
| `--generate-mock` | `False` | Synthesises `input/mock_actual_lidar.csv` plus `.control_points.json` and `.ground_truth.json` before prompting. |
| `--baseline FILE` | `input/planned_3dvertices.csv` | Planned vertex CSV used by `--generate-mock`. |
| `--output DIR` | `output/` | Root folder where all reports, GLBs, CSVs, and JSON artifacts are written. |
| `--timestamped` | `False` | Writes outputs inside `DIR/YYYYMMDD_HHMMSS/` instead of overwriting `DIR`. |
| `--no-repeat` | `False` | Skips the second synthetic scan epoch used for repeatability analysis (~2× faster). |

### 2. Inspect the outputs

```bash
open output/superimposition_visual.blend     # Pre-configured Blender scene (Blender 4.2+)
open output/superimposition_report.xlsx      # 10-sheet AEI engineering workbook
python3 -m pytest -q                          # Automated unit & integration tests (~30 s)
```

To rebuild a `.blend` file from any exported GLB:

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
| `config.yaml` | User-editable project metadata, illustrative tolerance limits (mm), GLB sRGB colours, Excel status fills, synthetic scenario ratios, and CSV column aliases. |
| `requirements.txt` | All required Python package dependencies (including `laspy[lazrs]>=2.5` for LAS/LAZ scans); notes that `bpy`/`mathutils` ship with Blender. |
| `open_in_blender.py` | Blender helper script that imports a GLB, applies `Standard` colour management, promotes groups into Collections, sets opaque matte materials, tunes `clip_start=1.0` to stop flickering, frames the camera, and optionally saves a `.blend` file. |

### Source Package (`src/`)

| File | Purpose | Key Functions / Classes |
|---|---|---|
| `src/__init__.py` | Package docstring and high-level module index. | — |
| `src/config.py` | Loads `config.yaml` and defines shared engineering constants (paths, design revision metadata, noise/uncertainty constants, geometry gates, tolerance inheritance, quality weights). | `ROOT`, `DESIGN`, `TOLERANCES`, `QUALITY`, `STATUS_COLORS`, `EXCEL_FILLS` |
| `src/cli.py` | Interactive CLI entry point: parses flags, optionally runs mock generation, prompts for and validates the planned CSV and actual scan path, and launches the pipeline. | `check_planned`, `check_actual`, `ask`, `main` |
| `src/pipeline.py` | End-to-end orchestrator running load → analyse → score & alert → optional benchmark/repeatability → export ONLY the 5 required outputs → enforce allow-list & console summary. | `ALLOWED_OUTPUTS`, `run`, `score_and_alert`, `run_benchmark`, `write_tabular_outputs`, `export_visuals_and_report`, `enforce_output_allowlist`, `console` |
| `src/geometry.py` | Shared stateless 3D primitives: minimum-area-rectangle local frames aligned to the route, Rodrigues rotation matrices, 9-DOF mesh/point deformation, earcut-capped mesh truncation, and normal-gated closest-point queries. | `frame_for`, `rot`, `apply`, `truncate`, `closest` |
| `src/schema_loader.py` | Stage 7 baseline ingestion: enforces revision governance, normalises CSV column aliases, loads `triangles.csv` (with convex-hull fallback) and `support_centres.csv`, validates watertight solids, extracts features, and builds the structural dependency graph. | `Element`, `select_revision`, `adapt`, `supports_from`, `load`, `features`, `dependents` |
| `src/registration_engine.py` | Reads CSV, PLY, or LAS/LAZ point clouds; drops non-finite points; aligns scan to design frame via Kabsch SVD with iterative outlier screening; estimates PCA normals; and resolves element IDs (column or spatial nearest-element fallback). | `read_points`, `register`, `estimate_normals`, `assign`, `load_and_register` |
| `src/deviation_analyzer.py` | Core geometric verification engine: clutter filtering, partial-extent detection and truncation, observable DOF selection, annealed Huber Gauss-Newton point-to-plane fitting, uncertainty propagation, tolerance checks, classification, facet plane checks, label verification, summaries, and chainage profiles/cross-sections. | `filter_clutter`, `detect_partial_extent`, `free_parameters`, `fit`, `evaluate_checks`, `classify_element`, `analyse_element`, `plane_checks`, `associate`, `analyse`, `summarise`, `surfaces` |
| `src/quality.py` | Stage 8 quality metrics: confidence registry validation (always `None` for non-AI), weighted element quality scores and states, dataset-level quality, category/project aggregation, alert generation/deduplication, ground-truth benchmarking, and epoch repeatability comparison. | `record_confidence`, `state`, `score_element`, `dataset_quality`, `aggregate`, `severity`, `alerts`, `benchmark`, `repeatability` |
| `src/glb_exporter.py` | Exports three glTF/GLB assets in Y-up `(X, Z, -Y)` coordinates with sRGB-to-linear PBR conversion, opaque non-overlapping status materials, display-only road lifts, planned edge-bar outlines, `10×` exaggeration mode, and a vertex-coloured signed-deviation heatmap + PNG legend. | `linear_rgba`, `outline`, `export`, `export_heatmap` |
| `src/excel_reporter.py` | Populates the 10-sheet AEI Excel workbook template via modular per-register row builders (`02`–`09`), translates template formulas, extends validations/autofilters beyond row 507, updates `01 Executive Summary` references, and applies solid status row shading. | `fill`, `shade`, `build` |
| `src/mock_lidar_generator.py` | Generates a synthetic as-built construction LiDAR cloud (progressive build scenario, type-appropriate deviations, partial elements, missing bearings, edge-guaranteed sampling, clutter, noise, dropout, and frame offset) plus control-point and ground-truth sidecars. | `scenario`, `deviation`, `sample`, `to_scan_frame`, `generate` |
| `src/review.py` | Append-only, SHA-256 hash-chained JSONL audit log for human engineering decisions (`approve`, `reject`, `reprocess`, `override`, `correct`, `ack`) with tamper verification. | `read`, `record`, `verify_chain` |
| `src/checks.py` | Runs one automated baseline verification check per `IMPLEMENTED` / `PARTIAL` Stage 7 and Stage 8 user story against the latest outputs and isolated unit probes. | `outcome`, `run_checks` |
| `src/traceability.py` | Combines story definitions (`templates/3D_engine_Jainitha.xlsx` or `stage7_8_stories.json`), implementation mappings, `checks.run_checks()` results, and manual sign-off flags into `output/stage_7_8_traceability.md`. | `read_stories`, `write` |

### Tests (`tests/`)

| File | Purpose |
|---|---|
| `tests/test_module2.py` | `pytest` suite running against a compact 2-span slice (`A1`, `P1`, `P2`, `P4`, `SPAN-01`, `SPAN-02`): verifies CLI prompting/rejection, Gauss-Newton shift recovery under noise, unobserved element safety, Excel formulas & status colours, and GLB binary validity/opacity/materials. |

### Inputs (`input/`) & Templates (`templates/`)

| File | Purpose |
|---|---|
| `input/planned_3dvertices.csv` | Module 1 planned vertex coordinates (`element`, `type`, `vertex`, `X_m`, `Y_m`, `Z_m`, `datum_Z_m`, and optional GLB columns). |
| `input/triangles.csv` | Triangle face connectivity (`element`, `face`, `v0`, `v1`, `v2`) referencing vertex indices per element. |
| `input/support_centres.csv` | Optional support table mapping local `(X_m, Y_m)` to project `(Easting_m, Northing_m)` and `cumulative_chord_m`. |
| `input/mock_actual_lidar.csv` | Synthetic as-built point cloud (`x, y, z, nx, ny, nz, element_id`). |
| `input/mock_actual_lidar.control_points.json` | Control-point pairs (`design` vs `scan` XYZ) used for rigid Kabsch registration. |
| `input/mock_actual_lidar.ground_truth.json` | Independent ground-truth manifest created by the mock generator; read **only** by `quality.benchmark()`. |
| `templates/AEI_Engineering_Assessment_Validation_Progress_Consolidated.xlsx` | Master 10-sheet Excel report template preserving layout, styling, validations, and live formulas. |
| `templates/3D_engine_Jainitha.xlsx` | Source workbook containing the 80 Stage 7 and Stage 8 user stories. |
| `templates/stage7_8_stories.json` | Cached JSON copy of the Stage 7–8 stories used if the source workbook is absent. |

### Generated Outputs (`output/`)

Every pipeline run saves **only** these 5 files in `output/` and deletes any other leftover files or subfolders (`pipeline.enforce_output_allowlist()`):

| File | Purpose |
|---|---|
| `alerts.json` | Deduplicated deviation, missing-element, and quality alerts with severity tiers, owners, acknowledgements, and occurrence counts. |
| `deviation_metrics.json` | Full per-element and project-level metrics, checks, uncertainties, quality scores, benchmark, and repeatability results. |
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
    J --> K["Stage 5: Stage 8 Quality Scoring,<br/>Alerts, Benchmark & Repeatability<br/>(quality.py)"]
    K --> L["Stage 6: JSON/CSV Export &<br/>3D GLB + Excel Reporting<br/>(glb_exporter.py, excel_reporter.py)"]
    L --> M["Stage 7: Provenance Snapshot &<br/>Quality History Archive"]
    M --> N["Stage 8: Traceability Matrix &<br/>Automated Checks<br/>(checks.py, traceability.py)"]
```

### Stage 1 — Design Baseline Loading & Local Frames (`schema_loader.py`, `geometry.py`)
1. **Revision governance:** `select_revision()` rejects `SUPERSEDED` revisions and rejects `UNAPPROVED` baselines unless `ALLOW_UNAPPROVED_BASELINE = True` (explicit opt-in for Module 1 demo data).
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

### Stage 5 — Quality Scoring, Alerts, Benchmark & Repeatability (`quality.py`)
- **Element quality score:** Weighted sum of five normalised indicators (`coverage` 0.30, `density` 0.20, `registration` 0.20, `residual` 0.20, `inlier` 0.10). Missing mandatory indicators (`coverage`, `registration`) produce `UNVERIFIED`; otherwise $\ge 0.80$ = `ACCEPTABLE`, $\ge 0.60$ = `DEGRADED`, $< 0.60$ = `INSUFFICIENT`.
- **Dataset quality:** Evaluates finite-coordinate integrity, median density, median fit residual noise, outlier/unlabelled ratio, completeness, and registration status.
- **Alerts:** Generated for deviations (severity `LOW`–`CRITICAL` by ratio to tolerance limit), expected-but-missing elements (`HIGH`), and degraded/insufficient quality (`MEDIUM`). Occurrence counts and acknowledgements persist across runs.
- **Benchmark & release gate:** When `<actual>.ground_truth.json` is present, evaluates classification accuracy, confusion matrix, max translation/size/rotation error, and progress error. Release gate passes when accuracy $\ge 98\%$ and max translation & size errors are both $\le 10\text{ mm}$.
- **Repeatability:** Re-generates an independent mock scan (`seed = SEED + 1`), re-runs analysis, and reports cross-epoch status conflicts and p95 shift/size differences.

### Stage 6–8 — Exports, Provenance & Traceability
- **GLB exports (`glb_exporter.py`):** Converts Z-up to glTF Y-up `(X, Z, -Y)` and sRGB hex to linear PBR RGBA; patches JSON chunks directly to guarantee exact float colours, `OPAQUE` mode, and rich per-node metadata (`extras`).
- **Excel report (`excel_reporter.py`):** Preserves template formatting, data validations, and formulas while dynamically extending rows beyond 507 and updating `01 Executive Summary` references.
- **Provenance archive (`pipeline.py`):** Appends quality metrics to `quality_history.csv` (flagging degradation if mean quality drops $> 0.05$ from the first run) and stores an immutable snapshot under `runs/<timestamp>/`.
- **Traceability (`checks.py`, `traceability.py`):** Evaluates 40 Stage 7 and 40 Stage 8 requirements and writes `stage_7_8_traceability.md`.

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

## Quality, Review Audit Log & Traceability

- **Audit Log (`output/audit_log.jsonl`):** Every entry written by `src.review` stores `seq`, UTC `time`, `action`, `element`, `reviewer`, `reason`, optional `value`, `previous_hash`, and its canonical SHA-256 `hash`. Editing or deleting any prior line invalidates `review.verify_chain()`.
- **No AI Confidence Scores:** Because the pipeline is purely geometric, `confidence` entries in `deviation_metrics.json` intentionally stay `null` with an explanatory note rather than fabricating scores.
- **Manual Sign-Off Gates:** Seven Stage 7–8 stories require formal human or specification sign-off (explicitly flagged in `output/stage_7_8_traceability.md`): `AEI-S7-US-001`, `AEI-S7-US-010`, `AEI-S7-US-015`, `AEI-S7-US-031`, `AEI-S7-US-035`, `AEI-S7-US-037`, and `AEI-S8-US-039`.

---

## Known Limitations

- **Demo baseline & illustrative tolerances:** Geometry is Module 1 demo output with `UNAPPROVED` status, `UNCONFIRMED` CRS/vertical datum, and non-approved tolerance clauses.
- **Synthetic LiDAR:** Uses pre-assigned `element_id` labels with simulated clutter, noise, and dropout, without real sensor occlusion, multipath, or viewpoint geometry.
- **No raw point-cloud segmentation:** Without supplied `element_id` labels, association relies on nearest-surface proximity.
- **No interactive alignment/mapping UI:** Review overrides and mapping corrections are logged in `audit_log.jsonl` rather than interactively recomputing element mappings.
- **Single-plane surface fits:** Deck and pavement profiles/cross-sections fit one linear plane per span rather than full multi-segment cross-section polylines or 50 mm wearing-course thickness maps.
