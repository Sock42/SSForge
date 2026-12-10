"""Flat-region decomposition: largest inscribed rectangle plus slivers, exact
area coverage, and the region grouping splitting at creases."""
from conftest import model
import numpy as np
import trimesh
from shapely.geometry import Polygon

from core.rect_decompose import decompose_region, DecomposeOptions, largest_rectangle, planar_regions
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.importer import load_mesh


def _area(t, n):
    return abs(np.dot(np.cross(t[1] - t[0], t[2] - t[0]), n)) / 2


def test_trapezoid_front_plate():
    BL, BR, TR, TL = np.array([0, 0, 0.]), np.array([4, 0, 0.]), np.array([3.5, 0, 2.]), np.array([0.5, 0, 2.])
    apex = (TL + TR) / 2
    tris = [np.vstack([BL, BR, apex]), np.vstack([TL, apex, BL]), np.vstack([apex, TR, BR])]
    n = np.array([0, -1, 0.])
    panels, left = decompose_region(tris, n, DecomposeOptions())
    assert len(panels) == 1 and len(left) == 2
    assert np.allclose(sorted(panels[0].dims[:2]), [2, 3])
    assert np.allclose(panels[0].basis[:, 1], n)
    total = sum(_area(t, n) for t in left) + panels[0].dims[0] * panels[0].dims[1]
    assert abs(total - 7.0) < 1e-6
    for t in left:
        assert np.dot(np.cross(t[1] - t[0], t[2] - t[0]), n) > 0  # winding kept


def test_l_deck_two_rectangles():
    from trimesh.creation import triangulate_polygon
    v, f = triangulate_polygon(Polygon([(0, 0), (6, 0), (6, 2), (3, 2), (3, 4), (0, 4)]), engine="earcut")
    tris = [np.c_[v[t], np.zeros(3)] for t in f]
    panels, left = decompose_region(tris, np.array([0, 0, 1.]), DecomposeOptions())
    assert len(panels) == 2 and len(left) == 0
    assert abs(sum(p.dims[0] * p.dims[1] for p in panels) - 18) < 1e-4


def test_largest_rectangle_in_l():
    r = largest_rectangle(Polygon([(0, 0), (6, 0), (6, 2), (3, 2), (3, 4), (0, 4)]))
    assert abs((r[2] - r[0]) * (r[3] - r[1]) - 12) < 1e-4


def test_regions_split_at_creases(tmp_path):
    p = tmp_path / "cube.stl"
    trimesh.creation.box(extents=[4, 4, 4]).export(p)
    m = load_mesh(str(p)).mesh
    regions = planar_regions(m, np.ones(len(m.faces), bool))
    assert len(regions) == 6 and all(len(r) == 2 for r in regions)


def test_pipeline_auto_mode():
    r = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="auto"))
    assert r.stats["regions_decomposed"] >= 1
    rects = [p for p in r.panels if p.kind == "square" and "rect" in p.tags]
    assert rects and all("region" in p.meta for p in rects)
    slivers = [p for p in r.panels if "sliver" in p.tags]
    assert slivers and all("region" in p.meta for p in slivers)


def test_alignment_picks_upright_rectangle_on_rear_halves():
    r = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="auto"))
    rear = [p for p in r.panels if p.kind == "square" and p.basis[1, 1] > 0.9 and p.center[1] > 5.5]
    assert rear
    for p in rear:
        tilt = np.degrees(np.arctan2(abs(p.basis[2, 0]), abs(p.basis[0, 0])))
        assert tilt < 1.0



def test_blender_obj_glacis_square_to_hull():
    """Blender OBJ export (Y up, vertices split on UV/normal seams). The
    front glacis is a trapezoid of three triangles; it must weld into one
    region and decompose into the hull-square rectangle on its bottom edge
    plus two side slivers, never a tilted rectangle."""
    r = process_mesh_to_panels(model("MTLB_blender.obj", "MTLB.obj"), ProcessingOptions(
        verbose=False, area_threshold=0.05, rect_mode="auto", orient_up="+y", orient_forward="-z"))
    gl_n = np.array([0, -0.169, 0.986])
    glacis = [p for p in r.panels if p.kind == "square" and np.dot(p.basis[:, 1], gl_n) > 0.999]
    assert len(glacis) == 1
    g = glacis[0]
    assert abs(g.dims[0] * g.dims[1] - 1.69) < 0.02
    # one side runs straight across the hull (world X)
    assert max(abs(g.basis[0, 0]), abs(g.basis[0, 2])) > 0.9999
    slivers = [p for p in r.panels if "sliver" in p.tags and p.meta.get("region") == g.meta.get("region")]
    assert len(slivers) == 2
    # nothing anywhere comes out tilted relative to the hull axes
    for p in r.panels:
        if p.kind != "square":
            continue
        x, n = p.basis[:, 0], p.basis[:, 1]
        best = 90.0
        for ax in np.eye(3):
            a = ax - np.dot(ax, n) * n
            if np.linalg.norm(a) < 1e-6:
                continue
            a /= np.linalg.norm(a)
            ang = np.degrees(np.arccos(min(1.0, abs(np.dot(a, x)))))
            best = min(best, ang, 90 - ang)
        assert best < 1.0


def test_obj_seams_are_welded():
    from core.importer import load_mesh
    m = load_mesh(model("MTLB_blender.obj", "MTLB.obj")).mesh
    assert len(m.vertices) == 52
