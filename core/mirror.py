"""Mirroring for half-models (a port half of a ship, say).

The mesh is reflected across an axis-aligned plane and welded to the original
along the seam, so the rest of the pipeline sees one closed hull: crease
trimming works across the keel, rectangles can span the centreline, and the
editor's positional edits are reflected too, so a fix on one side applies to
both.

Plane detection ("auto"): the bounding-box face that the most open-boundary
vertices lie on. That's the cut plane of a half-model; for a model that isn't
a half, the detection reports a low confidence and mirroring is refused
unless a plane is given explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
import trimesh

from .edits import EditSet, Edit

AXES = {"x": 0, "y": 1, "z": 2}


@dataclass
class MirrorPlane:
    axis: int
    value: float
    on_plane: int = 0
    boundary: int = 0

    @property
    def name(self) -> str:
        return "xyz"[self.axis]

    @property
    def confidence(self) -> float:
        return self.on_plane / self.boundary if self.boundary else 0.0


def detect_mirror_plane(mesh, tol: float = 0.02) -> Optional[MirrorPlane]:
    edges = mesh.edges_sorted
    uniq, counts = np.unique(edges, axis=0, return_counts=True)
    bv = np.unique(uniq[counts == 1])
    if len(bv) < 3:
        return None
    P = np.asarray(mesh.vertices)[bv]
    best: Optional[MirrorPlane] = None
    for ax in range(3):
        for val in (mesh.bounds[0][ax], mesh.bounds[1][ax]):
            on = np.abs(P[:, ax] - val) < tol
            n_on = int(on.sum())
            if n_on >= 3 and (best is None or n_on > best.on_plane):
                best = MirrorPlane(axis=ax, value=float(P[on, ax].mean()), on_plane=n_on, boundary=len(bv))
    return best


def mirror_mesh(mesh, plane: MirrorPlane, snap_tol: float = 0.02) -> Tuple[trimesh.Trimesh, int]:
    """Reflect `mesh` across the plane and weld the seam. Vertices within
    `snap_tol` of the plane are snapped onto it first so the two halves meet
    exactly. Faces lying entirely in the plane (a closing cap on the half)
    are dropped, since they'd end up back-to-back inside the hull. Returns
    (mesh, number of cap faces dropped)."""
    V = np.asarray(mesh.vertices, float).copy()
    F = np.asarray(mesh.faces, int)
    ax, val = plane.axis, plane.value
    near = np.abs(V[:, ax] - val) < snap_tol
    V[near, ax] = val
    in_plane = np.all(near[F], axis=1)
    F = F[~in_plane]
    dropped = int(in_plane.sum())

    V2 = V.copy()
    V2[:, ax] = 2 * val - V2[:, ax]
    F2 = F[:, ::-1] + len(V)  # reflection flips handedness; reverse winding
    out = trimesh.Trimesh(np.vstack([V, V2]), np.vstack([F, F2]), process=False)
    out.merge_vertices()
    out.update_faces(out.nondegenerate_faces())
    out.remove_unreferenced_vertices()
    trimesh.repair.fix_winding(out)
    trimesh.repair.fix_normals(out)
    return out, dropped


def _reflect(p, ax: int, val: float):
    q = list(map(float, p))
    q[ax] = 2 * val - q[ax]
    return q


def mirror_edits(edits: EditSet, plane: MirrorPlane) -> EditSet:
    """Original edits plus a reflected copy of every positional one, so an
    edit made on one side of the seam applies to both. Mesh-level edits
    (move_vertex, merge_verts, fill) are applied before mirroring and are
    reflected by the mesh itself, so they are not duplicated."""
    ax, val = plane.axis, plane.value
    out = list(edits.edits)
    for i, e in enumerate(edits.edits):
        d = dict(e.data)
        d["mirror_of"] = i
        if e.op in ("delete_plate", "flip_side", "set_thickness"):
            d["key"] = _reflect(d["key"], ax, val)
        elif e.op in ("flip_cap", "no_trim"):
            d["mid"] = _reflect(d["mid"], ax, val)
        elif e.op == "rectangulate":
            d["region"] = _reflect(d["region"], ax, val)
            if d.get("align"):
                a = list(map(float, d["align"])); a[ax] = -a[ax]; d["align"] = a
        elif e.op == "force_merge":
            d["faces"] = [_reflect(p, ax, val) for p in d["faces"]]
        elif e.op == "merge_panels":
            d["keys"] = [_reflect(p, ax, val) for p in d["keys"]]
        elif e.op == "quad_panel":
            d["points"] = [_reflect(p, ax, val) for p in d["points"]]
            if d.get("normal_hint"):
                h = list(map(float, d["normal_hint"])); h[ax] = -h[ax]; d["normal_hint"] = h
        else:
            continue
        out.append(Edit(e.op, d))
    return EditSet(out)


def slice_mesh(mesh, plane: MirrorPlane, keep: str = "+") -> trimesh.Trimesh:
    """Cut the mesh at the plane and keep one side ("+" keeps the side with
    the larger coordinate along the plane's axis, "-" the other). Faces that
    cross the plane are clipped, so the cut edge is exact and lies in the
    plane, ready to be mirrored."""
    normal = np.zeros(3)
    normal[plane.axis] = 1.0 if keep == "+" else -1.0
    origin = np.zeros(3)
    origin[plane.axis] = plane.value
    out = mesh.slice_plane(origin, normal, cap=False)
    out = trimesh.Trimesh(np.asarray(out.vertices), np.asarray(out.faces), process=False)
    out.merge_vertices()
    out.update_faces(out.nondegenerate_faces())
    out.remove_unreferenced_vertices()
    return out


def dissolve_seam(mesh, plane: MirrorPlane, tol: float = 1e-4) -> Tuple[trimesh.Trimesh, int]:
    """After mirroring, flat regions that straddle the plane are split down
    the middle by the cut. Re-triangulate each such region from its outer
    boundary so the seam vertices in its interior disappear (Blender's
    mirror + merge, but for faces as well as vertices). Regions that meet at
    the plane with a crease (a V-bottom at the keel) are left alone; they are
    separate regions. Returns (mesh, regions dissolved)."""
    from .rect_decompose import planar_regions, region_frame, _region_polygon
    from shapely.geometry import Polygon
    from trimesh.creation import triangulate_polygon

    V = np.asarray(mesh.vertices, float)
    F = np.asarray(mesh.faces, int)
    N = np.asarray(mesh.face_normals)
    ax, val = plane.axis, plane.value
    regions = planar_regions(mesh, np.ones(len(F), bool), min_faces=2)
    keep = np.ones(len(F), bool)
    new_faces = []
    new_verts = []
    dissolved = 0
    for r in regions:
        rv = V[np.unique(F[r])][:, ax] - val
        if not (rv.min() < -tol and rv.max() > tol):
            continue  # does not straddle the plane
        tris = [V[F[f]] for f in r]
        n = N[r].mean(axis=0)
        n /= np.linalg.norm(n)
        fr = region_frame(tris, n)
        poly = _region_polygon(tris, fr)
        if poly is None or not isinstance(poly, Polygon) or poly.area < 1e-9:
            continue
        # Drop vertices that are exactly collinear on the boundary ONLY if
        # they lie on the plane and are not shared with a neighbouring
        # region: those are cut points with no neighbour to keep them.
        try:
            v2, f2 = triangulate_polygon(poly, engine="earcut")
        except Exception:
            continue
        base = len(V) + sum(len(x) for x in new_verts)
        pts3 = np.array([fr.to3d(x, y) for x, y in v2])
        for t in f2:
            t3 = pts3[t]
            if np.dot(np.cross(t3[1] - t3[0], t3[2] - t3[0]), n) < 0:
                t = t[::-1]
            new_faces.append([base + int(k) for k in t])
        new_verts.append(pts3)
        keep[r] = False
        dissolved += 1
    if not dissolved:
        return mesh, 0
    allV = np.vstack([V] + new_verts)
    allF = np.vstack([F[keep]] + [np.array(new_faces)])
    out = trimesh.Trimesh(allV, allF, process=False)
    out.merge_vertices()
    out.update_faces(out.nondegenerate_faces())
    out.remove_unreferenced_vertices()
    trimesh.repair.fix_winding(out)
    trimesh.repair.fix_normals(out)
    return out, dissolved
