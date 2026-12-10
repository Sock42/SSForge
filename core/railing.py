"""Railings and slat armour from loose edges in an OBJ, plus the per-plate
thickness markers the craft decompiler writes.

Blender exports loose edges (edges with no face) as OBJ line elements
("l" statements). Each one becomes a rail run: a straight segment covered
with equal square plates.

- plate_length_m  target plate length; the run is split into equal slots
                  of roughly this size
- gap_fraction    0 = plates touch (continuous railing), 0.5 = half of each
                  slot is empty (slat armour)
- width_m         how far each plate reaches from the line
- thickness_mm    plate thickness, independent of the hull
- roll_deg        rotation about the rail; at 0 the plate stands as upright
                  (+Z) as the rail allows
- anchor          "inside" (default): the line is the plate's outer edge, the
                  plate reaches from it toward the model and its thickness
                  goes inward, so nothing sticks out past the line and runs
                  meeting at a corner sit flush. "center": the plate is
                  centred on the line.

Plates are ordinary square Panels in the writer's convention (local X =
width, Y = outward normal, Z = length, dims = (Length, Width, Width)), so the
writer, the editor, plate edits and mirror pairing treat them like any other
plate. STL can't store loose edges, so this is OBJ only.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

from .panels import Panel

Segment = Tuple[np.ndarray, np.ndarray]

_THICK_RE = re.compile(r"__t([\d.]+)mm\s*$")


def _obj_index(tok: str, nverts: int) -> Optional[int]:
    try:
        i = int(tok.split("/")[0])
    except ValueError:
        return None
    return i - 1 if i > 0 else nverts + i  # 1-based; negative = relative


def parse_obj_rail_segments(path: str | Path) -> List[Segment]:
    """Line elements ("l") of an OBJ as segments, in the file's coordinates.
    Polylines become consecutive segments; duplicates (either direction) are
    dropped. Empty for anything that isn't an OBJ."""
    p = Path(path)
    if p.suffix.lower() != ".obj":
        return []
    verts: List[Tuple[float, float, float]] = []
    segs: List[Tuple[int, int]] = []
    with open(p, "r", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if line.startswith("v "):
                t = line.split()
                if len(t) >= 4:
                    verts.append((float(t[1]), float(t[2]), float(t[3])))
            elif line.startswith("l "):
                idx = [i for i in (_obj_index(tok, len(verts)) for tok in line.split()[1:]) if i is not None]
                segs += [(a, b) for a, b in zip(idx, idx[1:]) if a != b]
    V = np.asarray(verts, float)
    seen, out = set(), []
    for a, b in segs:
        if not (0 <= a < len(V) and 0 <= b < len(V)):
            continue
        key = (min(a, b), max(a, b))
        if key not in seen:
            seen.add(key)
            out.append((V[a].copy(), V[b].copy()))
    return out


def parse_obj_face_thickness(path: str | Path) -> List[Tuple[np.ndarray, float]]:
    """(face centroid, thickness mm) for every face of an OBJ object whose name
    ends in __t<mm>mm, the marker the craft decompiler writes. Centroids are in
    the file's coordinates. Empty if the file has no markers."""
    p = Path(path)
    if p.suffix.lower() != ".obj":
        return []
    verts: List[Tuple[float, float, float]] = []
    out: List[Tuple[np.ndarray, float]] = []
    current: Optional[float] = None
    with open(p, "r", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if line.startswith("v "):
                t = line.split()
                if len(t) >= 4:
                    verts.append((float(t[1]), float(t[2]), float(t[3])))
            elif line.startswith(("o ", "g ")):
                m = _THICK_RE.search(line[2:].strip())
                current = float(m.group(1)) if m else None
            elif line.startswith("f ") and current is not None:
                idx = [i for i in (_obj_index(tok, len(verts)) for tok in line.split()[1:]) if i is not None]
                if len(idx) >= 3 and all(0 <= i < len(verts) for i in idx):
                    out.append((np.asarray([verts[i] for i in idx], float).mean(axis=0), current))
    return out


def _rodrigues(v: np.ndarray, axis: np.ndarray, angle_rad: float) -> np.ndarray:
    c, s = np.cos(angle_rad), np.sin(angle_rad)
    return v * c + np.cross(axis, v) * s + axis * np.dot(axis, v) * (1 - c)


def rails_to_panels(
    segments: List[Segment],
    plate_length_m: float = 0.5,
    gap_fraction: float = 0.0,
    width_m: float = 0.25,
    thickness_mm: float = 25.0,
    roll_deg: float = 0.0,
    anchor: str = "inside",
    inside_point=None,
) -> List[Panel]:
    """Square plates along each segment (see the module docstring)."""
    out: List[Panel] = []
    up = np.array([0.0, 0.0, 1.0])
    gap = min(max(float(gap_fraction), 0.0), 0.95)
    plate_length_m = max(float(plate_length_m), 1e-3)
    width_m = max(float(width_m), 1e-3)

    for a, b in segments:
        a, b = np.asarray(a, float), np.asarray(b, float)
        run = float(np.linalg.norm(b - a))
        if run < 1e-6:
            continue
        d = (b - a) / run
        # Width direction: as upright as the rail allows, then rolled
        w = up - np.dot(up, d) * d
        if np.linalg.norm(w) < 1e-6:  # vertical rail
            w = np.array([1.0, 0.0, 0.0]) - d[0] * d
        w /= np.linalg.norm(w)
        if abs(roll_deg) > 1e-9:
            w = _rodrigues(w, d, np.deg2rad(float(roll_deg)))
            w /= np.linalg.norm(w)

        offset = np.zeros(3)
        if anchor == "inside" and inside_point is not None:
            to_in = np.asarray(inside_point, float) - (a + b) / 2.0
            if np.dot(w, to_in) < 0:   # plate reaches toward the model
                w = -w
            if np.dot(np.cross(d, w), to_in) > 0:  # normal faces out, thickness goes in
                a, b, d = b, a, -d
            offset = w * (width_m / 2.0)
        n = np.cross(d, w)  # outward normal; basis (w, n, d) is right-handed

        count = max(1, int(round(run / plate_length_m)))
        slot = run / count
        plen = slot * (1.0 - gap)
        hl, hw = plen / 2.0, width_m / 2.0
        for k in range(count):
            c = a + d * ((k + 0.5) * slot) + offset
            corners = np.vstack([c - w * hw - d * hl, c + w * hw - d * hl,
                                 c + w * hw + d * hl, c - w * hw + d * hl])
            out.append(Panel(
                kind="square", center=c, basis=np.column_stack([w, n, d]),
                dims=(plen, width_m, width_m), vertices=corners,
                tags=("rail",), meta={"thickness_mm": float(thickness_mm)},
            ))
    return out


def mirror_segments(segments: List[Segment], plane) -> List[Segment]:
    """Add each segment's reflection across the mirror plane (segments lying
    in the plane are their own mirror image and are kept once)."""
    ax, val = plane.axis, plane.value
    out = list(segments)
    for a, b in segments:
        if abs(a[ax] - val) < 1e-6 and abs(b[ax] - val) < 1e-6:
            continue
        a2, b2 = a.copy(), b.copy()
        a2[ax] = 2 * val - a2[ax]
        b2[ax] = 2 * val - b2[ax]
        out.append((a2, b2))
    return out


def slice_segments(segments: List[Segment], plane, keep: str) -> List[Segment]:
    """Keep the parts of segments on one side of the plane (slice & mirror),
    clipping any that cross it."""
    ax, val = plane.axis, plane.value
    sgn = 1.0 if keep == "+" else -1.0
    out: List[Segment] = []
    for a, b in segments:
        da, db = sgn * (a[ax] - val), sgn * (b[ax] - val)
        if da < -1e-9 and db < -1e-9:
            continue
        if da >= -1e-9 and db >= -1e-9:
            out.append((a, b))
            continue
        t = da / (da - db)
        m = a + (b - a) * t
        out.append((a, m) if da > 0 else (m, b))
    return out
