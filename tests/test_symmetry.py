"""Mirrored models: every plate with a twin across the plane is written as a
KSP mirror-symmetry pair (sym = <twin>, symMethod = Mirror)."""
import numpy as np

import synth
from core.craft_reader import parse_craft, read_plates_info, to_blender
from core.craft_writer import write_craft
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions


def _convert(tmp_path, mirror, **kw):
    stl = synth.export(synth.half_tank(), tmp_path / "half.stl")
    r = process_mesh_to_panels(stl, ProcessingOptions(verbose=False, area_threshold=0.0, mirror=mirror, **kw))
    out = tmp_path / "m.craft"
    write_craft(r.panels, out, mapping_config_path="tools/panel_frame.json", mirror_plane=r.mirror_plane)
    return r, out.read_text()


def test_twins_are_linked_both_ways(tmp_path):
    for rects in ("off", "auto"):
        r, text = _convert(tmp_path, "auto", rect_mode=rects)
        assert r.mirror_plane is not None
        parts = parse_craft(text).find_all("PART")
        sym = {p.get("part"): p.get("sym") for p in parts if p.get("sym")}
        assert sym and all(sym[b] == a for a, b in sym.items())
        # A plate is linked exactly when some other plate is its reflection.
        # (Plates spanning the centreline are their own mirror image, and a
        # region re-triangulated across the seam needn't come out symmetric.)
        ax, val = r.mirror_plane.axis, r.mirror_plane.value
        names = [q.get("part") for q in parts[1:]]
        for i, (part, panel) in enumerate(zip(parts[1:], r.panels)):
            refl = np.asarray(panel.vertices, float).copy()
            refl[:, ax] = 2 * val - refl[:, ax]
            twins = [names[j] for j, q in enumerate(r.panels) if j != i and len(q.vertices) == len(refl)
                     and max(np.min(np.linalg.norm(np.asarray(q.vertices) - x, axis=1)) for x in refl) < 1e-6]
            if twins:
                assert part.get("sym") in twins
            else:
                assert part.get("sym") is None
        assert all(p.get("symMethod") == "Mirror" for p in parts)
        # sym sits after modSize and before the attach lines, like the SPH writes it
        block = text.split(f"part = {next(iter(sym))}", 1)[1].split("\n}", 1)[0]
        keys = [l.strip().split(" =")[0] for l in block.splitlines() if " = " in l and l.startswith("\t") and not l.startswith("\t\t")]
        assert keys.index("modSize") < keys.index("sym") < keys.index("srfN")


def test_twins_are_mirror_images(tmp_path):
    r, text = _convert(tmp_path, "auto", rect_mode="auto")
    sym = {p.get("part"): p.get("sym") for p in parse_craft(text).find_all("PART") if p.get("sym")}
    plates, _, _ = read_plates_info(text)
    by = {p.name: p for p in plates}
    ax = r.mirror_plane.axis
    planes = []
    for a, b in sym.items():
        A, B = to_blender(by[a].outline("outer")), to_blender(by[b].outline("outer"))
        c = (A[:, ax].mean() + B[:, ax].mean()) / 2
        A[:, ax] = 2 * c - A[:, ax]
        assert max(np.min(np.linalg.norm(B - v, axis=1)) for v in A) < 1e-4
        na, nb = to_blender(by[a].axes[:, 1]), to_blender(by[b].axes[:, 1])
        na[ax] *= -1
        assert np.dot(na, nb) > 0.9999
        planes.append(c)
    assert np.ptp(planes) < 1e-4  # one plane for every pair


def test_unmirrored_craft_has_no_pairs(tmp_path):
    _, text = _convert(tmp_path, "off")
    assert "\tsym = " not in text
