"""Stage 7 design preparation: load, validate, and featurise the Module 1 baseline.

Purpose:
    Reads the planned 3D vertices CSV (plus optional `triangles.csv` and
    `support_centres.csv` sidecars), enforces design-revision governance,
    maps flexible column aliases, constructs validated Element dataclasses
    with local route-aligned frames, extracts geometric summary features,
    and builds the physical structural dependency graph (used to flag
    missing evidence when a supported superstructure element is observed).
"""
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import trimesh

from . import config as cfg
from .geometry import frame_for

log = logging.getLogger("module2")


@dataclass
class Element:
    """In-memory representation of one planned structural or road element."""

    id: str                     # Unique element identifier (e.g. "P1_Pier")
    type: str                   # Component category (e.g. "Pier", "I-Girder", "Deck")
    mesh: trimesh.Trimesh       # Closed planned solid in local metres, Z up
    R: np.ndarray               # Element local frame (3x3, columns u, v, w)
    c: np.ndarray               # Element frame origin (bbox centre in local frame)
    size: np.ndarray            # Planned (length, width, height) envelope in metres
    requirement: str            # "REQUIRED" or "CONDITIONAL" from config.REQUIREMENT
    datum: float                # Constant offset (datum_Z_m - Z_m) back to project datum

    @property
    def build_axis(self):
        """Primary construction growth axis index: 2 (height) for vertical, 0 (length) otherwise."""
        return 2 if self.type in cfg.VERTICAL_TYPES else 0


# ---------------------------------------------------------------------------
# Revision governance, integrity hashing, and schema normalisation
# ---------------------------------------------------------------------------

def select_revision(registry, on_date, allow_unapproved=False):
    """Select the latest eligible design revision effective on or before `on_date`.

    Superseded revisions are always rejected. Unapproved revisions are rejected
    unless `allow_unapproved=True` is explicitly passed (used for Module 1 demo data).
    """
    ok = [
        r for r in registry
        if r["effective"] <= on_date
        and r["approval"] != "SUPERSEDED"
        and (allow_unapproved or r["approval"] == "APPROVED")
    ]
    if not ok:
        raise ValueError("No eligible design revision (unapproved or superseded revisions are rejected)")
    return max(ok, key=lambda r: r["effective"])


def sha256(path):
    """Return the hex SHA-256 digest of a file for provenance tracking."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def adapt(frame, required, path):
    """Rename recognised column aliases onto canonical names and verify completeness."""
    lower = {c.lower().strip(): c for c in frame.columns}
    for want in required:
        if want in frame.columns:
            continue
        for alias in [want] + cfg.COLUMN_ALIASES.get(want, []):
            if alias.lower() in lower:
                log.warning("%s: column '%s' used as '%s'", path.name, lower[alias.lower()], want)
                frame = frame.rename(columns={lower[alias.lower()]: want})
                break
    missing = [c for c in required if c not in frame.columns]
    if missing:
        raise ValueError(f"{path.name}: missing required columns {missing}; add aliases in config.yaml")
    return frame


# ---------------------------------------------------------------------------
# Sidecar loaders (supports and triangle connectivity)
# ---------------------------------------------------------------------------

def supports_from(v, path):
    """Load `support_centres.csv` beside `path`, or derive approximate supports from vertices."""
    side = path.parent / "support_centres.csv"
    if side.exists():
        return pd.read_csv(side, encoding="utf-8-sig")
    log.warning("support_centres.csv not found; supports derived from element centres, coordinates stay local")
    g = v[v.type.isin(["PileCap", "Pier", "Abutment"])].copy()
    if g.empty:
        g = v.copy()
    g["support"] = g.element.str.split("_").str[0]
    s = g.groupby("support", sort=False)[["X_m", "Y_m"]].mean().reset_index()
    step = np.r_[0, np.linalg.norm(np.diff(s[["X_m", "Y_m"]].values, axis=0), axis=1)]
    return s.assign(cumulative_chord_m=step.cumsum(), Easting_m=s.X_m, Northing_m=s.Y_m)


def _compute_route_direction(supports):
    """Compute the unit XY vector running from the first support to the last."""
    route = supports[["X_m", "Y_m"]].values[-1] - supports[["X_m", "Y_m"]].values[0]
    norm = np.linalg.norm(route)
    return route / norm if norm > 1e-6 else np.array([0.0, 1.0])


def _load_triangles(path, vertices):
    """Load sidecar triangle connectivity CSV, falling back to per-element convex hulls.

    When falling back to convex hulls, the vertex table is rebuilt from the hull
    vertices so that triangle vertex indices remain strictly aligned.

    Returns:
        (vertices_df, triangles_df, triangles_path_or_None)
    """
    tp = next((p for p in (path.with_suffix(".triangles.csv"), path.parent / "triangles.csv") if p.exists()), None)
    if tp:
        return vertices, pd.read_csv(tp, encoding="utf-8-sig"), tp

    log.warning("No triangles.csv beside the planned file; using convex hulls (concave sections will be wrong)")
    hulls = {
        k: trimesh.convex.convex_hull(g.sort_values("vertex")[["X_m", "Y_m", "Z_m"]].values)
        for k, g in vertices.groupby("element", sort=False)
    }
    triangles = pd.DataFrame([
        dict(element=k, face=i, v0=f[0], v1=f[1], v2=f[2])
        for k, h in hulls.items()
        for i, f in enumerate(h.faces)
    ])
    # Rebuild vertices from hulls so vertex indices match hull.faces exactly
    rebuilt_v = pd.concat([
        pd.DataFrame(h.vertices, columns=["X_m", "Y_m", "Z_m"]).assign(
            element=k,
            type=vertices[vertices.element == k].type.iloc[0],
            vertex=range(len(h.vertices)),
            datum_Z_m=h.vertices[:, 2],
        )
        for k, h in hulls.items()
    ], ignore_index=True)
    return rebuilt_v, triangles, None


def _build_elements(vertices, triangles, route):
    """Construct validated Element objects and collect any mesh integrity issues."""
    faces = {k: g.sort_values("face")[["v0", "v1", "v2"]].values for k, g in triangles.groupby("element")}
    elements, issues = {}, []
    for name, g in vertices.groupby("element", sort=False):
        g = g.sort_values("vertex")
        pts = g[["X_m", "Y_m", "Z_m"]].values.astype(float)
        mesh = trimesh.Trimesh(pts, faces[name], process=False)
        if not (mesh.is_watertight and mesh.volume > 0):
            issues.append(f"{name}: not a closed positive-volume solid")
        R = frame_for(pts, route)
        local = pts @ R
        c = R @ ((local.max(0) + local.min(0)) / 2)
        kind = g.type.iloc[0]
        elements[name] = Element(
            id=name,
            type=kind,
            mesh=mesh,
            R=R,
            c=c,
            size=np.ptp(local, axis=0),
            requirement=cfg.REQUIREMENT.get(kind, cfg.REQUIREMENT["default"]),
            datum=float(g.datum_Z_m.iloc[0] - g.Z_m.iloc[0]),
        )
    return elements, issues


# ---------------------------------------------------------------------------
# Public baseline loader, feature extractor, and dependency graph
# ---------------------------------------------------------------------------

def load(path):
    """Load, validate, and build the planned flyover baseline from `path`.

    Returns:
        (elements_dict, supports_df, metadata_dict)
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Planned file not found: {path}")
    revision = select_revision([cfg.DESIGN], cfg.SURVEY_DATE, cfg.ALLOW_UNAPPROVED_BASELINE)
    v = adapt(pd.read_csv(path, encoding="utf-8-sig"), ["element", "type", "vertex", "X_m", "Y_m", "Z_m"], path)
    if "datum_Z_m" not in v.columns:
        v["datum_Z_m"] = v.Z_m
    if v[["X_m", "Y_m", "Z_m"]].isna().any().any() or v.duplicated(["element", "vertex"]).any():
        raise ValueError("Missing coordinates or duplicate element/vertex identity")

    v, t, tp = _load_triangles(path, v)
    sup = supports_from(v, path)
    route = _compute_route_direction(sup)
    elements, issues = _build_elements(v, t, route)

    meta = dict(
        file=str(path),
        vertices=len(v),
        elements=len(elements),
        triangles=len(t),
        revision=revision,
        issues=issues,
        sha256={p.name: sha256(p) for p in (path, tp) if p},
        warnings=[
            f"{k} is {revision[k]}"
            for k in ("crs", "vertical_datum", "approval")
            if revision[k] in ("UNCONFIRMED", "UNAPPROVED")
        ],
    )
    return elements, sup, meta


def features(el):
    """Extract geometric summary features (dimensions, surface groups, centreline) for one element."""
    m = el.mesh
    # Group faces sharing the same rounded normal vector to count planar/surface facets
    normals, inv = np.unique(np.round(m.face_normals, 3), axis=0, return_inverse=True)
    areas = np.bincount(inv.ravel(), m.area_faces)
    u = el.R[:, el.build_axis]
    half = el.size[el.build_axis] / 2
    return dict(
        id=el.id,
        type=el.type,
        requirement=el.requirement,
        length_m=el.size[0],
        width_m=el.size[1],
        height_m=el.size[2],
        volume_m3=m.volume,
        surface_area_m2=m.area,
        plan_area_m2=m.area_faces[m.face_normals[:, 2] > .7].sum(),
        surface_groups=len(normals),
        largest_face_group_m2=areas.max(),
        centreline_start=(el.c - u * half).tolist(),
        centreline_end=(el.c + u * half).tolist(),
        footprint_bounds=m.bounds[:, :2].tolist(),
    )


def dependents(elements, supports):
    """Return mapping `element_id -> [dependent_element_ids]` that physically sit atop it.

    Used to flag `expected_but_not_observed` elements: e.g., if a PierCap is
    observed in the scan, the Pier supporting it is expected to have been built.
    """
    dep = {e: [] for e in elements}
    for e, el in elements.items():
        p = e.split("_")
        if el.type == "Bearing":
            dep[e] = [f"{p[0]}_{p[1]}"]
        elif el.type == "Pedestal":
            dep[e] = [e.replace("_Pedestal", "_Bearing")]
        elif el.type == "Pile":
            dep[e] = [f"{p[0]}_PileCap"]
        elif el.type == "PileCap":
            dep[e] = [f"{p[0]}_Pier", f"{p[0]}_Abutment"]
        elif el.type == "Pier":
            dep[e] = [f"{p[0]}_PierCap"]
        elif el.type == "I-Girder":
            dep[e] = [f"{p[0]}_Deck"]
        elif el.type == "Deck":
            dep[e] = [f"{p[0]}_Pavement"]
        # Filter to elements actually present in the loaded baseline
        dep[e] = [d for d in dep[e] if d in elements]
    return dep
