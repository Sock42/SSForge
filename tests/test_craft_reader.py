"""Craft decompiler: exact inverse of the writer."""
from conftest import model
from pathlib import Path
import numpy as np
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.craft_writer import write_craft
from core.craft_reader import read_plates, to_blender, craft_to_obj, parse_craft


def _roundtrip(model, mode, tmp_path):
    r = process_mesh_to_panels(model, ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode=mode))
    craft = tmp_path / "rt.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
    plates, skipped = read_plates(craft.read_text())
    assert len(plates) == len(r.panels)
    assert skipped and skipped[0].startswith("BD.PanelArmor_")  # the root cube
    centroid = np.mean([p.center for p in r.panels], axis=0)
    worst = 0.0
    for pl, p in zip(plates, r.panels):
        rebuilt = to_blender(pl.outline("outer")) - np.array([0, 15, 0])
        for v in np.asarray(p.vertices) - centroid:
            worst = max(worst, float(np.min(np.linalg.norm(rebuilt - v, axis=1))))
        assert abs(1 - np.dot(to_blender(pl.axes[:, 1]), p.basis[:, 1])) < 1e-9
    return worst


def test_roundtrip_triangles_and_squares(tmp_path):
    assert _roundtrip(model("MTLB.stl"), "auto", tmp_path) < 1e-4
    assert _roundtrip(model("hatsub2.stl"), "pairs", tmp_path) < 1e-4


def test_per_plate_thickness_survives(tmp_path):
    from core.edits import EditSet, Edit, plate_key
    opts = ProcessingOptions(verbose=False, area_threshold=0.05)
    base = process_mesh_to_panels(model("MTLB.stl"), opts)
    k = list(plate_key(base.panels[3]))
    r = process_mesh_to_panels(model("MTLB.stl"), opts, EditSet([Edit("set_thickness", {"key": k, "mm": 80})]))
    craft = tmp_path / "t.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
    plates, _ = read_plates(craft.read_text())
    assert sorted(set(p.thickness_mm for p in plates)) == [25.0, 80.0]


def test_obj_output_reloads(tmp_path):
    import trimesh
    r = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="auto"))
    craft = tmp_path / "o.craft"
    write_craft(r.panels, craft, mapping_config_path="tools/panel_frame.json")
    c = craft_to_obj(craft, tmp_path / "o.obj")
    assert c["plates"] == len(r.panels)
    m = trimesh.load(str(tmp_path / "o.obj"), force="mesh")
    assert len(m.faces) == c["triangles"] + 2 * c["squares"]
    s = craft_to_obj(craft, tmp_path / "s.obj", solid=True)
    ms = trimesh.load(str(tmp_path / "s.obj"), force="mesh")
    assert ms.volume > 0


def test_parser_handles_nesting():
    root = parse_craft("PART\n{\n\tpart = BD.PanelArmor_1\n\tMODULE\n\t{\n\t\tname = X\n\t\tA = 1\n\t}\n}\n")
    part = root.find_all("PART")[0]
    assert part.get("part") == "BD.PanelArmor_1" and part.module("X").get("A") == "1"


def test_hand_built_craft_right_triangles_and_centred_squares():
    """A hand-built battleship from a BD build where BD.PanelArmor is centred
    on its pivot: the reader must detect that (not the 1 m convention the
    writer uses) and handle BD.PanelArmorTri."""
    from core.craft_reader import read_plates_info
    text = Path(model("jeanbart_armour.craft", "_JeanBart.craft", "JeanBart.craft")).read_text(encoding="utf-8")
    plates, skipped, info = read_plates_info(text)
    kinds = {k: sum(p.kind == k for p in plates) for k in ("triangle", "right", "square")}
    assert kinds == {"triangle": 6, "right": 70, "square": 121}
    assert info["square_centre_m"] == 0.0
    assert info["square_fit"][0.0] > 3 * info["square_fit"][1.0]
    # right-triangle corners land on neighbours: the convention is right
    ref = np.vstack([p.outline("mid") for p in plates if p.kind != "right"])
    hits = sum(np.min(np.linalg.norm(ref - c, axis=1)) < 0.02 for p in plates if p.kind == "right" for c in p.outline("mid"))
    assert hits > 150


def test_import_keeps_per_plate_thickness(tmp_path):
    """The editor's Import .craft flow: craft -> decompiled OBJ -> convert again.
    Each plate's own ArmorThickness has to survive the whole cycle."""
    import re
    from collections import Counter
    import synth
    from core.edits import Edit, EditSet, plate_key
    src = synth.export(synth.tank(), tmp_path / "tank.stl")
    opts = ProcessingOptions(verbose=False, area_threshold=0.0, rect_mode="pairs")
    base = process_mesh_to_panels(src, opts)
    edits = EditSet([
        Edit("set_thickness", {"key": list(plate_key(base.panels[2])), "mm": 80}),
        Edit("set_thickness", {"key": list(plate_key(base.panels[7])), "mm": 150}),
    ])
    r1 = process_mesh_to_panels(src, opts, edits)
    c1 = tmp_path / "mixed.craft"
    write_craft(r1.panels, c1, mapping_config_path="tools/panel_frame.json")
    obj = tmp_path / "mixed.obj"
    craft_to_obj(c1, obj)
    r2 = process_mesh_to_panels(str(obj), ProcessingOptions(verbose=False, area_threshold=0.0,
                                                            trim_sharp=False, rect_mode="pairs"))
    assert r2.stats["imported_thickness"] == len(r2.panels)
    c2 = tmp_path / "rt.craft"
    write_craft(r2.panels, c2, mapping_config_path="tools/panel_frame.json")
    t1 = Counter(re.findall(r"ArmorThickness = (\S+)", c1.read_text()))
    t2 = Counter(re.findall(r"ArmorThickness = (\S+)", c2.read_text()))
    assert t1 == t2 and {"80", "150"} <= set(t1)
