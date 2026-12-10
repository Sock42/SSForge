"""Rectangle pairing: exact rectangles only, one per grid cell, correct sizing,
and the square panel's frame (Y outward, centre pivot) survives the writer."""

import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import trimesh

from core.importer import load_mesh
from core.rect_merge import find_rectangle_pairs, rectangle_panel

ROOT = Path(__file__).parent.parent


def _pairs(path):
    m = load_mesh(str(path)).mesh
    pairs, st = find_rectangle_pairs(m, np.ones(len(m.faces), bool))
    return m, pairs, st


def test_cube_gives_six_squares(tmp_path):
    p = tmp_path / "cube.stl"
    trimesh.creation.box(extents=[4, 4, 4]).export(p)
    m, pairs, st = _pairs(p)
    assert st.rectangles == 6 and st.candidates == 6
    for fa, fb, va, vb in pairs:
        panel = rectangle_panel(m, fa, fb, va, vb)
        assert panel.kind == "square"
        assert np.allclose(panel.dims, (4, 4, 4))
        assert abs(np.linalg.det(panel.basis) - 1) < 1e-9
        # Y column is the outward normal
        assert np.dot(panel.basis[:, 1], panel.center - m.bounds.mean(axis=0)) > 0


def test_parallelograms_rejected(tmp_path):
    box = trimesh.creation.box(extents=[4, 4, 4])
    S = np.eye(4)
    S[0, 1] = 0.5
    box.apply_transform(S)
    p = tmp_path / "shear.stl"
    box.export(p)
    _, _, st = _pairs(p)
    # +-z faces become parallelograms; the other four stay rectangular
    assert st.rectangles == 4


def test_grid_one_rectangle_per_cell(tmp_path):
    xs, ys = 4, 3
    V = [[i, j, 0] for j in range(ys + 1) for i in range(xs + 1)]
    idx = lambda i, j: j * (xs + 1) + i  # noqa: E731
    F = []
    for j in range(ys):
        for i in range(xs):
            a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
            F += [[a, b, c], [a, c, d]] if (i + j) % 2 else [[a, b, d], [b, c, d]]
    p = tmp_path / "grid.stl"
    trimesh.Trimesh(np.array(V, float), np.array(F)).export(p)
    m, pairs, st = _pairs(p)
    assert st.rectangles == xs * ys
    for pr in pairs:
        panel = rectangle_panel(m, *pr)
        assert np.allclose(panel.dims, (1, 1, 1))


def _hull_parts(txt):
    """Craft text without the root part (the first PART block, an armour cube)."""
    lines = txt.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "PART")
    end = next(i for i in range(start + 2, len(lines)) if lines[i] == "}")
    return "\n".join(lines[:start] + lines[end + 1:])


def test_writer_emits_square_parts(tmp_path):
    p = tmp_path / "box.stl"
    trimesh.creation.box(extents=[2, 6, 3]).export(p)
    subprocess.run(
        [sys.executable, "slopforge.py", "-i", str(p), "-s", "0.01",
         "-o", "rect_test.craft", "--merge-rects"],
        cwd=ROOT, check=True, capture_output=True,
    )
    txt = _hull_parts((ROOT / "output" / "rect_test.craft").read_text())
    assert txt.count("part = BD.PanelArmor_") == 6
    assert txt.count("part = BD.PanelArmorIsoTri_") == 0
    dims = sorted(set(re.findall(r"Width = (\S+)\s+scaleneWidth = \S+\s+Length = (\S+)", txt)))
    assert dims == [("3", "2"), ("6", "2"), ("6", "3")]
    assert "scaleneTri = False" in txt and "scaleneTri = True" not in txt
    (ROOT / "output" / "rect_test.craft").unlink()


def _rot_col(q, j):
    x, y, z, w = q
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return R[:, j]


def test_square_pivot_is_on_edge(tmp_path):
    """BD's rectangular panel centre sits a constant 1.0 m from its pivot along
    +Z, independent of Length and of --scale. So part pos + 1.0*Z must be the
    face centre (after the flush offset), for every face of a box."""
    p = tmp_path / "box.stl"
    trimesh.creation.box(extents=[2, 6, 3]).export(p)
    for scale in ("1.0", "2.5"):
        subprocess.run(
            [sys.executable, "slopforge.py", "-i", str(p), "-s", "0.01", "--scale", scale,
             "-o", "pivot_test.craft", "--merge-rects"],
            cwd=ROOT, check=True, capture_output=True,
        )
        txt = _hull_parts((ROOT / "output" / "pivot_test.craft").read_text())
        parts = re.findall(
            r"part = BD\.PanelArmor_\d+.*?\n\tpos = ([^\r\n]+).*?\n\trot = ([^\r\n]+).*?Length = (\S+)",
            txt, re.S,
        )
        assert len(parts) == 6
        centres = []
        for pos, rot, L in parts:
            pos = np.array([float(v) for v in pos.split(",")])
            q = [float(v) for v in rot.split(",")]
            centres.append(pos + 1.0 * _rot_col(q, 2))
        centres = np.array(centres)
        box_c = centres.mean(axis=0)
        s = float(scale)
        # Face centres of a 2x6x3 box are at half-extent along the normal, minus the
        # 12.5 mm flush offset (not scaled); normals are axis-aligned.
        for c, (pos, rot, L) in zip(centres, parts):
            n = _rot_col([float(v) for v in rot.split(",")], 1)
            axis = int(np.argmax(np.abs(n)))
            d = c - box_c
            # along the normal: half-extent*scale - 0.0125; perpendicular: ~0
            along = abs(np.dot(d, n))
            perp = np.linalg.norm(d - np.dot(d, n) * n)
            assert perp < 1e-6, perp
            assert any(abs(along - (h * s - 0.0125)) < 1e-6 for h in (1.0, 3.0, 1.5)), along
        (ROOT / "output" / "pivot_test.craft").unlink()
