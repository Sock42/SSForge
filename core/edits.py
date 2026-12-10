"""Editor edits: small, geometry-keyed corrections that replay on every
conversion so they survive re-running the pipeline and re-exporting the model
from Blender.

Edits are keyed by positions (vertex, plate centroid, crease midpoint) with a
tolerance rather than by face index, since indices change whenever the mesh is
re-triangulated. They are applied in three places:

  mesh-level   (move_vertex, merge_verts, fill)  -> before panel conversion
  pair-level   (force_merge)                     -> at rectangle pairing
  crease-level (flip_cap, no_trim)               -> inside sharp-crease trim
  panel-level  (delete_plate, flip_side, merge_panels, set_thickness) -> after conversion
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

KEY_TOL = 0.02  # metres; matching tolerance for positional keys


@dataclass
class Edit:
    op: str
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EditSet:
    edits: List[Edit] = field(default_factory=list)

    # ------------------------------------------------------------------ io
    @staticmethod
    def path_for(model_path: str | Path) -> Path:
        p = Path(model_path)
        return p.with_name(p.stem + ".edits.json")

    @classmethod
    def load(cls, model_path: str | Path) -> "EditSet":
        p = cls.path_for(model_path)
        if not p.exists():
            return cls()
        raw = json.loads(p.read_text())
        return cls(edits=[Edit(e["op"], e.get("data", {})) for e in raw.get("edits", [])])

    def save(self, model_path: str | Path) -> Path:
        p = self.path_for(model_path)
        p.write_text(json.dumps({"edits": [asdict(e) for e in self.edits]}, indent=1))
        return p

    def to_json(self) -> Dict[str, Any]:
        return {"edits": [asdict(e) for e in self.edits]}

    @classmethod
    def from_json(cls, obj: Dict[str, Any]) -> "EditSet":
        return cls(edits=[Edit(e["op"], e.get("data", {})) for e in (obj or {}).get("edits", [])])

    # --------------------------------------------------------------- views
    def of(self, *ops: str) -> List[Edit]:
        return [e for e in self.edits if e.op in ops]


# --------------------------------------------------------------------------- #
# Mesh-level application
# --------------------------------------------------------------------------- #


def _nearest_vertex(verts: np.ndarray, pos, tol: float = KEY_TOL) -> Optional[int]:
    d = np.linalg.norm(verts - np.asarray(pos, float), axis=1)
    i = int(np.argmin(d))
    return i if d[i] <= tol else None


def apply_mesh_edits(mesh, edits: EditSet):
    """Return a new trimesh with move_vertex / fill / force_merge applied, in
    order. Unmatched edits are skipped (reported in the returned list)."""
    import trimesh

    verts = np.asarray(mesh.vertices, float).copy()
    faces = [list(f) for f in np.asarray(mesh.faces)]
    skipped: List[Edit] = []

    for e in edits.of("move_vertex", "fill", "merge_verts"):
        d = e.data
        if e.op == "merge_verts":
            # Blender-style: collapse all picked vertices onto the first, the
            # last, or their centre. Duplicates are welded afterwards.
            idx = [_nearest_vertex(verts, p) for p in d["points"]]
            idx = [i for i in idx if i is not None]
            if len(idx) < 2:
                skipped.append(e)
                continue
            at = d.get("at", "last")
            if at == "first":
                target = verts[idx[0]].copy()
            elif at == "center":
                target = verts[idx].mean(axis=0)
            else:
                target = verts[idx[-1]].copy()
            for i in idx:
                verts[i] = target
            continue
        if e.op == "move_vertex":
            i = _nearest_vertex(verts, d["from"])
            if i is None:
                skipped.append(e)
                continue
            verts[i] = np.asarray(d["to"], float)

        elif e.op == "fill":
            idx = [_nearest_vertex(verts, p) for p in d["points"]]
            if any(i is None for i in idx) or len(idx) not in (3, 4):
                skipped.append(e)
                continue
            new = [[idx[0], idx[1], idx[2]]] if len(idx) == 3 else [
                [idx[0], idx[1], idx[2]], [idx[0], idx[2], idx[3]]
            ]
            # Orient away from the mesh centre unless the user gave a normal hint
            c = verts.mean(axis=0)
            for tri in new:
                a, b, cc = (verts[k] for k in tri)
                n = np.cross(b - a, cc - a)
                hint = np.asarray(d.get("normal_hint", (a + b + cc) / 3 - c), float)
                if np.dot(n, hint) < 0:
                    tri.reverse()
                faces.append(tri)

    out = trimesh.Trimesh(verts, np.array(faces), process=False)
    out.merge_vertices()
    # Merging can collapse triangles into lines; drop those
    out.update_faces(out.nondegenerate_faces())
    out.remove_unreferenced_vertices()
    trimesh.repair.fix_winding(out)
    trimesh.repair.fix_normals(out)
    return out, skipped


# --------------------------------------------------------------------------- #
# Crease-level lookups
# --------------------------------------------------------------------------- #


def crease_key(verts, va: int, vb: int) -> Tuple[float, float, float]:
    m = (np.asarray(verts[va]) + np.asarray(verts[vb])) / 2.0
    return tuple(float(x) for x in m)


def crease_overrides(edits: EditSet):
    """Return list of (midpoint, op, data) for flip_cap / no_trim edits."""
    return [(np.asarray(e.data["mid"], float), e.op, e.data) for e in edits.of("flip_cap", "no_trim")]


def match_crease(overrides, mid, tol: float = KEY_TOL):
    hits = {}
    for m, op, data in overrides:
        if np.linalg.norm(m - mid) <= tol:
            hits[op] = data
    return hits


# --------------------------------------------------------------------------- #
# Panel-level
# --------------------------------------------------------------------------- #


def plate_key(panel) -> Tuple[float, float, float]:
    pts = np.asarray(panel.vertices if panel.vertices is not None else [panel.center], float)
    c = pts.mean(axis=0)
    return tuple(float(x) for x in c)


def apply_delete_edits(panels, edits: EditSet, tol: float = KEY_TOL):
    """Drop panels whose outline centroid matches a delete_plate edit."""
    dels = [np.asarray(e.data["key"], float) for e in edits.of("delete_plate")]
    if not dels:
        return panels, 0
    keep, removed = [], 0
    for p in panels:
        k = np.asarray(plate_key(p))
        if any(np.linalg.norm(k - d) <= tol for d in dels):
            removed += 1
            continue
        keep.append(p)
    return keep, removed


def face_by_centroid(mesh, pos, tol: float = KEY_TOL) -> Optional[int]:
    c = np.asarray(mesh.triangles_center)
    d = np.linalg.norm(c - np.asarray(pos, float), axis=1)
    i = int(np.argmin(d))
    return i if d[i] <= tol else None


def forced_pairs(mesh, edits: EditSet):
    """(fa, fb) face pairs from force_merge edits, keyed by face centroids."""
    out = []
    for e in edits.of("force_merge"):
        fa = face_by_centroid(mesh, e.data["faces"][0])
        fb = face_by_centroid(mesh, e.data["faces"][1])
        if fa is None or fb is None or fa == fb:
            continue
        out.append((fa, fb))
    return out


def apply_flip_side_edits(panels, edits: EditSet, tol: float = KEY_TOL):
    """Tag panels whose outline centroid matches a flip_side edit. The writer
    and previewer then put the plate's thickness on the other side of the
    mesh surface (for sheets like mudguards that have no true inside)."""
    keys = [np.asarray(e.data["key"], float) for e in edits.of("flip_side")]
    if not keys:
        return panels, 0
    n = 0
    for p in panels:
        k = np.asarray(plate_key(p))
        if any(np.linalg.norm(k - d) <= tol for d in keys):
            p.tags = tuple(p.tags or ()) + ("flip_side",)
            n += 1
    return panels, n


def apply_panel_merges(panels, edits: EditSet, tol: float = KEY_TOL):
    """merge_panels edits: {"keys": [k0, k1, ...]}. k0 must be a square
    panel; the result is the smallest rectangle in k0's frame that covers the
    outlines of every listed panel. Members must be within ~3 deg of k0's
    plane. Exact for same-width squares in a row; for a hidden triangle it
    simply extends the square to the triangle's far edge."""
    from .panels import Panel
    notes = []
    merges = edits.of("merge_panels")
    if not merges:
        return panels, 0, notes
    cos_tol = np.cos(np.radians(3.0))
    done = 0
    for e in merges:
        keys = [np.asarray(k, float) for k in e.data.get("keys", [])]
        if len(keys) < 2:
            continue
        found = []
        for k in keys:
            hit = next((p for p in panels if np.linalg.norm(np.asarray(plate_key(p)) - k) <= tol), None)
            if hit is None:
                break
            found.append(hit)
        if len(found) != len(keys):
            notes.append("merge_panels skipped: a panel no longer matches (settings changed?)")
            continue
        a = found[0]
        if a.kind != "square":
            notes.append("merge_panels skipped: the first panel must be a square")
            continue
        x, n, z = a.basis[:, 0], a.basis[:, 1], a.basis[:, 2]
        c = np.asarray(a.center, float)
        size = max(np.linalg.norm(np.asarray(p.vertices, float) - c, axis=1).max() for p in found)
        plane_tol = 0.02 + size * np.tan(np.radians(3.0))
        ok = True
        xs, zs = [], []
        for p in found:
            if np.dot(p.basis[:, 1], n) < cos_tol:
                ok = False
                break
            for v in np.asarray(p.vertices, float):
                d = v - c
                if abs(np.dot(d, n)) > plane_tol:
                    ok = False
                    break
                xs.append(np.dot(d, x))
                zs.append(np.dot(d, z))
            if not ok:
                break
        if not ok:
            notes.append("merge_panels skipped: panels are not in the same plane")
            continue
        x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
        centre = c + x * (x0 + x1) / 2 + z * (z0 + z1) / 2
        corners = np.vstack([centre - x * (x1 - x0) / 2 - z * (z1 - z0) / 2,
                             centre + x * (x1 - x0) / 2 - z * (z1 - z0) / 2,
                             centre + x * (x1 - x0) / 2 + z * (z1 - z0) / 2,
                             centre - x * (x1 - x0) / 2 + z * (z1 - z0) / 2])
        merged = Panel(kind="square", center=centre, basis=a.basis.copy(),
                       dims=(z1 - z0, x1 - x0, x1 - x0), vertices=corners,
                       tags=tuple(t for t in (a.tags or ()) if t == "flip_side") + ("merged",),
                       meta=dict(a.meta or {}))
        ids = {id(p) for p in found}
        panels = [p for p in panels if id(p) not in ids] + [merged]
        done += 1
    return panels, done, notes


def apply_thickness_edits(panels, edits: EditSet, tol: float = KEY_TOL):
    """set_thickness edits: {"key": [...], "mm": 50}. Stores the plate's own
    armour thickness in panel.meta["thickness_mm"]; the writer and previewer
    use it for that plate's ArmorThickness and flush offset."""
    items = [(np.asarray(e.data["key"], float), float(e.data["mm"])) for e in edits.of("set_thickness")]
    if not items:
        return panels, 0
    n = 0
    for p in panels:
        k = np.asarray(plate_key(p))
        for key, mm in items:
            if np.linalg.norm(k - key) <= tol:
                p.meta["thickness_mm"] = mm
                n += 1
    return panels, n
