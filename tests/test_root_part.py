"""The craft root is a small armour cube, not a stock strutCube truss."""
import re

import numpy as np
import trimesh

import synth
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.craft_writer import write_craft, ROOT_CUBE
from core.craft_reader import (
    SLOPFORGE_ROOT,
    SQUARE_CENTRE_DEFAULT_M,
    _quat_to_matrix,
    parse_craft,
    read_plates,
)


def _craft(tmp_path, rect_mode="auto"):
    stl = synth.export(synth.tank(), tmp_path / "tank.stl")
    r = process_mesh_to_panels(stl, ProcessingOptions(verbose=False, area_threshold=0.0, rect_mode=rect_mode))
    out = tmp_path / "tank.craft"
    write_craft(r.panels, out, mapping_config_path="tools/panel_frame.json")
    return r, out.read_text()


def _vec(s):
    return np.array([float(v) for v in s.split(",")])


def test_root_is_armour_cube(tmp_path):
    r, text = _craft(tmp_path)
    assert "strutCube" not in text and "cubestrut" not in text
    parts = parse_craft(text).find_all("PART")
    root = parts[0]
    assert root.get("part").startswith("BD.PanelArmor_")
    adj, hp = root.module("BDAdjustableArmor"), root.module("HitpointTracker")
    assert float(adj.get("Width")) == float(adj.get("Length")) == 0.25
    assert adj.get("scaleneTri") == "False"
    assert float(hp.get("ArmorThickness")) == float(hp.get("Armor")) == 250.0
    assert root.get("attm") == "0" and root.get("srfN") is None

    # Every panel hangs off the root, attached the way BD panels attach to
    # each other in a hand-built craft
    root_name = root.get("part")
    links = set(re.findall(r"\tlink = (\S+)", text.split("PART", 2)[1]))
    assert links == {p.get("part") for p in parts[1:]}
    assert len(parts) - 1 == len(r.panels)
    srf = re.findall(r"srfN = srfAttach,(\S+?),(\w+),", text)
    assert len(srf) == len(r.panels)
    assert all(name == root_name and token == "collider" for name, token in srf)


def _root_centre_mesh(r, text, scale=1.0):
    """The root cube's centre, mapped back into mesh coordinates."""
    root = parse_craft(text).find_all("PART")[0]
    pivot, q = _vec(root.get("pos")), _vec(root.get("rot"))
    c = pivot + _quat_to_matrix(*q) @ np.array([0.0, 0.0, SQUARE_CENTRE_DEFAULT_M])
    centroid = np.mean([p.center for p in r.panels], axis=0)
    # writer: KSP = (-(x-cx), 15 + (y-cy), z-cz) * scale  (tools/panel_frame.json)
    return np.array([-c[0], c[1] - 15.0, c[2]]) / scale + centroid


def _convert(tmp_path, mesh, name):
    stl = synth.export(mesh, tmp_path / f"{name}.stl")
    r = process_mesh_to_panels(stl, ProcessingOptions(verbose=False, area_threshold=0.0, rect_mode="off"))
    out = tmp_path / f"{name}.craft"
    write_craft(r.panels, out, mapping_config_path="tools/panel_frame.json")
    return r, out.read_text()


def test_root_cube_centred_in_simple_hull(tmp_path):
    # The cube's centre, not BD's pivot (1 m away), lands on the hull centre
    # (the pipeline moves a model's minimum corner to the origin)
    r, text = _convert(tmp_path, trimesh.creation.box(extents=[2, 6, 3]), "box")
    assert np.allclose(_root_centre_mesh(r, text), [1, 3, 1.5], atol=1e-5)


def test_root_cube_clears_internal_deck(tmp_path):
    # A 4 m box with an internal deck 5 cm above its centre: the craft centre
    # sits 5 cm under the deck, where a 0.25 m cube would poke through it.
    # The cube goes to the middle of the space below the deck instead.
    box = trimesh.creation.box(extents=[4, 4, 4])
    deck = trimesh.Trimesh(
        vertices=[[-1.9, -1.9, 0.05], [1.9, -1.9, 0.05], [1.9, 1.9, 0.05], [-1.9, 1.9, 0.05]],
        faces=[[0, 1, 2], [0, 2, 3]], process=False,
    )
    r, text = _convert(tmp_path, trimesh.util.concatenate([box, deck]), "decked")
    c = _root_centre_mesh(r, text)
    centroid = np.mean([p.center for p in r.panels], axis=0)
    # box spans 0..4 after the pipeline's shift, deck at z = 2.05
    assert centroid[2] < 2.05 and 2.05 - centroid[2] < 0.125
    assert np.allclose(c, [2, 2, 2.05 / 2], atol=1e-5)


def test_decompiler_skips_root_cube(tmp_path):
    r, text = _craft(tmp_path, rect_mode="pairs")
    plates, skipped = read_plates(text)
    assert len(plates) == len(r.panels)
    assert skipped == [parse_craft(text).find_all("PART")[0].get("part")]


def test_reader_and_writer_agree_on_root_signature():
    assert SLOPFORGE_ROOT == ROOT_CUBE
