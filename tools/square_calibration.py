#!/usr/bin/env python3
"""Generate output/square_calibration.craft to pin down BD.PanelArmor's frame.

Five clusters, spaced 10 m apart along X (left to right in the SPH):

  Each cluster has a 2 m x 6 m flat rectangle built from two TRIANGLE panels
  (known-good calibration) lying flat, and hovering 0.3 m above it the same
  rectangle as ONE SQUARE panel under a different hypothesis:

    A  Width, Length = full side lengths (current default)
    B  half: Width, Length = 0.5 x side (BD treats them as half-extents)
    C  double: Width, Length = 2 x side
    D  swap: Width along our Length axis and vice versa
    E  reference only: no square panel (so you can see the bare triangles)

  The 6 m side runs fore-aft (along the SPH's long axis); the 2 m side runs
  across.

How to read it: find the cluster whose square exactly shadows the triangle
pair below it. If a cluster is the right size but shifted sideways or
lengthways, the pivot is not at the panel's centre; note by how much (half a
side = edge pivot). If the right-sized square is rotated 90 degrees, swap
axes. Then set SQUARE_CALIBRATION in core/craft_writer.py accordingly:

    A -> nothing to change
    B -> width_factor = 0.5, length_factor = 0.5
    C -> width_factor = 2.0, length_factor = 2.0
    D -> swap_axes = True (combine with B/C factors if also wrong-sized)
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.orientation import pca_axes  # noqa: E402
from core.tri_to_panel import panel_from_triangle  # noqa: E402
from core.rect_merge import find_rectangle_pairs, rectangle_panel  # noqa: E402
from core.panels import Panel  # noqa: E402
from core.craft_writer import write_craft  # noqa: E402

W, L = 2.0, 6.0  # across, fore-aft
HOVER = 0.3
SPACING = 10.0


def flat_rect_mesh(x0: float, w: float = W, l: float = L, y0: float = 0.0) -> trimesh.Trimesh:
    v = np.array(
        [[x0 - w / 2, y0 - l / 2, 0], [x0 + w / 2, y0 - l / 2, 0],
         [x0 + w / 2, y0 + l / 2, 0], [x0 - w / 2, y0 + l / 2, 0]], float
    )
    f = np.array([[0, 1, 2], [0, 2, 3]])  # CCW seen from +Z -> normal up
    m = trimesh.Trimesh(v, f, process=False)
    return m


def main() -> None:
    pivot_mode = "--pivot" in sys.argv
    fine_mode = "--fine" in sys.argv
    tiles_mode = "--tiles" in sys.argv
    panels = []
    if tiles_mode:
        # Coplanar tiles sharing straight edges, so any size or pivot error
        # shows as a gap/overlap on a seam. Left to right along X:
        #   T1  2x6 rectangle as TWO TRIANGLES        x -2..0
        #   T2  2x6 SQUARE (known good)               x  0..2
        #   T3  1x3 SQUARE                            x  2..3
        #   T4  0.5x1.5 SQUARE                        x  3..3.5
        #   T5  1x3 rectangle as TWO TRIANGLES        x  3.5..4.5
        # All centred on y=0. Report which seams are clean.
        specs = [
            ("T1 tri 2x6", -1.0, 2.0, 6.0, "tri"),
            ("T2 sq 2x6", 1.0, 2.0, 6.0, "sq"),
            ("T3 sq 1x3", 2.5, 1.0, 3.0, "sq"),
            ("T4 sq 0.5x1.5", 3.25, 0.5, 1.5, "sq"),
            ("T5 tri 1x3", 4.0, 1.0, 3.0, "tri"),
        ]
        for name, xc, w, l, kind in specs:
            m = flat_rect_mesh(xc, w, l, 0.0)
            axes = pca_axes(m.vertices)
            if kind == "tri":
                for i, face in enumerate(m.faces):
                    v1, v2, v3 = m.vertices[face]
                    pnl = panel_from_triangle(v1, v2, v3, m, i, mesh_axes=axes)
                    pnl.kind = "scalene"
                    panels.append(pnl)
            else:
                pairs, _ = find_rectangle_pairs(m, np.ones(2, bool))
                panels.append(rectangle_panel(m, *pairs[0], mesh_axes=axes))
            print(f"{name:14s} x={xc - w / 2:.2f}..{xc + w / 2:.2f}")
        out = Path("output") / "square_calibration_tiles.craft"
        write_craft(panels, out, flush_outer_face=True)
        print(f"\nWrote {out}.")
        return

    if fine_mode:
        # Fine pivot sweep. Two rows of clusters, 4 m apart along X:
        #   row 1 (nearer): 2 m x 6 m rectangles, row 2: 1 m x 3 m rectangles.
        # Cluster k (1..9) places the pivot 0.90 + 0.025*(k-1) metres from the
        # panel centre along -Z (5 = the calibrated 1.0 m). The same number
        # should line up in both rows if the offset is a true constant.
        import core.craft_writer as cw
        cw.SQUARE_CALIBRATION["centre_from_pivot_m"] = (0.0, 0.0)
        offsets_m = [0.90 + 0.025 * k for k in range(9)]  # 1=0.900 ... 5=1.000 ... 9=1.100
        rows = [(2.0, 6.0, 0.0), (1.0, 3.0, 9.0)]
        for (w, l, y0) in rows:
            for k, oz in enumerate(offsets_m):
                x0 = k * 4.0
                m = flat_rect_mesh(x0, w, l, y0)
                axes = pca_axes(m.vertices)
                for i, face in enumerate(m.faces):
                    v1, v2, v3 = m.vertices[face]
                    p = panel_from_triangle(v1, v2, v3, m, i, mesh_axes=axes)
                    p.kind = "scalene"
                    panels.append(p)
                pairs, _ = find_rectangle_pairs(m, np.ones(2, bool))
                sq = rectangle_panel(m, *pairs[0], mesh_axes=axes)
                d = -sq.basis[:, 2] * oz
                panels.append(Panel(
                    kind="square",
                    center=sq.center + sq.basis[:, 1] * 0.1 + d,
                    basis=sq.basis,
                    dims=sq.dims,
                    vertices=sq.vertices,
                ))
        out = Path("output") / "square_calibration_fine.craft"
        write_craft(panels, out, flush_outer_face=True)
        print(f"Wrote {out}: 9 clusters per row, pivot->centre 0.900..1.100 m in 25 mm steps (5 = 1.0 m).")
        return

    if pivot_mode:
        # Hand-shift the part positions with the writer's own pivot offset
        # disabled, otherwise the shift is applied twice.
        import core.craft_writer as cw
        cw.SQUARE_CALIBRATION["centre_from_pivot_m"] = (0.0, 0.0)
        # Size is known good (full side lengths). Now find the pivot: shift the
        # part position by half a side along each local axis, both signs.
        # F: +W/2 along local X   G: -W/2 along local X
        # H: +L/2 along local Z   I: -L/2 along local Z   J: reference
        hypotheses = [
            ("F +X", (0.5, 0.0)),
            ("G -X", (-0.5, 0.0)),
            ("H +Z", (0.0, 0.5)),
            ("I -Z", (0.0, -0.5)),
            ("J ref", None),
        ]
        for k, (name, shift) in enumerate(hypotheses):
            x0 = k * SPACING
            m = flat_rect_mesh(x0)
            axes = pca_axes(m.vertices)
            for i, face in enumerate(m.faces):
                v1, v2, v3 = m.vertices[face]
                p = panel_from_triangle(v1, v2, v3, m, i, mesh_axes=axes)
                p.kind = "scalene"
                panels.append(p)
            if shift is None:
                continue
            pairs, _ = find_rectangle_pairs(m, np.ones(2, bool))
            sq = rectangle_panel(m, *pairs[0], mesh_axes=axes)
            length, width, _ = sq.dims
            fx, fz = shift
            d = sq.basis[:, 0] * (fx * width) + sq.basis[:, 2] * (fz * length)
            panels.append(Panel(
                kind="square",
                center=sq.center + sq.basis[:, 1] * HOVER + d,
                basis=sq.basis,
                dims=sq.dims,
                vertices=sq.vertices,
            ))
            print(f"{name:6s} part pos shifted by {np.round(d, 2)} (mesh frame)")
        out = Path("output") / "square_calibration_pivot.craft"
        write_craft(panels, out, flush_outer_face=True)
        print(f"\nWrote {out}. Find the cluster whose square shadows its triangles.")
        return

    hypotheses = [
        ("A full", 1.0, 1.0, False),
        ("B half", 0.5, 0.5, False),
        ("C double", 2.0, 2.0, False),
        ("D swap", 1.0, 1.0, True),
        ("E ref", None, None, False),
    ]
    for k, (name, wf, lf, swap) in enumerate(hypotheses):
        x0 = k * SPACING
        m = flat_rect_mesh(x0)
        axes = pca_axes(m.vertices)
        # Reference triangles
        for i, face in enumerate(m.faces):
            v1, v2, v3 = m.vertices[face]
            p = panel_from_triangle(v1, v2, v3, m, i, mesh_axes=axes)
            p.kind = "scalene"
            panels.append(p)
        if wf is None:
            continue
        pairs, _ = find_rectangle_pairs(m, np.ones(2, bool))
        assert len(pairs) == 1, name
        sq = rectangle_panel(m, *pairs[0], mesh_axes=axes)
        length, width, _ = sq.dims
        if swap:
            length, width = width, length
        sq = Panel(
            kind="square",
            center=sq.center + sq.basis[:, 1] * HOVER,
            basis=sq.basis,
            dims=(length * lf, width * wf, width * wf),
            vertices=sq.vertices,
        )
        panels.append(sq)
        print(f"{name:9s} Width={width * wf:.2f} Length={length * lf:.2f} at x={x0:.0f}")

    out = Path("output") / "square_calibration.craft"
    write_craft(panels, out, flush_outer_face=True)
    print(f"\nWrote {out}. Load it in the SPH and find the cluster whose square")
    print("exactly shadows the triangle pair beneath it (see docstring).")


if __name__ == "__main__":
    main()
