"""Railings / slat armour from loose OBJ edges."""
import numpy as np

from core.craft_reader import parse_craft, read_plates_info, to_blender
from core.craft_writer import write_craft
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.railing import parse_obj_rail_segments

BOX_FACES = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]


def _box_obj(path, origin=(0, 0, 0), size=(4, 2, 1), extra_verts=(), lines=(), up_y=False):
    """A box hull plus loose edges. Extra vertices are numbered from 9.
    up_y writes the file Y-up (Blender's default export) instead of Z-up."""
    o = np.asarray(origin, float)
    sx, sy, sz = size
    V = [o + d for d in [(0, 0, 0), (sx, 0, 0), (sx, sy, 0), (0, sy, 0),
                         (0, 0, sz), (sx, 0, sz), (sx, sy, sz), (0, sy, sz)]]
    V += [o + np.asarray(v, float) for v in extra_verts]
    out = []
    for v in V:
        x, y, z = v
        out.append(f"v {x} {z} {-y}" if up_y else f"v {x} {y} {z}")
    out += ["f " + " ".join(map(str, f)) for f in BOX_FACES]
    out += ["l " + " ".join(map(str, l)) for l in lines]
    path.write_text("\n".join(out) + "\n")
    return str(path)


def _opts(**kw):
    base = dict(verbose=False, area_threshold=0.01, trim_sharp=False, rails=True)
    base.update(kw)
    return ProcessingOptions(**base)


def _rails(r):
    return [p for p in r.panels if "rail" in p.tags]


def test_parse_polylines_and_duplicates(tmp_path):
    f = tmp_path / "l.obj"
    f.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nl 1 2 3 4 1\nl 2 1\nl -1 -2\nv 2 2 0\nl -1 -5\n")
    segs = parse_obj_rail_segments(f)
    # ring of 4 (2-1 and the relative 4-3 are duplicates), plus 5-1 by relative index
    assert len(segs) == 5
    assert np.allclose(segs[-1][0], [2, 2, 0]) and np.allclose(segs[-1][1], [0, 0, 0])
    assert parse_obj_rail_segments(tmp_path / "x.stl") == []


def test_plate_count_and_size(tmp_path):
    # 12 m ring at deck height + 0.4, two 3 m standoff rails
    obj = _box_obj(tmp_path / "b.obj",
                   extra_verts=[(0, 0, 1.4), (4, 0, 1.4), (4, 2, 1.4), (0, 2, 1.4),
                                (0.5, -0.3, 0.3), (3.5, -0.3, 0.3), (0.5, -0.3, 0.7), (3.5, -0.3, 0.7)],
                   lines=[(9, 10, 11, 12, 9), (13, 14), (15, 16)])
    r = process_mesh_to_panels(obj, _opts(rail_plate_length_m=0.5, rail_gap_fraction=0.5,
                                          rail_width_m=0.2, rail_anchor="center"))
    rails = _rails(r)
    assert len(rails) == 24 + 12
    for p in rails:
        assert np.allclose(p.dims, (0.25, 0.2, 0.2))
    assert r.stats["rail_panels"] == 36 and r.stats["loose_edges"] == 6


def test_rails_off_counts_loose_edges(tmp_path):
    obj = _box_obj(tmp_path / "b.obj", extra_verts=[(0, 0, 2), (4, 0, 2)], lines=[(9, 10)])
    r = process_mesh_to_panels(obj, _opts(rails=False))
    assert not _rails(r) and r.stats["loose_edges"] == 1


def test_plate_length_runs_along_the_rail_in_the_craft(tmp_path):
    """Decompile the written craft: each rail plate must lie along its drawn
    edge (not turned 90 deg in its plane), for a rail that climbs diagonally."""
    obj = tmp_path / "r.obj"
    obj.write_text("v 0 0 1\nv 4 0 1\nv 4 4 1\nv 0 4 1\nv 7 7 3\nf 1 2 3 4\nl 3 5\n")
    for roll in (0, 90, 30):
        r = process_mesh_to_panels(str(obj), _opts(rail_plate_length_m=10.0, rail_width_m=0.5,
                                                   rail_roll_deg=roll, rail_anchor="center"))
        rail = _rails(r)
        assert len(rail) == 1
        craft = tmp_path / f"r{roll}.craft"
        write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
        plates, _, _ = read_plates_info(craft.read_text())
        sq = [p for p in plates if p.kind == "square" and abs(p.width - 0.5) < 1e-6]
        assert len(sq) == 1
        src = np.asarray(rail[0].vertices)
        out = to_blender(sq[0].outline("outer"))
        out = out - out.mean(axis=0) + src.mean(axis=0)
        assert max(float(np.min(np.linalg.norm(out - v, axis=1))) for v in src) < 1e-4


def test_rails_follow_the_model_offset_and_orientation(tmp_path):
    """The pipeline moves a model's minimum corner to the origin and rotates
    Y-up files; rail lines have to land on the same hull edge regardless."""
    for up_y in (False, True):
        obj = _box_obj(tmp_path / f"o{up_y}.obj", origin=(10, 5, -3), lines=[(8, 7)], up_y=up_y)
        kw = dict(orient_up="+y", orient_forward="-z") if up_y else {}
        r = process_mesh_to_panels(obj, _opts(rail_plate_length_m=1.0, rail_anchor="center", **kw))
        rails = _rails(r)
        assert len(rails) == 4
        # top edge at y = 2, z = 1 of the box, after the shift to the origin
        expected = [np.array([0.5 + i, 2.0, 1.0]) for i in range(4)]
        for p in rails:
            assert min(np.linalg.norm(np.asarray(p.center) - e) for e in expected) < 1e-9


def test_inside_anchor_keeps_rails_within_the_model(tmp_path):
    """Three rails along a cube's corner edges: with the default anchor no
    plate, thickness included, may stick out past the cube's skin."""
    obj = tmp_path / "corner.obj"
    obj.write_text("v 1 1 -1\nv 1 -1 -1\nv 1 1 1\nv 1 -1 1\nv -1 1 -1\nv -1 -1 -1\nv -1 1 1\nv -1 -1 1\n"
                   "f 1 5 7 3\nf 8 7 5 6\nf 6 5 1 2\nl 3 4\nl 8 4\nl 4 2\n")
    r = process_mesh_to_panels(str(obj), _opts(area_threshold=0.05))
    craft = tmp_path / "corner.craft"
    write_craft(r.panels, craft, armor_thickness_mm=25.0, mapping_config_path="tools/panel_frame.json")
    plates, skipped, _ = read_plates_info(craft.read_text())
    hull = np.vstack([to_blender(np.vstack(p.box())) for p in plates if p.kind != "square"])
    rails = np.vstack([to_blender(np.vstack(p.box())) for p in plates if p.kind == "square"])
    lo, hi = hull.min(axis=0), hull.max(axis=0)
    assert len(rails) == 12 * 8
    assert np.maximum(rails - hi, lo - rails).max() < 1e-4


def test_rail_thickness_defaults_to_hull_and_can_differ(tmp_path):
    obj = _box_obj(tmp_path / "b.obj", extra_verts=[(0, 0, 2), (4, 0, 2)], lines=[(9, 10)])
    r = process_mesh_to_panels(obj, _opts(plate_thickness_m=0.04))
    assert {p.meta["thickness_mm"] for p in _rails(r)} == {40.0}
    r = process_mesh_to_panels(obj, _opts(plate_thickness_m=0.04, rail_thickness_mm=10.0))
    assert {p.meta["thickness_mm"] for p in _rails(r)} == {10.0}


def test_mirrored_rails_are_linked_pairs(tmp_path):
    # Half a box cut at x = 0 with a rail on its +x side
    obj = tmp_path / "half.obj"
    obj.write_text("v 0 0 0\nv 2 0 0\nv 2 4 0\nv 0 4 0\nv 0 0 1\nv 2 0 1\nv 2 4 1\nv 0 4 1\nv 2 0 1.5\nv 2 4 1.5\n"
                   "f 1 2 3 4\nf 5 8 7 6\nf 1 5 6 2\nf 2 6 7 3\nf 3 7 8 4\nl 9 10\n")
    r = process_mesh_to_panels(str(obj), _opts(mirror="x", mirror_at=0.0, rail_plate_length_m=1.0))
    assert len(_rails(r)) == 8
    craft = tmp_path / "m.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json", mirror_plane=r.mirror_plane)
    parts = parse_craft(craft.read_text()).find_all("PART")
    names = {p.get("part"): p for p in parts}
    rail_names = [p.get("part") for p, panel in zip(parts[1:], r.panels) if "rail" in panel.tags]
    for n in rail_names:
        twin = names[n].get("sym")
        assert twin in rail_names and names[twin].get("sym") == n
