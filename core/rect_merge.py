"""Rectangle pairing for square BD armour panels.

Every mesh face is a triangle by the time trimesh hands it over, but Blender
quads on boxy geometry (decks, hull sides, tank glacis) come through as two
triangles sharing a diagonal. When those two triangles form an exact
rectangle, one BD.PanelArmor (rectangular) part can replace two
BD.PanelArmorIsoTri parts.

Detection is exact and cheap: for two adjacent coplanar triangles the shared
edge is one diagonal of the candidate quad and the two apexes form the other.
A quad is a rectangle if and only if its diagonals have equal length and the
same midpoint. That rejects parallelograms, trapezoids, and neighbouring
triangles across a grid line, so there are no false positives; only true
rectangles qualify.

This is opt-in: triangular panels can be painted individually, and merging
loses that.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Set, Tuple

import numpy as np

from .panels import Panel


@dataclass
class RectStats:
    candidates: int = 0
    rectangles: int = 0
    faces_merged: int = 0


def rect_residual(quad: np.ndarray, n: np.ndarray) -> float:
    """Max distance (m) of the four perimeter-ordered corners from the best-fit
    rectangle in the plane with normal n. 0 for an exact rectangle."""
    c = quad.mean(axis=0)
    rel = quad - c
    rel = rel - np.outer(rel @ n, n)
    c0, c1, c2, c3 = rel
    ax1 = (c1 - c0) + (c2 - c3)
    ax1 = ax1 - np.dot(ax1, n) * n
    L = np.linalg.norm(ax1)
    if L < 1e-12:
        return float("inf")
    ax1 /= L
    ax2 = np.cross(n, ax1)
    u, v = rel @ ax1, rel @ ax2
    hw, hl = np.mean(np.abs(u)), np.mean(np.abs(v))
    fitted = np.array([[-hw, -hl], [hw, -hl], [hw, hl], [-hw, hl]])
    # match by sign pattern
    err = 0.0
    for k in range(4):
        target = fitted[np.argmin(np.hypot(fitted[:, 0] - u[k], fitted[:, 1] - v[k]))]
        err = max(err, float(np.hypot(u[k] - target[0], v[k] - target[1])))
    return err


def find_rectangle_pairs(
    mesh,
    eligible: np.ndarray,
    rel_tol: float = 1e-3,
    cos_tol: float = 0.9998,
    abs_tol: float = 0.002,
) -> Tuple[List[Tuple[int, int, int, int]], RectStats]:
    """Return a list of (face_a, face_b, shared_va, shared_vb) for every
    disjoint pair of eligible faces that together form a rectangle.

    `eligible` is a bool array per face: faces that survive the area filter
    and are not being clipped by the sharp-crease trim. Greedy matching,
    largest rectangles first, so each face is used at most once.
    """
    stats = RectStats()
    faces = np.asarray(mesh.faces)
    verts = np.asarray(mesh.vertices)
    normals = np.asarray(mesh.face_normals)
    areas = np.asarray(mesh.area_faces)

    cands = []
    for (fa, fb), (va, vb) in zip(mesh.face_adjacency, mesh.face_adjacency_edges):
        if not (eligible[fa] and eligible[fb]):
            continue
        if np.dot(normals[fa], normals[fb]) < cos_tol:
            continue
        pa = next(v for v in faces[fa] if v != va and v != vb)
        pb = next(v for v in faces[fb] if v != va and v != vb)

        d1 = verts[vb] - verts[va]
        d2 = verts[pb] - verts[pa]
        L1, L2 = np.linalg.norm(d1), np.linalg.norm(d2)
        if L1 < 1e-12:
            continue
        tol = rel_tol * L1
        if abs(L1 - L2) > tol:
            continue
        m1 = (verts[va] + verts[vb]) / 2.0
        m2 = (verts[pa] + verts[pb]) / 2.0
        if np.linalg.norm(m1 - m2) > tol:
            continue
        # Equal, bisecting diagonals is necessary but on a long quad the
        # diagonal tolerance is too loose to exclude a slight parallelogram or
        # trapezoid. Also require every corner to be square (adjacent sides
        # perpendicular within ~0.06 degrees). Perimeter order: va, pa, vb, pb.
        ring = [verts[va], verts[pa], verts[vb], verts[pb]]
        square = True
        for k in range(4):
            e1 = ring[(k + 1) % 4] - ring[k]
            e2 = ring[k - 1] - ring[k]
            n1, n2 = np.linalg.norm(e1), np.linalg.norm(e2)
            if n1 < 1e-12 or n2 < 1e-12 or abs(np.dot(e1, e2)) > 1e-3 * n1 * n2:
                square = False
                break
        if not square:
            continue
        # And every corner within abs_tol of the best-fit rectangle: angles
        # alone let a 69 m strip drift by centimetres.
        if rect_residual(np.array(ring), normals[fa]) > abs_tol:
            continue
        stats.candidates += 1
        cands.append((areas[fa] + areas[fb], int(fa), int(fb), int(va), int(vb)))

    cands.sort(key=lambda c: -c[0])
    used: Set[int] = set()
    pairs = []
    for _, fa, fb, va, vb in cands:
        if fa in used or fb in used:
            continue
        used.update((fa, fb))
        pairs.append((fa, fb, va, vb))
    stats.rectangles = len(pairs)
    stats.faces_merged = 2 * len(pairs)
    return pairs, stats


def rectangle_panel(mesh, fa: int, fb: int, va: int, vb: int, mesh_axes=None) -> Panel:
    """Square-kind Panel for the rectangle formed by faces fa and fb.

    Uses the best-fit rectangle (edge-averaged axes, mean side lengths),
    which is identical for an exact rectangle and, for one that is a hair off
    square, keeps the far corners within the fit residual instead of letting
    a 0.01-degree error grow along a long strip.
    """
    panel = fit_rectangle_panel(mesh, fa, fb, mesh_axes=mesh_axes)
    panel.tags = ()
    return panel


def fit_rectangle_panel(mesh, fa: int, fb: int, mesh_axes=None) -> Panel:
    """Best-fit rectangle for two adjacent (roughly coplanar) faces, used by
    the editor's force-merge. The four quad corners are projected into the
    mean plane, the side directions are taken from the quad's own edges, and
    each side length is twice the mean absolute projection. The mesh is not
    modified; only this plate is approximate.
    """
    faces = np.asarray(mesh.faces)
    verts = np.asarray(mesh.vertices)
    shared = sorted(set(faces[fa]) & set(faces[fb]))
    if len(shared) != 2:
        raise ValueError("faces do not share an edge")
    va, vb = shared
    pa = next(v for v in faces[fa] if v not in shared)
    pb = next(v for v in faces[fb] if v not in shared)
    quad = verts[[va, pa, vb, pb]].astype(float)  # perimeter order

    n = np.asarray(mesh.face_normals)[fa] + np.asarray(mesh.face_normals)[fb]
    n = n / np.linalg.norm(n)
    c = quad.mean(axis=0)
    rel = quad - c
    rel -= np.outer(rel @ n, n)  # flatten into the mean plane

    c0, c1, c2, c3 = rel
    ax1 = (c1 - c0) + (c2 - c3)
    ax1 -= np.dot(ax1, n) * n
    ax1 /= np.linalg.norm(ax1)
    ax2 = np.cross(n, ax1)
    half1 = float(np.mean(np.abs(rel @ ax1)))
    half2 = float(np.mean(np.abs(rel @ ax2)))

    def score(e):
        if mesh_axes is None:
            return 0.0
        return (3.0 * abs(np.dot(e, mesh_axes.length_axis))
                + 2.0 * abs(np.dot(e, mesh_axes.beam_axis))
                + 1.0 * abs(np.dot(e, mesh_axes.height_axis)))

    if score(ax1) >= score(ax2):
        x, hw, hl = ax1, half1, half2
    else:
        x, hw, hl = ax2, half2, half1
    y = n
    z = np.cross(x, y)
    z /= np.linalg.norm(z)
    basis = np.column_stack([x, y, z])
    if np.linalg.det(basis) < 0:
        z = -z
        basis = np.column_stack([x, y, z])
    corners = np.vstack([c - x * hw - z * hl, c + x * hw - z * hl,
                         c + x * hw + z * hl, c - x * hw + z * hl])
    return Panel(kind="square", center=c, basis=basis,
                 dims=(2 * hl, 2 * hw, 2 * hw), vertices=corners, tags=("forced",))
