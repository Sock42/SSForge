"""The same behaviours the real-model tests check, on the synthetic tank from
tests/synth.py, so the suite needs no third-party models."""

from pathlib import Path

import numpy as np

import synth
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.edits import EditSet, Edit, plate_key
from core.craft_writer import write_craft
from core.craft_reader import read_plates, read_plates_info, to_blender
from core.importer import load_mesh
from core.mirror import detect_mirror_plane

GLACIS_N = np.array([0.0, -0.447, 0.894])  # outward normal of the glacis


def _tank(tmp_path, name="tank.stl"):
    return synth.export(synth.tank(), tmp_path / name)


def _opts(**kw):
    kw.setdefault("verbose", False)
    kw.setdefault("area_threshold", 0.05)
    return ProcessingOptions(**kw)


def _off_axis_deg(p):
    """Smallest angle between the panel's sides and a world axis in its plane."""
    x, n = p.basis[:, 0], p.basis[:, 1]
    best = 90.0
    for ax in np.eye(3):
        a = ax - np.dot(ax, n) * n
        if np.linalg.norm(a) < 1e-6:
            continue
        a /= np.linalg.norm(a)
        ang = np.degrees(np.arccos(min(1.0, abs(np.dot(a, x)))))
        best = min(best, ang, 90 - ang)
    return best


def _glacis(r):
    sq = [p for p in r.panels if p.kind == "square" and np.dot(p.basis[:, 1], GLACIS_N) > 0.999]
    assert len(sq) == 1, "the glacis should be one rectangle"
    sl = [p for p in r.panels if "sliver" in p.tags and p.meta.get("region") == sq[0].meta.get("region")]
    return sq[0], sl


# --------------------------------------------------------------------------- #
# Rectangles
# --------------------------------------------------------------------------- #


def test_glacis_one_hull_square_rectangle_plus_two_slivers(tmp_path):
    r = process_mesh_to_panels(_tank(tmp_path), _opts(rect_mode="auto"))
    g, slivers = _glacis(r)
    assert len(slivers) == 2
    # one side runs straight across the hull
    assert max(abs(g.basis[0, 0]), abs(g.basis[0, 2])) > 0.9999
    assert all(_off_axis_deg(p) < 1.0 for p in r.panels if p.kind == "square")


def test_blender_seamed_y_up_obj_matches_the_stl(tmp_path):
    """Seams split per flat group and Y up, like Blender's OBJ export: the
    vertices must weld and the result must match the plain STL."""
    obj = synth.write_obj_with_seams(synth.tank(), tmp_path / "tank.obj", up_y=True)
    assert len(load_mesh(str(obj)).mesh.vertices) == len(synth.tank().vertices)
    a = process_mesh_to_panels(_tank(tmp_path), _opts(rect_mode="auto"))
    b = process_mesh_to_panels(str(obj), _opts(rect_mode="auto", orient_up="+y", orient_forward="-z"))
    assert len(a.panels) == len(b.panels)
    assert a.stats["sharp_creases"] == b.stats["sharp_creases"] > 0
    ga, _ = _glacis(a)
    gb, _ = _glacis(b)
    assert abs(ga.dims[0] * ga.dims[1] - gb.dims[0] * gb.dims[1]) < 1e-6


def test_auto_never_worse_than_pairs(tmp_path):
    p = _tank(tmp_path)
    pairs = process_mesh_to_panels(p, _opts(rect_mode="pairs"))
    auto = process_mesh_to_panels(p, _opts(rect_mode="auto"))
    assert len(auto.panels) <= len(pairs.panels) + 2  # +2: allowance for a clean square


# --------------------------------------------------------------------------- #
# User panels and merges
# --------------------------------------------------------------------------- #

# Bottom-left, bottom-right, top-right, top-left of the bent rear plate, in
# the frame the importer uses (bounds re-zeroed to the origin).
REAR = (np.array([[-0.75, 5.0, 0.4], [0.75, 5.0, 0.4], [1.0, 5.0, 0.9], [-1.0, 5.0, 0.9]])
        - synth.tank().bounds[0]).tolist()


def test_panel_across_the_bent_rear_plate(tmp_path):
    p = _tank(tmp_path)
    base = process_mesh_to_panels(p, _opts())
    r = process_mesh_to_panels(p, _opts(), EditSet([Edit("quad_panel", {"points": REAR})]))
    q = [x for x in r.panels if "quad" in x.tags]
    assert len(q) == 1 and q[0].kind == "square"
    # it spans both halves: no original rear triangle is left, only slivers
    rear_left = [x for x in r.panels if x.basis[1, 1] > 0.9 and not ({"quad", "sliver"} & set(x.tags))]
    assert rear_left == []
    assert len(r.panels) <= len(base.panels)


def test_merge_the_two_rear_halves(tmp_path):
    p = _tank(tmp_path)
    opts = _opts(rect_mode="auto")
    base = process_mesh_to_panels(p, opts)
    rear = [x for x in base.panels if x.kind == "square" and x.basis[1, 1] > 0.9]
    assert len(rear) == 2
    r = process_mesh_to_panels(p, opts, EditSet([Edit("merge_panels", {"keys": [list(plate_key(x)) for x in rear]})]))
    assert len([x for x in r.panels if "merged" in x.tags]) == 1
    assert len(r.panels) == len(base.panels) - 1


# --------------------------------------------------------------------------- #
# Mirroring
# --------------------------------------------------------------------------- #


def test_half_model_mirrors_into_the_full_tank(tmp_path):
    half = synth.export(synth.half_tank(), tmp_path / "half.stl")
    m = load_mesh(half).mesh
    mp = detect_mirror_plane(m)
    # the open centreline is the cut: the max-x face of the (re-zeroed) half
    assert mp.name == "x" and abs(mp.value - m.bounds[1][0]) < 1e-6
    r = process_mesh_to_panels(half, _opts(mirror="auto"))
    full = process_mesh_to_panels(_tank(tmp_path), _opts())
    assert abs(r.mesh.area - full.mesh.area) < 1e-6
    # welded: no open edge along the centreline
    e = r.mesh.edges_sorted
    uniq, counts = np.unique(e, axis=0, return_counts=True)
    V = r.mesh.vertices
    c = r.mirror_plane.value
    assert not any(abs(V[a][0] - c) < 1e-6 and abs(V[b][0] - c) < 1e-6 for a, b in uniq[counts == 1])


def test_edits_on_one_side_apply_to_both(tmp_path):
    half = synth.export(synth.half_tank(), tmp_path / "half.stl")
    opts = _opts(mirror="auto")
    full = process_mesh_to_panels(half, opts)
    left = min(full.panels, key=lambda p: p.center[0])
    r = process_mesh_to_panels(half, opts, EditSet([Edit("delete_plate", {"key": list(plate_key(left))})]))
    assert len(full.panels) - len(r.panels) == 2


def test_slice_and_mirror_is_symmetric_and_seamless(tmp_path):
    p = _tank(tmp_path)
    # plane defaults to the middle of the model when slicing
    a = process_mesh_to_panels(p, _opts(mirror="x", mirror_keep="-", mirror_dissolve=False))
    b = process_mesh_to_panels(p, _opts(mirror="x", mirror_keep="-"))
    c = b.mirror_plane.value
    V = np.asarray(b.mesh.vertices)
    Vm = V.copy()
    Vm[:, 0] = 2 * c - Vm[:, 0]
    assert max(np.min(np.linalg.norm(V - v, axis=1)) for v in Vm) < 1e-6

    def seam_faces(res):
        V = np.asarray(res.mesh.vertices)
        return sum(1 for f in res.mesh.faces if sum(abs(V[v][0] - c) < 1e-6 for v in f) >= 2)
    # the flat roof and belly must not keep a seam down the middle
    assert seam_faces(b) < seam_faces(a)


# --------------------------------------------------------------------------- #
# Craft reading
# --------------------------------------------------------------------------- #


def test_craft_round_trip_to_microns(tmp_path):
    r = process_mesh_to_panels(_tank(tmp_path), _opts(rect_mode="auto"))
    craft = tmp_path / "t.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
    plates, skipped = read_plates(craft.read_text())
    assert len(plates) == len(r.panels) and skipped
    centroid = np.mean([p.center for p in r.panels], axis=0)
    worst = max(
        np.min(np.linalg.norm((to_blender(pl.outline("outer")) - [0, 15, 0]) - v, axis=1))
        for pl, p in zip(plates, r.panels) for v in np.asarray(p.vertices) - centroid
    )
    assert worst < 1e-4


def test_per_plate_thickness_round_trips(tmp_path):
    p = _tank(tmp_path)
    base = process_mesh_to_panels(p, _opts())
    k = list(plate_key(base.panels[0]))
    r = process_mesh_to_panels(p, _opts(), EditSet([Edit("set_thickness", {"key": k, "mm": 80})]))
    craft = tmp_path / "t.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
    plates, _ = read_plates(craft.read_text())
    assert sorted(set(x.thickness_mm for x in plates)) == [25.0, 80.0]


def test_hand_built_style_craft_right_triangles_and_centred_squares():
    plates, _, info = read_plates_info(synth.centred_square_craft())
    assert {k: sum(p.kind == k for p in plates) for k in ("square", "right")} == {"square": 9, "right": 3}
    assert info["square_centre_m"] == 0.0
    assert info["square_fit"][0.0] > info["square_fit"][1.0]
    # every right triangle shares at least one corner with a square
    sq = np.vstack([p.outline("mid") for p in plates if p.kind == "square"])
    for p in plates:
        if p.kind == "right":
            assert min(np.min(np.linalg.norm(sq - c, axis=1)) for c in p.outline("mid")) < 1e-6
