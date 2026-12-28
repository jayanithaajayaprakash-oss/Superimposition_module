"""Central configuration module for Module 2 flyover verification.

Purpose:
    Combines user-editable values from `config.yaml` (project metadata,
    illustrative tolerances, colours, mock ratios, column aliases) with
    engineering and algorithm constants used across the pipeline.

Notes:
    - All tolerances in `config.yaml` are ILLUSTRATIVE demo rules, NOT
      approved specification clauses.
    - The CLI may reassign `OUT` at runtime (for `--output` or `--timestamped`).
"""
from pathlib import Path

import yaml

# ---------------------------------------------------------------------------
# Repository paths and YAML configuration loading
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
_Y = yaml.safe_load((ROOT / "config.yaml").read_text())

# Input Excel templates used by excel_reporter.py and traceability.py
TEMPLATE = ROOT / "templates" / "AEI_Engineering_Assessment_Validation_Progress_Consolidated.xlsx"
STORIES = ROOT / "templates" / "3D_engine_Jainitha.xlsx"

# Default output directory; src/cli.py may override this before pipeline.run()
OUT = ROOT / "output"

# ---------------------------------------------------------------------------
# Project and run provenance metadata
# ---------------------------------------------------------------------------
PROJECT_ID, PROJECT_NAME = _Y["project"]["id"], _Y["project"]["name"]
MISSION_ID, SURVEY_DATE = _Y["project"]["mission"], _Y["project"]["survey_date"]
ALGORITHM_VERSION = "module2-1.0.0"
RULE_VERSION = "TOL-DEMO-1.0"
MODEL_ID = None  # Deterministic geometry pipeline: no AI model or ML confidence exists

# Active design baseline metadata (checked against revision governance rules)
DESIGN = dict(
    revision="M1-DEMO-01",
    approval="UNAPPROVED",
    effective="2026-12-12",
    drawing="Module1 generated baseline",
    crs="UNCONFIRMED",
    vertical_datum="UNCONFIRMED",
    units="m",
    axes="X east, Y north, Z up",
)
# Explicit opt-in flag allowing Module 1 demo geometry despite UNAPPROVED status
ALLOW_UNAPPROVED_BASELINE = True

# ---------------------------------------------------------------------------
# Synthetic LiDAR generator and survey uncertainty constants
# ---------------------------------------------------------------------------
SEED = 42                       # Fixed RNG seed for reproducible mock scenarios
NOISE_SIGMA_M = 0.005           # Gaussian scan noise std dev (3-sigma = 15 mm)
CONTROL_NOISE_M = 0.002         # Control-point survey noise std dev (2 mm)
REGISTRATION_U_M = 0.003        # Baseline registration uncertainty (3 mm, 1-sigma)
# Simulated rigid offset between raw scan frame and design frame
SCAN_OFFSET = dict(t=(0.120, -0.080, 0.050), yaw_deg=0.030)
CLUTTER_FRACTION = 0.02         # Fraction of synthetic clutter points (scaffolding/plant)
POINTS_PER_M2, MIN_POINTS, MAX_POINTS = 60, 500, 1800  # Surface sampling bounds
DROPOUT = 0.03                  # Random point dropout fraction (3%)

# ---------------------------------------------------------------------------
# Geometric evaluation and classification thresholds
# ---------------------------------------------------------------------------
GATE_M = 0.30                   # Max distance (m) from design mesh before outlier rejection
PARTIAL_EXTENT_RATIO = 0.95     # Below 95% build-axis extent => classified as incomplete
THIN_AXIS_M = 0.10              # Axes thinner than 100 mm cannot be reliably size-fitted
COVERAGE_RADIUS_M = 0.30        # Radius (m) around sample point counted as covered
MIN_COVERAGE = 0.80             # Minimum built surface coverage ratio (80%)
MIN_POINTS_EVAL = 30            # Minimum inlier points required to fit/evaluate an element

# ---------------------------------------------------------------------------
# Tolerances and requirement classifications
# ---------------------------------------------------------------------------
# Each element type inherits defaults and overrides specific keys from config.yaml.
# Asymmetric bounds (dim_lower_mm != -dim_upper_mm) are natively supported.
_BASE = dict(_Y["tolerances"]["default"])
TOLERANCES = {k: {**_BASE, **v} for k, v in _Y["tolerances"].items()}
TOLERANCES.setdefault("default", _BASE)
TOLERANCE_SOURCE = "ILLUSTRATIVE demo rule (NOT an approved specification clause)"

# Static requirement mapping; road markings are conditional rather than structural
REQUIREMENT = {"default": "REQUIRED", "LaneLine": "CONDITIONAL", "EdgeLine": "CONDITIONAL"}

# Element types whose primary construction progress axis is vertical (local +Z)
VERTICAL_TYPES = {"Pile", "PileCap", "Pier", "PierCap", "Abutment", "Pedestal", "Bearing"}
# Sub-surface elements typically backfilled after construction
BURIED_TYPES = {"Pile", "PileCap"}
SCAN_BURIED = True              # Demo assumes piles/caps were captured while exposed

# ---------------------------------------------------------------------------
# Visualization colours, mock ratios, and CSV schema aliases
# ---------------------------------------------------------------------------
STATUS_COLORS = _Y["glb_colors"]        # Hex colours for GLB status materials
EXCEL_FILLS = _Y["excel_fills"]         # RGB hex fills for Excel status rows
MOCK = _Y["mock"]                       # Fractions of deviated / in-progress / unstarted elements
COLUMN_ALIASES = _Y["column_aliases"]   # Canonical column -> accepted input aliases
EXAGGERATION = 10                       # Scale factor for the exaggerated deviation GLB

# ---------------------------------------------------------------------------
# Stage 8 element and dataset quality scoring configuration
# ---------------------------------------------------------------------------
QUALITY = dict(
    weights=dict(coverage=0.30, density=0.20, registration=0.20, residual=0.20, inlier=0.10),
    mandatory=["coverage", "registration"],  # Missing any mandatory indicator -> UNVERIFIED
    acceptable=0.80,                         # Score >= 0.80 => ACCEPTABLE
    degraded=0.60,                           # 0.60 <= score < 0.80 => DEGRADED
    min_density=40.0,                        # Target point density (pts/m^2) for full score
    max_registration_rmse_mm=10.0,           # Registration RMSE threshold (mm)
)
