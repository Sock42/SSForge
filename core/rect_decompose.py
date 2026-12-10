"""Rectangle decomposition of flat regions.

The pair-merge (rect_merge.py) only catches triangles that already form an
exact rectangle. This module handles the general case: a flat region made of
several triangles (a hull front plate, a deck with a notch) is re-tessellated
as the largest inscribed rectangle plus triangles for whatever is left over.
Repeated a few times, a deck becomes two or three squares and some slivers.

Regions are groups of connected faces that are truly coplanar (normals within
~1 degree, vertices within a millimetre of the plane), so creases always split
regions and curved hulls are never merged.

The decomposition runs on the already-trimmed outlines (sharp-crease trim
insets edges parallel to themselves), so the rectangle never pokes through a
neighbour. The leftover triangles introduce T-junctions on shared edges; BD
does not care, every part is independent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely.geometry import Polygon, MultiPolygon, box
from shapely.ops import unary_union

from .panels import Panel


# A rectangle not square to the hull must be at least this much bigger than
# the best hull-square one to be chosen.
TILT_ADVANTAGE = 1.25


@dataclass
class DecomposeOptions:
    min_fraction: float = 0.5   # first rectangle must cover this share of the region
    next_fraction: float = 0.15  # later rectangles: share of the whole region
    max_rects: int = 3
    max_extra_parts: int = 2     # accept only if parts don't grow by more than this
    min_rect_area: float = 0.05  # absolute floor for any rectangle (m^2)


@dataclass
class DecomposeStats:
    regions: int = 0
    decomposed: int = 0
    rectangles: int = 0
    slivers: int = 0
    faces_consumed: int = 0
    notes: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Regions
# --------------------------------------------------------------------------- #


def planar_regions(mesh, eligible: np.ndarray, cos_tol: float = 0.9998,
                   plane_tol: float = 1e-3, min_faces: int = 2) -> List[List[int]]:
    """Connected groups of eligible faces that are coplanar. 'Harsh' edges:
    any crease over about 1 degree splits a region."""
    normals = np.asarray(mesh.face_normals)
    verts = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    n = len(faces)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for fa, fb in mesh.face_adjacency:
        if not (eligible[fa] and eligible[fb]):
            continue
        if np.dot(normals[fa], normals[fb]) < cos_tol:
            continue
        # coplanar: fb's apex within plane_tol of fa's plane
        pa = verts[faces[fa][0]]
        if any(abs(np.dot(verts[v] - pa, normals[fa])) > plane_tol for v in faces[fb]):
            continue
        ra, rb = find(fa), find(fb)
        if ra != rb:
            parent[ra] = rb

    groups: Dict[int, List[int]] = {}
    for f in range(n):
        if eligible[f]:
            groups.setdefault(find(f), []).append(f)
    return [g for g in groups.values() if len(g) >= min_faces]


# --------------------------------------------------------------------------- #
# 2D frame
# --------------------------------------------------------------------------- #


@dataclass
class Frame:
    origin: np.ndarray
    u: np.ndarray
    v: np.ndarray
    n: np.ndarray

    def to2d(self, p: np.ndarray) -> Tuple[float, float]:
        d = np.asarray(p, float) - self.origin
        return float(np.dot(d, self.u)), float(np.dot(d, self.v))

    def to3d(self, x: float, y: float) -> np.ndarray:
        return self.origin + self.u * x + self.v * y


def boundary_edges(tris: Sequence[np.ndarray]) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Edges used exactly once across the region's triangles, longest first."""
    count: Dict[Tuple, int] = {}
    keyed: Dict[Tuple, Tuple[np.ndarray, np.ndarray]] = {}
    for t in tris:
        for i in range(3):
            a, b = t[i], t[(i + 1) % 3]
            ka, kb = tuple(np.round(a, 5)), tuple(np.round(b, 5))
            k = (ka, kb) if ka < kb else (kb, ka)
            count[k] = count.get(k, 0) + 1
            keyed[k] = (a, b)
    edges = [keyed[k] for k, c in count.items() if c == 1]
    edges.sort(key=lambda e: -np.linalg.norm(e[1] - e[0]))
    return edges


def candidate_directions(tris: Sequence[np.ndarray], normal: np.ndarray,
                         mesh_axes=None, max_dirs: int = 6) -> List[np.ndarray]:
    """Alignment directions to try: the longest boundary edges plus the
    mesh's principal axes, projected into the plane and de-duplicated modulo
    90 degrees (a rectangle's two axes are interchangeable)."""
    n = normal / np.linalg.norm(normal)
    raw: List[np.ndarray] = []
    if mesh_axes is not None:
        raw += [np.asarray(mesh_axes.length_axis, float), np.asarray(mesh_axes.beam_axis, float),
                np.asarray(mesh_axes.height_axis, float)]
    raw += [b - a for a, b in boundary_edges(tris)]
    out: List[np.ndarray] = []
    for d in raw:
        d = d - np.dot(d, n) * n
        L = np.linalg.norm(d)
        if L < 1e-9:
            continue
        d = d / L
        dup = False
        for e in out:
            c = abs(np.dot(d, e))
            s_ = abs(np.dot(np.cross(d, e), n))
            # same modulo 90 deg if nearly parallel or nearly perpendicular
            if c > 0.9994 or s_ > 0.9994:
                dup = True
                break
        if not dup:
            out.append(d)
        if len(out) >= max_dirs:
            break
    return out or [tris[0][1] - tris[0][0]]


def region_frame(tris: Sequence[np.ndarray], normal: np.ndarray,
                 align_dir: Optional[np.ndarray] = None) -> Frame:
    """Frame whose u axis is the alignment direction: the region's longest
    boundary edge by default (so rectangles sit square to the plate), or a
    caller-supplied direction (editor edge pick)."""
    n = normal / np.linalg.norm(normal)
    pts = np.vstack(tris)
    origin = pts.mean(axis=0)
    if align_dir is None:
        # Boundary edges = edges used once across the region's triangles
        count: Dict[Tuple[int, int], int] = {}
        keyed: Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray]] = {}
        for t in tris:
            for i in range(3):
                a, b = t[i], t[(i + 1) % 3]
                ka, kb = tuple(np.round(a, 5)), tuple(np.round(b, 5))
                k = (ka, kb) if ka < kb else (kb, ka)
                count[k] = count.get(k, 0) + 1
                keyed[k] = (a, b)
        best, best_len = None, -1.0
        for k, c in count.items():
            if c != 1:
                continue
            a, b = keyed[k]
            L = np.linalg.norm(b - a)
            if L > best_len:
                best, best_len = b - a, L
        align_dir = best if best is not None else (tris[0][1] - tris[0][0])
    u = np.asarray(align_dir, float)
    u = u - np.dot(u, n) * n
    u = u / np.linalg.norm(u)
    v = np.cross(n, u)
    return Frame(origin=origin, u=u, v=v, n=n)


# --------------------------------------------------------------------------- #
# Largest inscribed axis-aligned rectangle
# --------------------------------------------------------------------------- #


def _candidates(poly: Polygon, axis: int, samples: int = 10) -> List[float]:
    """Candidate coordinates along `axis` (0 = x, 1 = y): polygon vertices,
    crossings of the boundary with lines through each vertex on the other
    axis, and a uniform sprinkle."""
    coords = np.array(poly.exterior.coords)
    for ring in poly.interiors:
        coords = np.vstack([coords, np.array(ring.coords)])
    vals = set(np.round(coords[:, axis], 6))
    other = 1 - axis
    lo, hi = coords[:, other].min(), coords[:, other].max()
    from shapely.geometry import LineString
    minx, miny, maxx, maxy = poly.bounds
    for c in set(np.round(coords[:, other], 6)):
        line = LineString([(minx - 1, c), (maxx + 1, c)]) if other == 1 else LineString([(c, miny - 1), (c, maxy + 1)])
        inter = poly.boundary.intersection(line)
        for g in getattr(inter, "geoms", [inter]):
            if g.is_empty:
                continue
            for x, y in getattr(g, "coords", []):
                vals.add(round((x, y)[axis], 6))
    b = poly.bounds
    for s in np.linspace(b[axis], b[axis + 2], samples + 2)[1:-1]:
        vals.add(round(float(s), 6))
    return sorted(vals)


def largest_rectangle(poly: Polygon, eps: float = 1e-6) -> Optional[Tuple[float, float, float, float]]:
    """Largest axis-aligned rectangle inside `poly`, as (x1, y1, x2, y2).
    For each candidate x-band, the feasible y-values are the band's extent
    minus the y-projections of the parts of the band outside the polygon;
    the best rectangle for that band is the longest feasible interval."""
    if poly.is_empty or poly.area < eps:
        return None
    xs = _candidates(poly, 0)
    minx, miny, maxx, maxy = poly.bounds
    fat = poly.buffer(eps)
    best, best_area = None, 0.0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            x1, x2 = xs[i], xs[j]
            w = x2 - x1
            if w <= eps or w * (maxy - miny) <= best_area:
                continue
            band = box(x1, miny - 1, x2, maxy + 1)
            outside = band.difference(fat)
            bad: List[Tuple[float, float]] = []
            for g in getattr(outside, "geoms", [outside]):
                if g.is_empty:
                    continue
                b = g.bounds
                bad.append((b[1], b[3]))
            bad.sort()
            # feasible intervals within [miny, maxy]
            cur = miny
            intervals: List[Tuple[float, float]] = []
            for lo, hi in bad:
                if lo > cur:
                    intervals.append((cur, min(lo, maxy)))
                cur = max(cur, hi)
            if cur < maxy:
                intervals.append((cur, maxy))
            for lo, hi in intervals:
                h = hi - lo
                if h > eps and w * h > best_area:
                    rect = box(x1, lo, x2, hi)
                    if fat.contains(rect):
                        best, best_area = (x1, lo, x2, hi), w * h
    return best


# --------------------------------------------------------------------------- #
# Decomposition
# --------------------------------------------------------------------------- #


@dataclass
class Decomposition:
    rects: List[Tuple[float, float, float, float]]
    tris2d: List[np.ndarray]  # (3,2) arrays
    frame: Frame
    area: float


def decompose_polygon(poly: Polygon, opts: DecomposeOptions, n_parts_before: int) -> Optional[Tuple[List, List]]:
    """Carve rectangles out of `poly`. Returns (rects, leftover triangles in
    2D) or None if not worth it."""
    from trimesh.creation import triangulate_polygon

    total = poly.area
    remaining = poly
    rects: List[Tuple[float, float, float, float]] = []
    for k in range(opts.max_rects):
        pieces = [remaining] if isinstance(remaining, Polygon) else list(remaining.geoms)
        pieces = [p for p in pieces if p.area > 1e-9]
        if not pieces:
            break
        big = max(pieces, key=lambda p: p.area)
        r = largest_rectangle(big)
        if r is None:
            break
        area = (r[2] - r[0]) * (r[3] - r[1])
        need = (opts.min_fraction if k == 0 else opts.next_fraction) * total
        if area < max(need, opts.min_rect_area):
            break
        rects.append(r)
        remaining = remaining.difference(box(*r).buffer(1e-7))
    if not rects:
        return None

    tris: List[np.ndarray] = []
    pieces = [remaining] if isinstance(remaining, Polygon) else list(getattr(remaining, "geoms", []))
    for p in pieces:
        if p.is_empty or p.area < 1e-8:
            continue
        p = p.simplify(1e-6)
        if p.is_empty or not isinstance(p, Polygon):
            for q in getattr(p, "geoms", []):
                if isinstance(q, Polygon) and q.area > 1e-8:
                    v, f = triangulate_polygon(q, engine="earcut")
                    tris.extend(v[f])
            continue
        v, f = triangulate_polygon(p, engine="earcut")
        tris.extend(v[f])
    tris = [t for t in tris if abs(_area2(t)) > 1e-8]

    if len(rects) + len(tris) > n_parts_before + opts.max_extra_parts:
        return None
    return rects, tris


def _area2(t: np.ndarray) -> float:
    return 0.5 * ((t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[2][0] - t[0][0]) * (t[1][1] - t[0][1]))


def _region_polygon(tris3d: Sequence[np.ndarray], frame: Frame) -> Optional[Polygon]:
    polys = []
    for t in tris3d:
        p2 = [tuple(np.round(frame.to2d(p), 6)) for p in t]
        pg = Polygon(p2)
        if pg.area > 1e-10:
            polys.append(pg.buffer(0))
    if not polys:
        return None
    union = unary_union(polys)
    if union.is_empty:
        return None
    if isinstance(union, MultiPolygon):
        union = max(union.geoms, key=lambda p: p.area)
    return union.simplify(1e-6)


def decompose_region(
    tris3d: Sequence[np.ndarray],
    normal: np.ndarray,
    opts: DecomposeOptions,
    mesh_axes=None,
    align_dir: Optional[np.ndarray] = None,
) -> Optional[Tuple[List[Panel], List[np.ndarray]]]:
    """Decompose a flat region given as 3D triangles. Returns (square panels,
    leftover 3D triangles) or None if the region should be left alone."""
    if align_dir is None:
        # Preferred directions: the mesh's principal axes (square to the
        # hull, what a boxy vehicle wants) and the plate's own longest edge
        # (square to the plate, what a sheer-following ship plate wants).
        # Anything else only wins if its rectangle is clearly bigger, so a
        # plate never comes out on a diagonal for a marginal gain.
        n_hat = normal / np.linalg.norm(normal)
        hull_dirs = []
        be = boundary_edges(tris3d)
        if be:
            e = be[0][1] - be[0][0]
            e = e - np.dot(e, n_hat) * n_hat
            if np.linalg.norm(e) > 1e-9:
                hull_dirs.append(e / np.linalg.norm(e))
        if mesh_axes is not None:
            for ax in (mesh_axes.length_axis, mesh_axes.beam_axis, mesh_axes.height_axis):
                a = np.asarray(ax, float) - np.dot(ax, n_hat) * n_hat
                if np.linalg.norm(a) > 0.5:  # axis lies roughly in this plate's plane
                    hull_dirs.append(a / np.linalg.norm(a))

        def is_hull(d):
            return any(abs(np.dot(d, h)) > 0.9994 or abs(np.dot(np.cross(d, h), n_hat)) > 0.9994 for h in hull_dirs)

        scored = []
        for d in candidate_directions(tris3d, normal, mesh_axes):
            fr = region_frame(tris3d, normal, d)
            pg = _region_polygon(tris3d, fr)
            if pg is None:
                continue
            r = largest_rectangle(pg)
            if r is None:
                continue
            scored.append((d, (r[2] - r[0]) * (r[3] - r[1]), is_hull(d)))
        if scored:
            hull = [x for x in scored if x[2]]
            base = max(hull, key=lambda x: x[1]) if hull else scored[0]
            other = max(scored, key=lambda x: x[1])
            align_dir = other[0] if other[1] > base[1] * TILT_ADVANTAGE else base[0]
    frame = region_frame(tris3d, normal, align_dir)
    polys = []
    for t in tris3d:
        # Weld to a micrometre grid: the same clip point computed for two
        # neighbouring faces differs at the 1e-7 level, which is enough for
        # shapely to see a hairline gap between pieces that tile exactly.
        p2 = [tuple(np.round(frame.to2d(p), 6)) for p in t]
        pg = Polygon(p2)
        if pg.area > 1e-10:
            polys.append(pg.buffer(0))
    if not polys:
        return None
    union = unary_union(polys)
    if union.is_empty:
        return None
    if isinstance(union, MultiPolygon):
        # Genuinely disconnected pieces (or leftover hairlines): keep the big one
        union = max(union.geoms, key=lambda p: p.area)
    union = union.simplify(1e-6)
    res = decompose_polygon(union, opts, len(tris3d))
    if res is None:
        return None
    rects, tris2d = res

    panels: List[Panel] = []
    for x1, y1, x2, y2 in rects:
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        w_u, w_v = x2 - x1, y2 - y1
        c = frame.to3d(cx, cy)
        # Width along u (the alignment edge), Length along v
        x = frame.u
        y = frame.n
        z = np.cross(x, y)
        z /= np.linalg.norm(z)
        # z is +-v; measure the v extent along z's sign consistently
        corners = np.vstack([frame.to3d(x1, y1), frame.to3d(x2, y1), frame.to3d(x2, y2), frame.to3d(x1, y2)])
        panels.append(Panel(kind="square", center=c, basis=np.column_stack([x, y, z]),
                            dims=(w_v, w_u, w_u), vertices=corners, tags=("rect",)))
    out_tris = []
    for t in tris2d:
        p3 = np.vstack([frame.to3d(px, py) for px, py in t])
        # keep winding consistent with the normal
        if np.dot(np.cross(p3[1] - p3[0], p3[2] - p3[0]), frame.n) < 0:
            p3 = p3[::-1]
        out_tris.append(p3)
    return panels, out_tris
