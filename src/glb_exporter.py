"""3D GLB visualization exporter for Module 2 superimposition and deviation heatmaps.

Purpose:
    Generates three GLB deliverables in glTF Y-up coordinates `(X, Z, -Y)`:
      1. `superimposition_visual.glb`          - True-scale opaque colour-coded solids.
      2. `superimposition_exaggerated_x10.glb` - Deviated elements exaggerated 10x for review.
      3. `deviation_heatmap.glb` (+ PNG legend) - Vertex-coloured signed distance to design.

Design notes:
    - All status materials are OPAQUE and non-overlapping (deviations use thin edge
      bars for their planned pose; partial elements show only the unbuilt remainder gray).
    - Thin road layers receive small display-only Z lifts (`LIFT`) to prevent z-fighting.
    - Exact sRGB hex colours are converted to linear RGBA because glTF uses linear PBR space.
"""
import json
import struct

import numpy as np
import trimesh

from . import config as cfg
from .geometry import apply, closest

# Right-handed rotation mapping engineering Z-up (x, y, z) -> glTF Y-up (x, z, -y)
Y_UP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)

# Display-only vertical offsets (m) preventing z-fighting between thin stacked road layers
LIFT = {"Pavement": 0.04, "LaneLine": 0.09, "EdgeLine": 0.09}


# ---------------------------------------------------------------------------
# glTF colour, material, and binary patching helpers
# ---------------------------------------------------------------------------

def linear_rgba(hex_colour, alpha=1.0):
    """Convert an sRGB hex string (e.g. '#2ECC71') to linear RGBA floats for glTF PBR."""
    s = np.array([int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    # Standard IEC 61966-2-1 inverse sRGB transfer function
    lin = np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4)
    return [round(float(v), 6) for v in lin] + [alpha]


def _solid(vertices, faces, material):
    """Convert Z-up vertices/faces to a flat-shaded Y-up trimesh with named PBR material."""
    m = trimesh.Trimesh(vertices @ Y_UP.T, faces, process=False)
    m.update_faces(m.area_faces > 1e-8)  # Drop zero-area cut slivers lacking valid normals
    m.unmerge_vertices()                 # Duplicate shared vertices for crisp flat shading
    m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(name=material))
    return m


def _write(scene, path, materials, extras):
    """Export `scene` to GLB, then patch the JSON chunk with exact colours, opacity, and extras."""
    data = scene.export(file_type="glb", include_normals=True)
    # GLB binary header: 12 bytes magic/version/length, then 4-byte chunk len + 4-byte type
    json_len = struct.unpack("<I", data[12:16])[0]
    doc, rest = json.loads(data[20:20 + json_len]), data[20 + json_len:]

    for mat in doc["materials"]:
        rgba, blend = materials[mat["name"]]
        mat.update(
            pbrMetallicRoughness=dict(baseColorFactor=rgba, metallicFactor=0.0, roughnessFactor=0.9),
            doubleSided=True,
            alphaMode="BLEND" if blend else "OPAQUE",
        )
    for node in doc["nodes"]:
        if node.get("name") in extras:
            node["extras"] = extras[node["name"]]
    doc["asset"]["extras"] = dict(
        synthetic=True,
        units="m",
        frame="local; glTF Y-up = (X, Z, -Y)",
        legend=cfg.STATUS_COLORS,
    )

    # glTF spec requires JSON chunk length padded with spaces to a 4-byte boundary
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, 20 + len(js) + len(rest))
        + struct.pack("<I4s", len(js), b"JSON")
        + js
        + rest
    )


def _group(scene, name):
    """Create a named parent node in the scene graph for per-layer visibility toggles."""
    scene.graph.update(frame_from=scene.graph.base_frame, frame_to=name, matrix=np.eye(4))


# ---------------------------------------------------------------------------
# Planned wireframe outline and superimposition GLB builders
# ---------------------------------------------------------------------------

def outline(mesh, radius=0.045, angle_deg=20):
    """Convert sharp feature edges of `mesh` into thin opaque rectangular prism bars.

    Shows the planned pose of a deviated element without enclosing the as-built solid.
    """
    m = mesh.copy()
    m.merge_vertices()
    edges = m.face_adjacency_edges[m.face_adjacency_angles > np.radians(angle_deg)]
    bars = [
        trimesh.creation.cylinder(radius=radius, segment=[a, b], sections=4)
        for a, b in m.vertices[edges]
        if np.linalg.norm(b - a) > 1e-4
    ]
    return trimesh.util.concatenate(bars)


def _add_planned_geometry(add, key, el, r, lift, planned_meta):
    """Add gray planned-pose geometry: full solid if unobserved, outline if deviated, remainder if partial."""
    if r["status"] == "DEVIATION":
        bars = outline(el.mesh)
        add("Planned_Outline_of_Deviations", f"{key}__PLANNED_OUTLINE", bars.vertices + lift, bars.faces,
            "PLANNED", planned_meta)
    if r["built_fraction"] < 1:
        # Keep only the unbuilt tail along the construction build axis
        direction = el.R[:, el.build_axis]
        start = (el.mesh.vertices @ direction).min()
        rest = trimesh.intersections.slice_mesh_plane(
            el.mesh,
            direction,
            direction * (start + r["built_fraction"] * el.size[el.build_axis]),
            cap=True,
            engine="earcut",
        )
        if len(rest.faces):
            add("Planned_Remaining", f"{key}__PLANNED_REMAINING", rest.vertices + lift, rest.faces,
                "PLANNED", planned_meta)


def _actual_vertices_and_faces(el, r, m, exaggeration):
    """Return actual mesh geometry, optionally exaggerating deviations for visual inspection."""
    if exaggeration == 1 or r["status"] != "DEVIATION":
        return m.vertices, m.faces
    p = r["params"]
    t, rv, d = (np.array(p[k]) * exaggeration for k in "trd")
    # Clamp exaggerated shrinkage to avoid inverting the solid
    d = np.maximum(d, -0.6 * el.size)
    base = el.mesh if r["built_fraction"] >= 1 else m
    return apply(base.vertices, el.c, el.R, el.size, t, rv, d), base.faces


def export(elements, results, actual, path, exaggeration=1):
    """Export the colour-coded planned-vs-actual superimposition GLB to `path`."""
    scene, extras = trimesh.Scene(), {}
    materials = {k: (linear_rgba(v), False) for k, v in cfg.STATUS_COLORS.items()}

    def add(group, name, vertices, faces, material, meta):
        if group not in scene.graph.nodes:
            _group(scene, group)
        scene.add_geometry(_solid(vertices, faces, material), node_name=name, geom_name=name,
                           parent_node_name=group)
        extras[name] = meta

    for key, el in elements.items():
        r, m = results[key], actual[key]
        lift = np.array([0, 0, LIFT.get(el.type, 0.0)])
        planned_meta = dict(
            element_id=key, type=el.type, role="planned", status=r["status"], display_lift_m=float(lift[2])
        )
        if m is None:
            tag = "MISSING" if r["expected_but_not_observed"] else "NOT_OBSERVED"
            add(f"Planned_{tag}", f"{key}__{tag}", el.mesh.vertices + lift, el.mesh.faces, "PLANNED", planned_meta)
            continue

        _add_planned_geometry(add, key, el, r, lift, planned_meta)
        verts, faces = _actual_vertices_and_faces(el, r, m, exaggeration)
        actual_meta = dict(
            element_id=key,
            type=el.type,
            role="actual",
            status=r["status"],
            progress_pct=round(r["progress_pct"], 1),
            coverage_pct=round(r["coverage_pct"], 1),
            shift_mm=[round(v, 1) for v in r["shift_mm"]],
            size_change_mm=[round(v, 1) for v in r["d_mm"]],
            tilt_mm=round(r["tilt_mm"], 1),
            reasons=r["reasons"],
            display_lift_m=float(lift[2]),
            display_exaggeration=exaggeration,
        )
        add(f"Actual_{r['status']}", f"{key}__{r['status']}", verts + lift, faces, r["status"], actual_meta)

    _write(scene, path, materials, extras)


# ---------------------------------------------------------------------------
# Signed-distance deviation heatmap GLB and legend exporter
# ---------------------------------------------------------------------------

def _diverging(x):
    """Map normalised signed deviation in `[-1, 1]` to RGB (purple -> white -> orange)."""
    lo, mid, hi = np.array([94, 60, 153]), np.array([247, 247, 247]), np.array([230, 97, 1])
    w = np.abs(x)[:, None]
    return (mid * (1 - w) + np.where(x[:, None] < 0, lo, hi) * w).astype(np.uint8)


def export_heatmap(elements, results, actual, path, limit_mm=100):
    """Export a vertex-coloured signed-deviation heatmap GLB and its companion PNG legend."""
    scene = trimesh.Scene()
    for key, el in elements.items():
        m = actual[key]
        if m is None:
            v, f = el.mesh.vertices, el.mesh.faces
            col = np.tile([128, 128, 128, 255], (len(v), 1))  # Neutral grey = no data
        else:
            v, f = m.vertices, m.faces
            if results[key]["status"] == "DEVIATION":
                # Subdivide deviated faces so vertex colour gradients vary smoothly across surfaces
                v, f = trimesh.remesh.subdivide_to_size(v, f, max_edge=0.6, max_iter=12)
            q, normal, dist, _ = closest(el.mesh, v)
            signed = np.where(((v - q) * normal).sum(1) < 0, -dist, dist) * 1000
            col = np.column_stack((_diverging(np.clip(signed / limit_mm, -1, 1)), np.full(len(v), 255)))
        mesh = trimesh.Trimesh(v @ Y_UP.T, f, process=False)
        mesh.visual.vertex_colors = col.astype(np.uint8)
        scene.add_geometry(mesh, node_name=key, geom_name=key)

    scene.export(path)
    _legend(path.with_name("deviation_heatmap_legend.png"), limit_mm)


def _legend(path, limit):
    """Render a horizontal colourbar PNG documenting the heatmap sign convention and range."""
    import matplotlib
    matplotlib.use("Agg")  # Non-interactive backend for headless execution
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap, Normalize

    fig, ax = plt.subplots(figsize=(6, 1.3))
    cmap = ListedColormap(_diverging(np.linspace(-1, 1, 256)) / 255)
    bar = fig.colorbar(matplotlib.cm.ScalarMappable(Normalize(-limit, limit), cmap), cax=ax, orientation="horizontal")
    bar.set_label(
        f"Signed deviation from design surface (mm), saturates at ±{limit}. "
        "Position tolerance ±30 (lines ±50). Grey = no data"
    )
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
