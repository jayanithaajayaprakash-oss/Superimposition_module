"""Shared 3D geometry primitives for Module 2 flyover verification.

Purpose:
    Provides stateless, reusable geometric operations shared across baseline
    loading, synthetic scan generation, deviation fitting, and GLB export:
      - Local element coordinate frames aligned to the flyover route.
      - Rodrigues axis-angle rotation matrices.
      - Parametric rigid + anisotropic-scale mesh/point deformation.
      - Capped planar mesh truncation for partially built elements.
      - Vectorised closest-point queries with optional normal-angle gating.
"""
import numpy as np
import trimesh
from shapely.geometry import MultiPoint

# Canonical order of local element axes (u, v, w) corresponding to indices (0, 1, 2)
AXES = ("length", "width", "height")


def frame_for(vertices, route_dir):
    """Build an orthonormal local element frame from its plan-view bounding rectangle.

    The minimum-area rotated rectangle of the element's XY convex hull gives two
    orthogonal plan edge vectors. The edge best aligned with `route_dir` becomes
    local `u` (length), oriented positively along the route; `v` (width) is `u`
    rotated +90 deg CCW; `w` (height) is global +Z.

    Returns:
        (3, 3) ndarray whose columns are `[u, v, w]`.
    """
    # Take the first 3 vertices of the closed 5-point rectangle ring -> 2 adjacent edges
    rect = np.array(MultiPoint(vertices[:, :2]).convex_hull.minimum_rotated_rectangle.exterior.coords)[:3]
    edges = [rect[1] - rect[0], rect[2] - rect[1]]
    # Pick the rectangle edge with largest cosine similarity to the global route vector
    u = max(edges, key=lambda a: abs(a @ route_dir) / np.linalg.norm(a))
    u = u / np.linalg.norm(u)
    u = u if u @ route_dir >= 0 else -u
    return np.array([[u[0], -u[1], 0], [u[1], u[0], 0], [0, 0, 1.0]])


def rot(rv):
    """Convert a 3D rotation vector (axis * angle in radians) to a 3x3 matrix.

    Uses Rodrigues' rotation formula:
        R = I + sin(theta) * K + (1 - cos(theta)) * K^2
    where K is the skew-symmetric cross-product matrix of the unit axis k.
    """
    angle = np.linalg.norm(rv)
    if angle < 1e-12:
        return np.eye(3)
    k = rv / angle
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(angle) * K + (1 - np.cos(angle)) * K @ K


def apply(points, c, R, size, t=(0, 0, 0), r=(0, 0, 0), d=(0, 0, 0)):
    """Apply the 9-DOF element deformation model in the element's local frame.

    Model:
        actual_local = (design_local * (1 + d / size)) @ R_rot(r).T + t
        actual_world = actual_local @ R.T + c

    Args:
        points: (N, 3) world coordinates.
        c:      (3,) element frame origin in world coordinates.
        R:      (3, 3) element orientation matrix (columns u, v, w).
        size:   (3,) planned (length, width, height) envelope in metres.
        t:      (3,) translation in element frame (m).
        r:      (3,) rotation vector in element frame (rad).
        d:      (3,) envelope size change in element frame (m).
    """
    local = (points - c) @ R
    local = (local * (1 + np.asarray(d) / size)) @ rot(np.asarray(r, float)).T + np.asarray(t)
    return local @ R.T + c


def truncate(mesh, direction, length):
    """Slice a watertight mesh to keep only the first `length` metres along `direction`.

    Used to model partially constructed elements from their starting end while
    keeping the cut face capped via earcut triangulation.
    """
    lo = (mesh.vertices @ direction).min()
    # Negative normal keeps the half-space below (lo + length) along `direction`
    return trimesh.intersections.slice_mesh_plane(
        mesh, -direction, direction * (lo + length), cap=True, engine="earcut"
    )


def closest(mesh, pts, normals=None):
    """Find the closest surface point and face normal on `mesh` for every point in `pts`.

    When `normals` are supplied, faces whose normal disagrees sharply with the
    point normal (dot product < 0.5, i.e. > 60 deg apart) receive a +10 m cost
    penalty so points do not erroneously snap to the opposite side of thin elements.

    Returns:
        (q, face_normal, distance, face_index) arrays each of length len(pts).
    """
    tri, fn = mesh.triangles, mesh.face_normals
    n, f = len(pts), len(tri)
    # Broadcast all (point, triangle) pairs for exact vectorised closest-point queries
    q = trimesh.triangles.closest_point(np.tile(tri, (n, 1, 1)), np.repeat(pts, f, axis=0)).reshape(n, f, 3)
    dist = np.linalg.norm(q - pts[:, None], axis=2)
    cost = dist if normals is None else dist + 10.0 * ((normals @ fn.T) < 0.5)
    idx = cost.argmin(1)
    rows = np.arange(n)
    return q[rows, idx], fn[idx], dist[rows, idx], idx
