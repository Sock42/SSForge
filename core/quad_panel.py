"""User-placed panels from picked vertices ("quad panel" edits).

Pick four vertices and get one rectangular panel; pick three and get one
triangle. The panel is subtracted from the flat regions it covers and the
leftovers are re-triangulated, so nothing is double-plated. The regions may
be slightly non-coplanar (a hull plate bent by a degree): everything is
projected into the panel's plane, so slivers near the far edges can sit a few
millimetres off the true surface, which is within plate thickness.

Edit format:  {"op": "quad_panel", "data": {"points": [[x,y,z], ...], "exact": false}}
  points  3 or 4 vertex positions (matched to mesh vertices within tolerance,
          but any positions work)
  exact   keep the rectangle exactly as picked (no clipping to the surface).
          Default clips it to the picked area and the covered surface.
  close   re-triangulate whatever is left of the replaced plates so the
          surface stays closed. Defaults to (not exact): a Flush fill closes,
          an Exact fill is just the panel. The editor's "rectangle from 3
          corners" passes exact=True, close=True: your corners, and the gap
          gets triangles.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely.geometry import Polygon, MultiPolygon, box
from shapely.ops import unary_union

from .panels import Panel
from .rect_decompose import Frame, largest_rectangle, _region_polygon
from .tri_to_panel import panel_from_triangle

MAX_TILT_DEG = 3.0
MIN_SLIVER_AREA = 2e-4    # m^2; leftovers smaller than this are invisible and not worth a part
MIN_SLIVER_WIDTH = 0.005  # m; a strip thinner than this (its shortest altitude) is a hairline


def _too_thin(t3: np.ndarray) -> bool:
    area = np.linalg.norm(np.cross(t3[1] - t3[0], t3[2] - t3[0])) / 2
    if area < MIN_SLIVER_AREA:
        return True
    longest = max(np.linalg.norm(t3[(i + 1) % 3] - t3[i]) for i in range(3))
    return (2 * area / longest) < MIN_SLIVER_WIDTH


@dataclass
class QuadResult:
    panels: List[Panel] = field(default_factory=list)
    slivers: List[Tuple[int, np.ndarray, list]] = field(default_factory=list)  # (face, tri, key)
    consumed: set = field(default_factory=set)
    notes: List[str] = field(default_factory=list)


def _fit_plane(pts: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    c = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - c)
    n = vt[-1]
    n = n / np.linalg.norm(n)
    dev = float(np.max(np.abs((pts - c) @ n)))
    return c, n, dev


def _fit_rectangle_2d(p2: np.ndarray) -> Tuple[np.ndarray, float, float, float]:
    """Best-fit rectangle through 4 corners in 2D (perimeter order).
    Returns (centre, angle of the width axis, half_w, half_l)."""
    c = p2.mean(axis=0)
    rel = p2 - c
    c0, c1, c2, c3 = rel
    ax = (c1 - c0) + (c2 - c3)
    ang = float(np.arctan2(ax[1], ax[0]))
    u = np.array([np.cos(ang), np.sin(ang)])
    v = np.array([-u[1], u[0]])
    return c, ang, float(np.mean(np.abs(rel @ u))), float(np.mean(np.abs(rel @ v)))


def _order_perimeter(p2: np.ndarray) -> np.ndarray:
    """Order 4 points around their centroid so they form a simple quad."""
    c = p2.mean(axis=0)
    ang = np.arctan2(p2[:, 1] - c[1], p2[:, 0] - c[0])
    return p2[np.argsort(ang)]


def _triangle_panel(t3: np.ndarray, n: np.ndarray, mesh, face_idx, mesh_axes):
    """Triangle panel from three points with outward normal n. Uses the
    mesh face's normal when one is available (panel_from_triangle needs a
    face index), otherwise a temporary one-face mesh."""
    if face_idx is not None:
        return panel_from_triangle(t3[0], t3[1], t3[2], mesh, face_idx, mesh_axes=mesh_axes)
    import trimesh
    tmp = trimesh.Trimesh(t3, np.array([[0, 1, 2]]), process=False)
    if np.dot(tmp.face_normals[0], n) < 0:
        tmp = trimesh.Trimesh(t3[::-1], np.array([[0, 1, 2]]), process=False)
        t3 = t3[::-1]
    return panel_from_triangle(t3[0], t3[1], t3[2], tmp, 0, mesh_axes=mesh_axes)


def apply_quad_edits(mesh, trimmed_faces: Dict[int, List[np.ndarray]], eligible: np.ndarray,
                     edits, regions: List[List[int]], mesh_axes=None) -> QuadResult:
    """Apply every quad_panel edit. `regions` are the flat regions (any size)
    over the eligible faces; a face outside every region is its own region."""
    from trimesh.creation import triangulate_polygon

    res = QuadResult()
    verts = np.asarray(mesh.vertices, float)
    faces = np.asarray(mesh.faces)
    normals = np.asarray(mesh.face_normals)
    centers = np.asarray(mesh.triangles_center)
    region_of: Dict[int, int] = {}
    for ri, r in enumerate(regions):
        for f in r:
            region_of[f] = ri

    for ei, e in enumerate(edits.edits):
        if e.op != "quad_panel":
            continue
        edit_index = int(e.data.get("mirror_of", ei))
        pts = np.asarray(e.data["points"], float)
        # Snap to mesh vertices when the pick is close to one
        for i in range(len(pts)):
            d = np.linalg.norm(verts - pts[i], axis=1)
            j = int(np.argmin(d))
            if d[j] <= 0.02:
                pts[i] = verts[j]
        exact = bool(e.data.get("exact", False))
        close = bool(e.data.get("close", not exact))
        if pts.shape[0] not in (3, 4):
            res.notes.append("quad_panel needs 3 or 4 points")
            continue
        c, n, dev = _fit_plane(pts)
        diag = float(np.max(np.linalg.norm(pts[:, None] - pts[None], axis=2)))
        tilt = float(np.degrees(np.arctan2(2 * dev, max(diag, 1e-9))))
        if pts.shape[0] == 4 and tilt > MAX_TILT_DEG:
            res.notes.append(f"quad_panel skipped: corners are {tilt:.1f} deg out of plane (limit {MAX_TILT_DEG})")
            continue

        # Faces the panel covers: coplanar-ish, same facing, overlapping in plane
        cos_tol = np.cos(np.radians(MAX_TILT_DEG))
        plane_tol = max(0.02, dev + 0.5 * diag * np.tan(np.radians(MAX_TILT_DEG)))
        near = [f for f in range(len(faces)) if eligible[f] and f not in res.consumed
                and abs(np.dot(normals[f], n)) > cos_tol
                and all(abs(np.dot(verts[v] - c, n)) <= plane_tol for v in faces[f])]
        if not near and not exact:
            res.notes.append("quad_panel skipped: no plates under those points (use Exact fill for a hole)")
            continue
        # Orient the normal: with the covered faces, or for a hole, away from
        # the mesh centre (or the editor's hint)
        if near:
            if np.mean([np.dot(normals[f], n) for f in near]) < 0:
                n = -n
        else:
            hint = np.asarray(e.data.get("normal_hint", c - verts.mean(axis=0)), float)
            if np.dot(hint, n) < 0:
                n = -n
        u0 = pts[1] - pts[0]
        frame_u = u0 - np.dot(u0, n) * n
        frame = Frame(origin=c, u=frame_u / np.linalg.norm(frame_u), v=np.cross(n, frame_u / np.linalg.norm(frame_u)), n=n)

        p2 = np.array([frame.to2d(p) for p in pts])
        near_polys = {f: Polygon([tuple(np.round(frame.to2d(verts[v]), 6)) for v in faces[f]]) for f in near}
        near_polys = {f: pg for f, pg in near_polys.items() if pg.area > 1e-10}
        surface = unary_union([pg.buffer(0) for pg in near_polys.values()])

        if len(p2) == 4:
            # Orientation from the first two clicks (click along the outline),
            # so the edge you clicked along comes out dead straight.
            d01 = p2[1] - p2[0]
            ang = float(np.arctan2(d01[1], d01[0]))
            u = np.array([np.cos(ang), np.sin(ang)]); v = np.array([-u[1], u[0]])
            p2 = _order_perimeter(p2)
            picked = Polygon([tuple(x) for x in p2]).buffer(0)
            # Bounding box of the picked corners in that frame
            pu, pv = p2 @ u, p2 @ v
            pc = u * (pu.min() + pu.max()) / 2 + v * (pv.min() + pv.max()) / 2
            hw, hl = (pu.max() - pu.min()) / 2, (pv.max() - pv.min()) / 2
            corners2 = np.vstack([pc - u * hw - v * hl, pc + u * hw - v * hl, pc + u * hw + v * hl, pc - u * hw + v * hl])
            shape = Polygon([tuple(x) for x in corners2])
            if not exact:
                # Confine to the picked quad and the surface, then take the
                # largest rectangle with the fitted axes inside that.
                allowed = picked.intersection(surface)
                if allowed.is_empty:
                    res.notes.append("quad_panel skipped: picked corners are not over the surface")
                    continue
                if isinstance(allowed, MultiPolygon):
                    allowed = max(allowed.geoms, key=lambda g: g.area)
                ca, sa = np.cos(-ang), np.sin(-ang)
                rot = Polygon([(x * ca - y * sa, x * sa + y * ca) for x, y in allowed.exterior.coords],
                              [[(x * ca - y * sa, x * sa + y * ca) for x, y in r.coords] for r in allowed.interiors]).buffer(0)
                rr = largest_rectangle(rot)
                if rr is None:
                    res.notes.append("quad_panel skipped: could not fit a rectangle inside the picked area")
                    continue
                ca, sa = np.cos(ang), np.sin(ang)
                corners2 = np.array([[rr[0], rr[1]], [rr[2], rr[1]], [rr[2], rr[3]], [rr[0], rr[3]]])
                corners2 = np.array([[x * ca - y * sa, x * sa + y * ca] for x, y in corners2])
                shape = Polygon([tuple(x) for x in corners2])
                hw, hl = (rr[2] - rr[0]) / 2, (rr[3] - rr[1]) / 2
                pc = corners2.mean(axis=0)
        else:
            shape = Polygon([tuple(x) for x in p2])
            if shape.area < 1e-9:
                res.notes.append("quad_panel skipped: degenerate triangle")
                continue

        # Faces the final panel genuinely overlaps get replaced; hairline
        # contacts don't count, and untouched neighbours keep their plates.
        overlapping = []
        for f, tri2 in near_polys.items():
            ia = tri2.intersection(shape).area
            if ia > 1e-4 and ia > 0.005 * tri2.area:
                overlapping.append(f)
        if not overlapping and not exact:
            res.notes.append("quad_panel skipped: panel does not overlap any plate")
            continue
        affected = {f for f in overlapping if eligible[f] and f not in res.consumed}
        tris3d = []
        for f in affected:
            tris3d.extend(trimmed_faces.get(f, [verts[faces[f]]]))
        union = _region_polygon(tris3d, frame) if tris3d else Polygon()

        remainder = union.difference(shape.buffer(1e-7)) if not union.is_empty else Polygon()
        key = centers[list(affected)].mean(axis=0).tolist() if affected else c.tolist()

        # The panel itself
        if len(p2) == 4:
            u = np.array([np.cos(ang), np.sin(ang)])
            x3 = frame.u * u[0] + frame.v * u[1]
            x3 /= np.linalg.norm(x3)
            y3 = n
            z3 = np.cross(x3, y3); z3 /= np.linalg.norm(z3)
            corners3 = np.vstack([frame.to3d(*cc) for cc in corners2])
            centre3 = frame.to3d(*pc)
            res.panels.append(Panel(kind="square", center=centre3, basis=np.column_stack([x3, y3, z3]),
                                    dims=(2 * hl, 2 * hw, 2 * hw), vertices=corners3,
                                    tags=("quad",), meta={"region": key, "tilt_deg": round(tilt, 2), "edit_index": edit_index}))
        else:
            t3 = np.vstack([frame.to3d(*cc) for cc in p2])
            if np.dot(np.cross(t3[1] - t3[0], t3[2] - t3[0]), n) < 0:
                t3 = t3[::-1]
            f0 = overlapping[0] if overlapping else None
            pnl = _triangle_panel(t3, n, mesh, f0, mesh_axes)
            pnl.kind = "scalene"
            pnl.tags = ("quad",)
            pnl.meta = {"region": key, "tilt_deg": round(tilt, 2), "edit_index": edit_index}
            res.panels.append(pnl)

        # Leftovers: close the surface unless asked not to
        pieces = ([remainder] if isinstance(remainder, Polygon) else list(getattr(remainder, "geoms", []))) if close else []
        f0 = overlapping[0] if overlapping else 0
        for pg in pieces:
            if pg.is_empty or pg.area < 1e-8:
                continue
            pg = pg.simplify(1e-6)
            subs = [pg] if isinstance(pg, Polygon) else [g for g in getattr(pg, "geoms", []) if isinstance(g, Polygon)]
            for sp in subs:
                if sp.area < 1e-8:
                    continue
                v2, f2 = triangulate_polygon(sp, engine="earcut")
                for t in v2[f2]:
                    t3 = np.vstack([frame.to3d(*cc) for cc in t])
                    if _too_thin(t3):
                        continue
                    if np.dot(np.cross(t3[1] - t3[0], t3[2] - t3[0]), n) < 0:
                        t3 = t3[::-1]
                    res.slivers.append((f0, t3, key))
        res.consumed.update(affected)
        if tilt > 0.05:
            res.notes.append(f"quad panel placed across a {tilt:.1f} deg bend (max surface deviation {dev * 1000:.0f} mm)")
    return res
