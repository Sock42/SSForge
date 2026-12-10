"""Synthetic test models, generated in code so the test suite needs no
third-party model files.

`tank()` is a simple tracked-vehicle hull, Z up, length along +Y, beam along
X, built to exercise the same features the real models did:

  - front glacis: a trapezoid, wider at the top, made of three triangles
    fanning from the middle of its top edge (the case that must decompose
    into one hull-square rectangle plus two side slivers)
  - a sharp convex crease (about 27 degrees) where the glacis meets the
    belly, so the lap-joint trim has work to do
  - a rear plate bent 1 degree down the centreline into two halves (the
    case for a panel placed across a slight bend)
  - flat roof and belly, sloped sides

`write_obj_with_seams` writes a mesh with every flat group's vertices
duplicated, the way Blender's OBJ export splits vertices along UV/normal
seams.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

# Key dimensions (metres)
BELLY_Z, ROOF_Z = 0.4, 0.9
FRONT_HALF_BOTTOM, HALF_TOP = 0.75, 1.0  # half-widths at belly and roof level
GLACIS_TOP_Y, LENGTH = 1.0, 5.0
REAR_BEND_DEG = 1.0


def tank() -> trimesh.Trimesh:
    hb, ht = FRONT_HALF_BOTTOM, HALF_TOP
    bend = np.tan(np.radians(REAR_BEND_DEG)) * ht  # centreline sticks out this far
    V = np.array([
        # 0-1: front bottom edge
        [-hb, 0, BELLY_Z], [hb, 0, BELLY_Z],
        # 2-4: glacis top edge (left, middle, right)
        [-ht, GLACIS_TOP_Y, ROOF_Z], [0, GLACIS_TOP_Y, ROOF_Z], [ht, GLACIS_TOP_Y, ROOF_Z],
        # 5-7: rear top (left, middle bent out, right)
        [-ht, LENGTH, ROOF_Z], [0, LENGTH + bend, ROOF_Z], [ht, LENGTH, ROOF_Z],
        # 8-10: rear bottom (left, middle, right)
        [-hb, LENGTH, BELLY_Z], [0, LENGTH + bend * hb / ht, BELLY_Z], [hb, LENGTH, BELLY_Z],
    ], float)
    F = [
        # glacis: three triangles from the top-middle vertex
        [0, 3, 2], [0, 1, 3], [1, 4, 3],
        # roof
        [2, 3, 6], [2, 6, 5], [3, 4, 7], [3, 7, 6],
        # rear, two halves bent at the centreline
        [5, 6, 9], [5, 9, 8], [6, 7, 10], [6, 10, 9],
        # belly
        [0, 8, 9], [0, 9, 1], [1, 9, 10],
        # sides (planar quads, sloped)
        [0, 2, 5], [0, 5, 8], [1, 10, 7], [1, 7, 4],
    ]
    m = trimesh.Trimesh(V, np.array(F), process=True)
    trimesh.repair.fix_normals(m)
    return m


def half_tank() -> trimesh.Trimesh:
    """Port (x <= 0) half of tank(), open along the centreline: a half-model
    for the mirror tests."""
    m = tank()
    half = m.slice_plane([0, 0, 0], [-1, 0, 0], cap=False)
    return trimesh.Trimesh(np.asarray(half.vertices), np.asarray(half.faces), process=True)


def write_obj_with_seams(mesh: trimesh.Trimesh, path: str | Path, up_y: bool = False) -> Path:
    """Write an OBJ in which every flat group of faces has its own copy of
    its vertices (Blender-style seams). up_y=True writes Y up / -Z forward,
    Blender's default export frame."""
    from core.rect_decompose import planar_regions

    V = np.asarray(mesh.vertices, float)
    if up_y:
        V = np.c_[V[:, 0], V[:, 2], -V[:, 1]]  # (x, y, z) -> (x, z, -y)
    F = np.asarray(mesh.faces, int)
    groups = planar_regions(mesh, np.ones(len(F), bool), min_faces=1)
    seen = {f for g in groups for f in g}
    groups += [[f] for f in range(len(F)) if f not in seen]
    lines, base = ["# synthetic, seams split per flat group"], 0
    for g in groups:
        idx = sorted({v for f in g for v in F[f]})
        remap = {v: base + i + 1 for i, v in enumerate(idx)}
        lines += [f"v {V[v][0]:.6f} {V[v][1]:.6f} {V[v][2]:.6f}" for v in idx]
        lines += ["f " + " ".join(str(remap[v]) for v in F[f]) for f in g]
        base += len(idx)
    path = Path(path)
    path.write_text("\n".join(lines) + "\n")
    return path


def export(mesh: trimesh.Trimesh, path: str | Path) -> str:
    mesh.export(str(path))
    return str(path)


def centred_square_craft() -> str:
    """A hand-built-style craft (root not rotated) from a BD build whose
    BD.PanelArmor is centred on its pivot: a 3x3 grid of 1 m squares in the
    X-Z plane, with right triangles (BD.PanelArmorTri) along the top edge,
    their corners snapped to the squares'."""
    parts = []
    k = 0

    def part(name, pos, w, sw, l, scalene=False, rot="0,0,0,1"):
        nonlocal k
        k += 1
        return f"""PART
{{
\tpart = {name}_{1000 + k}
\tpos = {pos[0]},{pos[1]},{pos[2]}
\trot = {rot}
\tMODULE
\t{{
\t\tname = HitpointTracker
\t\tArmorThickness = 25
\t}}
\tMODULE
\t{{
\t\tname = BDAdjustableArmor
\t\tWidth = {w}
\t\tscaleneWidth = {sw}
\t\tLength = {l}
\t\tscaleneTri = {"True" if scalene else "False"}
\t}}
}}"""

    for i in range(3):
        for j in range(3):
            parts.append(part("BD.PanelArmor", (i, 0, j), 1, 1, 1))
    # Right triangles below the grid: pivot at the hypotenuse midpoint, legs
    # W along X and L along Z, right angle at (-W/2, +L/2). Their top corners
    # sit on the grid's bottom edge (z = -0.5) only if the squares are
    # centred on their pivots; under the 1 m convention the grid would start
    # at z = +0.5 and nothing would meet.
    for i in range(3):
        parts.append(part("BD.PanelArmorTri", (i, 0, -1.0), 1, 1, 1))
    return "ship = synthetic\n" + "\n".join(parts) + "\n"
