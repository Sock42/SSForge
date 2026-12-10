"""Craft decompiler: KSP .craft -> BD armour panel geometry -> OBJ for Blender.

Reads any craft file (SlopForge output or hand-built in the SPH), picks out
the BD procedural armour parts (BD.PanelArmorIsoTri and BD.PanelArmor), and
rebuilds each plate from its pos/rot/Width/scaleneWidth/Length/ArmorThickness
using the exact inverse of the conventions the writer was calibrated with:

  triangle  pivot at mid-height; in the part's local frame the apex is at
            (0, 0, -L/2), the base runs from (+Width/2, 0, +L/2) to
            (-scaleneWidth/2, 0, +L/2); local +Y is the plate normal.
  right     (BD.PanelArmorTri) pivot at the hypotenuse midpoint; legs Width
            along X and Length along Z; right-angle corner at (-W/2, 0, +L/2),
            hypotenuse from (+W/2, 0, +L/2) to (-W/2, 0, -L/2).
  square    corners at centre +- X*Width/2 +- Z*Length/2, where the centre is
            either the pivot or 1.0 m along local +Z depending on the BD build
            (detected per craft, see SQUARE_CENTRE_CANDIDATES_M).
  thickness the plate is centred on the part origin along local Y, so the
            "outer" face (the mesh surface for SlopForge output) is at +Y*t/2.

Part positions in a craft are relative to the root part's rotation.
SlopForge's root is rotated 90 deg about X and hand-built crafts' roots are
whatever the builder placed first, so every plate is first taken into the
common frame (root rotation applied) and then into SlopForge's mesh frame
(the writer's root rotation undone, X negated for handedness). Result: any
craft decompiles Z-up with length along Y, exactly what the converter
expects back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ARMOR_PARTS = ("BD.PanelArmorIsoTri", "BD.PanelArmorTri", "BD.PanelArmor")
# BD.PanelArmor's mesh origin differs between BD Armory builds: in some the
# plate is centred on the pivot, in others its centre sits a constant 1.0 m
# along local +Z (the build SlopForge's writer was calibrated against). The
# reader detects which by checking where the squares' corners meet the
# neighbouring plates, and falls back to the writer's convention.
SQUARE_CENTRE_CANDIDATES_M = (1.0, 0.0)
SQUARE_CENTRE_DEFAULT_M = 1.0


# --------------------------------------------------------------------------- #
# KSP config parser
# --------------------------------------------------------------------------- #


@dataclass
class Node:
    name: str
    values: Dict[str, str] = field(default_factory=dict)
    children: List["Node"] = field(default_factory=list)

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.values.get(key, default)

    def find_all(self, name: str) -> List["Node"]:
        return [c for c in self.children if c.name == name]

    def module(self, module_name: str) -> Optional["Node"]:
        for m in self.find_all("MODULE"):
            if m.get("name") == module_name:
                return m
        return None


def parse_craft(text: str) -> Node:
    """Parse KSP's config format (KEY = VALUE lines and NAME { ... } blocks)."""
    root = Node("ROOT")
    stack = [root]
    pending: Optional[str] = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line == "{":
            node = Node(pending or "")
            stack[-1].children.append(node)
            stack.append(node)
            pending = None
        elif line == "}":
            if len(stack) > 1:
                stack.pop()
        elif "=" in line:
            k, v = line.split("=", 1)
            stack[-1].values[k.strip()] = v.strip()
        else:
            if line.endswith("{"):
                node = Node(line[:-1].strip())
                stack[-1].children.append(node)
                stack.append(node)
            else:
                pending = line
    return root


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #


@dataclass
class Plate:
    name: str
    kind: str  # "triangle" | "right" | "square"
    origin: np.ndarray  # KSP world, part pivot
    axes: np.ndarray  # 3x3, columns = local X, Y (normal), Z in KSP world
    width: float
    scalene_width: float
    length: float
    thickness_mm: float
    outline_local: np.ndarray  # (n,3) in the part's local frame, on the mid-plane

    def outline(self, surface: str = "outer") -> np.ndarray:
        """(n,3) outline in KSP world. surface: 'outer' (+Y t/2), 'mid', 'inner'."""
        off = {"outer": 0.5, "mid": 0.0, "inner": -0.5}[surface] * self.thickness_mm / 1000.0
        pts = self.outline_local.copy()
        pts[:, 1] += off
        return self.origin + pts @ self.axes.T

    def box(self) -> Tuple[np.ndarray, np.ndarray]:
        """(outer outline, inner outline) in KSP world for a solid plate."""
        return self.outline("outer"), self.outline("inner")


def _quat_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    n = np.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def _vec(s: Optional[str]) -> Optional[np.ndarray]:
    if not s:
        return None
    try:
        return np.array([float(v) for v in s.split(",")], float)
    except ValueError:
        return None


def _square_local(W: float, L: float, zc: float) -> np.ndarray:
    c = np.array([0.0, 0.0, zc])
    return np.array([
        c + [-W / 2, 0, -L / 2], c + [W / 2, 0, -L / 2],
        c + [W / 2, 0, L / 2], c + [-W / 2, 0, L / 2],
    ])


def _corner_fit(plates: List[Plate], zc: float, tol: float = 0.02) -> int:
    """How many square corners (with centre offset zc) coincide with a corner
    of some other plate. The right convention scores far higher on any
    hand-built hull, where plates are snapped edge to edge."""
    others = [p for p in plates if p.kind != "square"]
    squares = [p for p in plates if p.kind == "square"]
    if not squares:
        return 0
    sq_outlines = []
    for p in squares:
        local = _square_local(p.width, p.length, zc)
        sq_outlines.append(p.origin + local @ p.axes.T)
    ref_other = np.vstack([p.outline("mid") for p in others]) if others else np.zeros((0, 3))
    hits = 0
    for i, o in enumerate(sq_outlines):
        ref_sq = np.vstack([sq_outlines[j] for j in range(len(sq_outlines)) if j != i]) if len(sq_outlines) > 1 else np.zeros((0, 3))
        ref = np.vstack([ref_other, ref_sq]) if len(ref_other) or len(ref_sq) else None
        if ref is None:
            continue
        for c in o:
            if np.min(np.linalg.norm(ref - c, axis=1)) < tol:
                hits += 1
    return hits


def read_plates(craft_text: str, square_centre: Optional[float] = None) -> Tuple[List[Plate], List[str]]:
    """All BD armour plates in the craft, plus the names of skipped parts.
    square_centre: metres along local +Z from pivot to the square's centre;
    None = detect per craft (fit against neighbouring plates)."""
    plates, skipped, info = read_plates_info(craft_text, square_centre)
    return plates, skipped


# SlopForge's root part: a small, very thick square plate (craft_writer.ROOT_CUBE).
# It holds the craft together rather than being part of the hull, so it is left
# out of the decompile. Kept in step with the writer by a test.
SLOPFORGE_ROOT = {"part": "BD.PanelArmor", "size_m": 0.25, "thickness_mm": 250.0}


def _is_slopforge_root(part: "Node", base: str) -> bool:
    if base != SLOPFORGE_ROOT["part"]:
        return False
    adj = part.module("BDAdjustableArmor")
    hp = part.module("HitpointTracker")
    if adj is None or hp is None:
        return False
    try:
        W = float(adj.get("Width", 0) or 0)
        L = float(adj.get("Length", 0) or 0)
        t = float(hp.get("ArmorThickness", 0) or 0)
    except ValueError:
        return False
    s = SLOPFORGE_ROOT["size_m"]
    return abs(W - s) < 1e-6 and abs(L - s) < 1e-6 and abs(t - SLOPFORGE_ROOT["thickness_mm"]) < 1e-6


# The writer's root part rotation (90 deg about X), xyzw
_WRITER_ROOT_ROT = (0.7071067811865476, 0.0, 0.0, 0.7071067811865476)


def read_plates_info(craft_text: str, square_centre: Optional[float] = None):
    root = parse_craft(craft_text)
    plates: List[Plate] = []
    skipped: List[str] = []
    parts = root.find_all("PART")
    # Frame: root rotation applied, then the writer's root rotation undone
    M = np.eye(3)
    if parts:
        rq = _vec(parts[0].get("rot"))
        if rq is not None and len(rq) == 4:
            M = _quat_to_matrix(*_WRITER_ROOT_ROT).T @ _quat_to_matrix(*rq)
    for idx, part in enumerate(parts):
        pname = part.get("part", "")
        base = pname.rsplit("_", 1)[0]
        if base not in ARMOR_PARTS:
            skipped.append(pname)
            continue
        if idx == 0 and _is_slopforge_root(part, base):
            skipped.append(pname)
            continue
        pos = _vec(part.get("pos"))
        rot = _vec(part.get("rot"))
        adj = part.module("BDAdjustableArmor")
        hp = part.module("HitpointTracker")
        if pos is None or rot is None or len(rot) != 4 or adj is None:
            skipped.append(pname)
            continue
        W = float(adj.get("Width", 0) or 0)
        SW = float(adj.get("scaleneWidth", W) or W)
        L = float(adj.get("Length", 0) or 0)
        t_mm = float(hp.get("ArmorThickness", 25) or 25) if hp else 25.0
        axes = M @ _quat_to_matrix(*rot)
        pos = M @ pos
        if base == "BD.PanelArmor":
            local = _square_local(W, L, SQUARE_CENTRE_DEFAULT_M)  # provisional; fixed below
            kind = "square"
        elif base == "BD.PanelArmorTri":
            local = np.array([
                [W / 2, 0.0, L / 2],       # hypotenuse end on +X
                [-W / 2, 0.0, -L / 2],     # hypotenuse end on -Z
                [-W / 2, 0.0, L / 2],      # right-angle corner
            ])
            kind = "right"
        else:
            scalene = (adj.get("scaleneTri", "True") or "True").lower() == "true"
            sw = SW if scalene else W
            local = np.array([
                [0.0, 0.0, -L / 2],          # apex
                [W / 2, 0.0, L / 2],         # base end on +X
                [-sw / 2, 0.0, L / 2],       # base end on -X
            ])
            kind = "triangle"
        plates.append(Plate(pname, kind, pos, axes, W, SW, L, t_mm, local))

    # Square centre convention: given, or detected by corner coincidence
    info = {"square_centre_m": SQUARE_CENTRE_DEFAULT_M, "square_fit": {}}
    if any(p.kind == "square" for p in plates):
        if square_centre is None:
            scores = {zc: _corner_fit(plates, zc) for zc in SQUARE_CENTRE_CANDIDATES_M}
            info["square_fit"] = scores
            best = max(scores, key=lambda z: (scores[z], -abs(z - SQUARE_CENTRE_DEFAULT_M)))
            zc = best if scores[best] > 0 else SQUARE_CENTRE_DEFAULT_M
        else:
            zc = float(square_centre)
        info["square_centre_m"] = zc
        for p in plates:
            if p.kind == "square":
                p.outline_local = _square_local(p.width, p.length, zc)
    return plates, skipped, info


# --------------------------------------------------------------------------- #
# OBJ output
# --------------------------------------------------------------------------- #


def to_blender(p: np.ndarray) -> np.ndarray:
    """KSP world (left-handed) -> right-handed mesh coordinates: negate X."""
    q = np.asarray(p, float).copy()
    q[..., 0] = -q[..., 0]
    return q


def write_obj(plates: List[Plate], path: Path, surface: str = "outer", solid: bool = False,
              recentre: bool = True) -> Dict[str, int]:
    """Write one OBJ object per plate. surface: which face becomes the mesh
    ('outer' = the mesh surface for SlopForge output). solid=True writes each
    plate as a closed thin box instead. Faces wind CCW about the plate normal.
    Returns counts."""
    lines = ["# SlopForge craft decompile", f"# {len(plates)} BD armour plates", ""]
    vcount = 0
    tris = squares = 0
    shift = np.zeros(3)
    if recentre and plates:
        allpts = np.vstack([to_blender(p.outline("mid")) for p in plates])
        shift = allpts.mean(axis=0)
    by_thickness: Dict[float, int] = {}
    for p in plates:
        nrm = to_blender(p.axes[:, 1]) * np.array([1, 1, 1])
        # Negating X of positions is a reflection; a face's winding must be
        # reversed to keep it CCW about the (also reflected) normal.
        if solid:
            outer, inner = p.box()
            outer, inner = to_blender(outer) - shift, to_blender(inner) - shift
            n = len(outer)
            pts = np.vstack([outer, inner])
            faces = []
            faces.append([i for i in range(n)][::-1])                       # outer
            faces.append([n + i for i in range(n)])                          # inner
            for i in range(n):
                j = (i + 1) % n
                faces.append([i, n + i, n + j, j])                           # sides
        else:
            pts = to_blender(p.outline(surface)) - shift
            faces = [[i for i in range(len(pts))][::-1]]
        # Thickness rides in the object name (it survives Blender as long as
        # the object isn't renamed); the converter reads it back per plate.
        lines.append(f"o {p.name}__t{p.thickness_mm:g}mm")
        lines.append(f"# {p.kind} W={p.width:.4g} sW={p.scalene_width:.4g} L={p.length:.4g} t={p.thickness_mm:g}mm")
        for v in pts:
            lines.append(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
        for f in faces:
            lines.append("f " + " ".join(str(vcount + i + 1) for i in f))
        vcount += len(pts)
        by_thickness[p.thickness_mm] = by_thickness.get(p.thickness_mm, 0) + 1
        if p.kind == "square":
            squares += 1
        else:
            tris += 1  # isosceles/scalene and right triangles
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"plates": len(plates), "triangles": tris, "squares": squares, "thicknesses": by_thickness}


def craft_to_obj(craft_path: str | Path, obj_path: str | Path, surface: str = "outer",
                 solid: bool = False, recentre: bool = True,
                 square_centre: Optional[float] = None) -> Dict[str, object]:
    text = Path(craft_path).read_text(encoding="utf-8", errors="replace")
    plates, skipped, info = read_plates_info(text, square_centre)
    counts = write_obj(plates, Path(obj_path), surface=surface, solid=solid, recentre=recentre)
    counts["skipped_parts"] = skipped
    counts["right_triangles"] = sum(1 for p in plates if p.kind == "right")
    counts.update(info)
    return counts
