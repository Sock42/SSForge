"""Flush-face offset: panels must be pushed inward by exactly half the plate
thickness, along their own outward normal, independent of --scale."""

from pathlib import Path
import re

import numpy as np
import trimesh

from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.craft_writer import write_craft


def _panels_from_craft(text: str):
    parts = re.findall(
        r"part = BD\.PanelArmorIsoTri_\d+.*?\n\tpos = ([^\r\n]+).*?\n\trot = ([^\r\n]+)",
        text,
        re.S,
    )
    pos = np.array([[float(v) for v in p.split(",")] for p, _ in parts])
    rot = np.array([[float(v) for v in r.split(",")] for _, r in parts])
    return pos, rot


def _local_y_world(q_xyzw: np.ndarray) -> np.ndarray:
    x, y, z, w = q_xyzw
    return np.array([2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)])


def _run(tmp_path: Path, thickness_mm: float, flush: bool, scale: float = 1.0) -> str:
    stl = tmp_path / "cube.stl"
    if not stl.exists():
        trimesh.creation.box(extents=[4, 4, 4]).export(stl)
    result = process_mesh_to_panels(
        str(stl), ProcessingOptions(verbose=False, area_threshold=0.01)
    )
    cfg = tmp_path / "frame.json"
    cfg.write_text(
        '{"dim_scale": {"scale_factor": %f}, "root_offset": [0.0, 15.0, 0.0]}' % scale
    )
    out = tmp_path / f"cube_{thickness_mm}_{flush}_{scale}.craft"
    write_craft(
        result.panels,
        out,
        armor_thickness_mm=thickness_mm,
        mapping_config_path=str(cfg),
        flush_outer_face=flush,
    )
    return out.read_text()


def test_flush_offset_is_half_thickness_inward(tmp_path):
    for thickness in (25.0, 50.0):
        for scale in (1.0, 3.0):
            legacy_pos, rot = _panels_from_craft(_run(tmp_path, thickness, False, scale))
            flush_pos, _ = _panels_from_craft(_run(tmp_path, thickness, True, scale))
            centre = legacy_pos.mean(axis=0)
            half_t = thickness / 2000.0
            for lp, fp, q in zip(legacy_pos, flush_pos, rot):
                n = _local_y_world(q)
                # Local +Y really is the outward normal in the KSP frame
                assert np.dot(n, lp - centre) > 0
                # Shift is exactly -t/2 along it, and unaffected by scale
                assert np.allclose(fp - lp, -half_t * n, atol=1e-6)


def test_armor_thickness_written_to_panels(tmp_path):
    text = _run(tmp_path, 40.0, True)
    panel_thicknesses = set(re.findall(r"ArmorThickness = (\S+)", text))
    # 250 is the root armour cube; every panel should carry the requested value
    assert panel_thicknesses == {"250", "40"}
