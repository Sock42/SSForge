"""Sharp-crease trimming for thick armour plates.

With flush placement (outer face on the mesh surface, thickness inward), two
plates meeting at a convex crease with interior dihedral angle phi < 90 deg
poke through each other: each plate's inner corner sits t*cos(phi) outside the
neighbour's outer face.

The fix is a lap joint along each such crease. One side (the "cap", the
larger of the two edge-owning faces) is set back t/tan(phi) so its inner
corner lands exactly on the other side's outer plane; the other side (the
"tuck") is set back t/sin(phi) so its end sits entirely underneath the cap.
The crease becomes a flat exactly one plate thick and nothing pokes through.

A set-back is a half-plane constraint in the plane of the face: keep only the
part of the face at least `s` from the crease line. It applies to the face that
owns the crease edge AND to every coplanar face that merely touches the crease
at a vertex (the other half of a quad, for instance), otherwise that face's
corner still runs to the mesh vertex and pokes through. Clipping a corner off
a triangle leaves a quad, which is fan-triangulated into two panels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

import numpy as np


@dataclass
class CreaseInfo:
    """One sharp crease, for the editor: endpoints, midpoint (its key), and
    which side caps."""
    a: Tuple[float, float, float]
    b: Tuple[float, float, float]
    mid: Tuple[float, float, float]
    cap_face: int
    tuck_face: int
    cap_normal: Tuple[float, float, float]
    tuck_normal: Tuple[float, float, float]
    phi_deg: float
    skipped: bool = False
    flipped: bool = False


@dataclass
class TrimStats:
    sharp_creases: int = 0
    faces_trimmed: int = 0
    corner_faces_trimmed: int = 0
    extra_panels: int = 0
    insets_clamped: int = 0
    faces_skipped: int = 0
    max_setback_m: float = 0.0
    notes: List[str] = field(default_factory=list)
    creases: List[CreaseInfo] = field(default_factory=list)


@dataclass
class _Constraint:
    """Keep points p of a face with (p - origin) . inward >= setback."""

    origin: np.ndarray
    inward: np.ndarray  # unit, in the face plane, perpendicular to the crease
    setback: float


# --------------------------------------------------------------------------- #
# Polygon helpers
# --------------------------------------------------------------------------- #


def _poly_area_vec(poly: np.ndarray) -> np.ndarray:
    n = np.zeros(3)
    for i in range(len(poly)):
        n += np.cross(poly[i], poly[(i + 1) % len(poly)])
    return 0.5 * n


def _clip_half_plane(poly: np.ndarray, c: _Constraint) -> np.ndarray:
    """Sutherland-Hodgman clip of a convex planar polygon by one half-plane."""
    if len(poly) == 0:
        return poly
    out = []
    n = len(poly)
    d = [np.dot(p - c.origin, c.inward) - c.setback for p in poly]
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        da, db = d[i], d[(i + 1) % n]
        if da >= 0:
            out.append(a)
        if (da >= 0) != (db >= 0):
            t = da / (da - db)
            out.append(a + t * (b - a))
    return np.array(out) if out else np.zeros((0, 3))


def _fan_triangulate(poly: np.ndarray) -> List[np.ndarray]:
    """Split a convex polygon into triangles, choosing the fan origin that
    maximises the smallest triangle (avoids needless slivers)."""
    n = len(poly)
    if n < 3:
        return []
    if n == 3:
        return [poly]
    best, best_min = None, -1.0
    for start in range(n):
        tris = []
        mins = np.inf
        for k in range(1, n - 1):
            tri = np.array(
                [poly[start], poly[(start + k) % n], poly[(start + k + 1) % n]]
            )
            tris.append(tri)
            mins = min(mins, np.linalg.norm(_poly_area_vec(tri)))
        if mins > best_min:
            best, best_min = tris, mins
    return best


# --------------------------------------------------------------------------- #
# Crease analysis
# --------------------------------------------------------------------------- #


def _crease_frame(verts, faces, normals, face_idx, va, vb):
    """Origin and in-plane inward direction (away from crease AB) for a face."""
    a, b = verts[va], verts[vb]
    d = b - a
    d = d / max(np.linalg.norm(d), 1e-12)
    n = normals[face_idx]
    w = np.cross(n, d)
    w = w / max(np.linalg.norm(w), 1e-12)
    apex = next(v for v in faces[face_idx] if v != va and v != vb)
    if np.dot(verts[apex] - a, w) < 0:
        w = -w
    return a, w


def _coplanar_vertex_neighbours(
    mesh, face_idx, va, vb, exclude, normals, verts, faces, face_mask,
    cos_tol=0.9998, plane_tol=1e-3,
) -> List[int]:
    """Faces other than `exclude` that share vertex va or vb with the crease and
    lie in the same plane as `face_idx`."""
    n = normals[face_idx]
    a = verts[va]
    cands = set()
    vf = mesh.vertex_faces
    for v in (va, vb):
        for f in vf[v]:
            if f < 0:
                break
            cands.add(int(f))
    out = []
    for f in cands:
        if f in exclude:
            continue
        if face_mask is not None and not face_mask[f]:
            continue
        if np.dot(normals[f], n) < cos_tol:
            continue
        if any(abs(np.dot(verts[v] - a, n)) > plane_tol for v in faces[f]):
            continue
        out.append(f)
    return out


def compute_sharp_crease_constraints(
    mesh,
    plate_thickness_m: float,
    min_poke_m: float = 0.001,
    face_mask=None,
    overrides=None,
) -> Tuple[Dict[int, List[_Constraint]], Dict[int, bool], TrimStats]:
    """For every sharp convex crease, build the half-plane constraints for the
    two edge-owning faces and for any coplanar faces touching the crease at a
    vertex.

    Returns (face_index -> constraints, face_index -> is_corner_only, stats).
    Only creases whose poke-through t*cos(phi) exceeds `min_poke_m` count, so
    90-degree box corners and gentle curvature are untouched. `face_mask`
    marks faces that will actually be emitted; creases where either owner is
    masked are skipped, as are masked coplanar neighbours.
    """
    from .edits import match_crease

    stats = TrimStats()
    constraints: Dict[int, List[_Constraint]] = {}
    corner_only: Dict[int, bool] = {}

    faces = np.asarray(mesh.faces)
    verts = np.asarray(mesh.vertices)
    normals = np.asarray(mesh.face_normals)
    areas = np.asarray(mesh.area_faces)
    t = float(plate_thickness_m)
    if t <= 0:
        return constraints, corner_only, stats

    def add(face, origin, inward, setback, is_corner):
        constraints.setdefault(int(face), []).append(
            _Constraint(origin=origin, inward=inward, setback=float(setback))
        )
        # A face is "corner only" if it never owns a crease edge
        corner_only[int(face)] = corner_only.get(int(face), True) and is_corner

    for (fa, fb), (va, vb) in zip(mesh.face_adjacency, mesh.face_adjacency_edges):
        if face_mask is not None and not (face_mask[fa] and face_mask[fb]):
            continue
        na, nb = normals[fa], normals[fb]
        cos_n = float(np.clip(np.dot(na, nb), -1.0, 1.0))
        phi = np.pi - np.arccos(cos_n)  # interior dihedral: flat = pi, knife = 0

        poke = t * np.cos(phi)
        if poke <= min_poke_m:
            continue

        # Convex only: face B's apex must be on the inside of face A's plane
        apex_b = next(v for v in faces[fb] if v != va and v != vb)
        if np.dot(verts[apex_b] - verts[va], na) >= 0:
            continue

        sin_phi, tan_phi = np.sin(phi), np.tan(phi)
        if sin_phi < 1e-6 or tan_phi < 1e-6:
            stats.faces_skipped += 1
            continue

        cap, tuck = (fa, fb) if areas[fa] >= areas[fb] else (fb, fa)
        mid = (verts[va] + verts[vb]) / 2.0
        hits = match_crease(overrides, mid) if overrides else {}
        flipped = "flip_cap" in hits
        if flipped:
            cap, tuck = tuck, cap
        info = CreaseInfo(
            a=tuple(map(float, verts[va])), b=tuple(map(float, verts[vb])),
            mid=tuple(map(float, mid)), cap_face=int(cap), tuck_face=int(tuck),
            cap_normal=tuple(map(float, normals[cap])),
            tuck_normal=tuple(map(float, normals[tuck])),
            phi_deg=float(np.degrees(phi)), skipped="no_trim" in hits, flipped=flipped,
        )
        stats.creases.append(info)
        if info.skipped:
            continue
        setbacks = {int(cap): t / tan_phi, int(tuck): t / sin_phi}
        stats.sharp_creases += 1
        stats.max_setback_m = max(stats.max_setback_m, t / sin_phi)

        for side in (int(cap), int(tuck)):
            origin, inward = _crease_frame(verts, faces, normals, side, va, vb)
            s = setbacks[side]
            add(side, origin, inward, s, is_corner=False)
            for g in _coplanar_vertex_neighbours(
                mesh, side, va, vb, {int(fa), int(fb)},
                normals, verts, faces, face_mask,
            ):
                add(g, origin, inward, s, is_corner=True)

    return constraints, corner_only, stats


def apply_constraints(
    mesh,
    constraints: Dict[int, List[_Constraint]],
    corner_only: Dict[int, bool],
    stats: TrimStats,
    max_frac: float = 0.4,
) -> Dict[int, List[np.ndarray]]:
    """Clip each constrained face and fan-triangulate the result.

    Returns face_index -> list of (3,3) triangles. Each set-back is capped at
    `max_frac` of the face's extent along the inward direction so small faces
    can't be clipped away; clamped set-backs are counted in stats.
    """
    verts = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    out: Dict[int, List[np.ndarray]] = {}

    for fi, cons in constraints.items():
        poly = verts[faces[fi]].astype(float).copy()
        orig_area = np.linalg.norm(_poly_area_vec(poly))
        for c in cons:
            if len(poly) < 3:
                break
            extents = [np.dot(p - c.origin, c.inward) for p in poly]
            h_max = max(extents)
            if h_max <= 0:
                continue  # face lies entirely on the crease side; not ours
            s = c.setback
            if s > max_frac * h_max:
                s = max_frac * h_max
                stats.insets_clamped += 1
            poly = _clip_half_plane(
                poly, _Constraint(origin=c.origin, inward=c.inward, setback=s)
            )
        tris = _fan_triangulate(poly)
        # Drop numerically dead slivers
        tris = [
            tri for tri in tris
            if np.linalg.norm(_poly_area_vec(tri)) > 1e-9 * max(orig_area, 1e-12)
        ]
        if not tris:
            stats.faces_skipped += 1
            continue
        out[fi] = tris
        stats.faces_trimmed += 1
        if corner_only.get(fi, False):
            stats.corner_faces_trimmed += 1
        stats.extra_panels += len(tris) - 1

    return out


def trim_sharp_creases(
    mesh, plate_thickness_m: float, max_frac: float = 0.4, face_mask=None, overrides=None
) -> Tuple[Dict[int, List[np.ndarray]], TrimStats]:
    """Convenience wrapper: returns (face_index -> list of triangles, stats)."""
    constraints, corner_only, stats = compute_sharp_crease_constraints(
        mesh, plate_thickness_m, face_mask=face_mask, overrides=overrides
    )
    trimmed = apply_constraints(mesh, constraints, corner_only, stats, max_frac)
    return trimmed, stats
