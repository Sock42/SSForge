"""Sharp-crease trimming must produce an exact lap joint on every coplanar face
touching the crease (edge-owning or corner-touching): nothing pokes through the
neighbouring plane, and exactly a setback x crease-length strip is removed.
Box corners (90 deg) must be untouched."""

import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).parent))
from _lipmesh import lip_prism  # noqa: E402

from core.importer import load_mesh  # noqa: E402
from core.crease_trim import trim_sharp_creases, _poly_area_vec  # noqa: E402


def _check_all_creases(m, trimmed, t, exact_area=True):
    """exact_area: assert exactly setback x crease-length is removed from each
    plane. Only valid when a plane has a single sharp crease (strips from two
    creases overlap at a shared corner)."""
    N, V, F, A = m.face_normals, m.vertices, m.faces, m.area_faces

    def emitted(fi):
        return trimmed.get(fi, [V[F[fi]]])

    checked = 0
    for (fa, fb), (va, vb) in zip(m.face_adjacency, m.face_adjacency_edges):
        phi = np.pi - np.arccos(np.clip(np.dot(N[fa], N[fb]), -1, 1))
        if t * np.cos(phi) <= 0.001:
            continue
        apex_b = next(v for v in F[fb] if v not in (va, vb))
        if np.dot(V[apex_b] - V[va], N[fa]) >= 0:
            continue
        cap, tuck = (fa, fb) if A[fa] >= A[fb] else (fb, fa)
        e = V[va]
        L = np.linalg.norm(V[vb] - V[va])
        for side, other in ((cap, tuck), (tuck, cap)):
            coplanar = [
                f for f in range(len(F))
                if np.dot(N[f], N[side]) > 0.9998
                and all(abs(np.dot(V[v] - e, N[side])) < 1e-3 for v in F[f])
            ]
            s = t / np.tan(phi) if side == cap else t / np.sin(phi)
            orig = sum(A[f] for f in coplanar)
            new = sum(np.linalg.norm(_poly_area_vec(tr)) for f in coplanar for tr in emitted(f))
            if exact_area:
                assert abs(new - (orig - s * L)) < 1e-6, "strip not removed exactly"
            else:
                assert 0 < new <= orig - s * L + 1e-6
            for f in coplanar:
                for tr in emitted(f):
                    # winding preserved
                    assert np.dot(np.cross(tr[1] - tr[0], tr[2] - tr[0]), N[f]) > 0
                    for p in tr:
                        assert np.dot(p - t * N[side] - e, N[other]) <= 1e-6, "poke-through"
                        if side == tuck:
                            assert np.dot(p - e, N[cap]) <= -t + 1e-6, "tuck not under cap"
        checked += 1
    return checked


def test_wedge_edges(tmp_path):
    phi = np.radians(30)
    L = 6.0
    tri2d = np.array([[0, 0], [L, 0], [L * np.cos(phi), L * np.sin(phi)]])
    prism = trimesh.creation.extrude_triangulation(tri2d, np.array([[0, 1, 2]]), height=8.0)
    p = tmp_path / "wedge.stl"
    prism.export(p)
    m = load_mesh(str(p)).mesh
    trimmed, st = trim_sharp_creases(m, 0.025)
    assert st.sharp_creases >= 1 and st.insets_clamped == 0
    assert _check_all_creases(m, trimmed, 0.025, exact_area=False) >= 1


def test_deck_lip_corner_touching_faces(tmp_path):
    p = lip_prism(str(tmp_path / "lip.stl"))
    m = load_mesh(p).mesh
    trimmed, st = trim_sharp_creases(m, 0.025)
    assert st.sharp_creases == 1
    assert st.corner_faces_trimmed == 2      # the two off-edge halves of each quad
    assert st.extra_panels == 2              # each clipped corner -> quad -> 2 tris
    assert _check_all_creases(m, trimmed, 0.025) == 1


def test_box_corners_untouched(tmp_path):
    p = tmp_path / "cube.stl"
    trimesh.creation.box(extents=[4, 4, 4]).export(p)
    m = load_mesh(str(p)).mesh
    trimmed, st = trim_sharp_creases(m, 0.025)
    assert st.sharp_creases == 0 and trimmed == {}


def test_tiny_faces_clamped_not_inverted(tmp_path):
    phi = np.radians(10)
    tri2d = np.array([[0, 0], [6, 0], [6 * np.cos(phi), 6 * np.sin(phi)]])
    prism = trimesh.creation.extrude_triangulation(tri2d, np.array([[0, 1, 2]]), height=8.0)
    p = tmp_path / "thin.stl"
    prism.export(p)
    m = load_mesh(str(p)).mesh
    trimmed, st = trim_sharp_creases(m, 5.0)   # absurd thickness forces clamping
    assert st.insets_clamped > 0
    for fi, tris in trimmed.items():
        n0 = m.face_normals[fi]
        for tr in tris:
            n1 = np.cross(tr[1] - tr[0], tr[2] - tr[0])
            assert np.dot(n0, n1) > 0 and np.linalg.norm(n1) > 0
