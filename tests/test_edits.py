"""Editor edits replay correctly through the pipeline."""
from conftest import model
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).parent))
from _lipmesh import lip_prism  # noqa: E402
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions  # noqa: E402
from core.edits import EditSet, Edit, plate_key  # noqa: E402
from core.importer import load_mesh  # noqa: E402

OPTS = ProcessingOptions(verbose=False, area_threshold=0.01, plate_thickness_m=0.025)


def test_crease_overrides(tmp_path):
    p = lip_prism(str(tmp_path / "lip.stl"))
    base = process_mesh_to_panels(p, OPTS)
    cr = base.creases[0]
    flipped = process_mesh_to_panels(p, OPTS, EditSet([Edit("flip_cap", {"mid": list(cr.mid)})]))
    assert flipped.creases[0].flipped
    assert np.allclose(flipped.creases[0].cap_normal, cr.tuck_normal)
    skipped = process_mesh_to_panels(p, OPTS, EditSet([Edit("no_trim", {"mid": list(cr.mid)})]))
    assert skipped.creases[0].skipped and skipped.stats["sharp_creases"] == 0
    assert len(skipped.panels) == 20  # nothing clipped, so no extra panels


def test_delete_and_move(tmp_path):
    p = lip_prism(str(tmp_path / "lip.stl"))
    base = process_mesh_to_panels(p, OPTS)
    r = process_mesh_to_panels(p, OPTS, EditSet([Edit("delete_plate", {"key": list(plate_key(base.panels[0]))})]))
    assert len(r.panels) == len(base.panels) - 1
    v0 = base.mesh.vertices[0].tolist()
    v1 = (np.array(v0) + [0.05, 0, 0]).tolist()
    r = process_mesh_to_panels(p, OPTS, EditSet([Edit("move_vertex", {"from": v0, "to": v1})]))
    assert np.min(np.linalg.norm(r.mesh.vertices - np.array(v1), axis=1)) < 1e-9
    # an edit that no longer matches is skipped, not fatal
    r = process_mesh_to_panels(p, OPTS, EditSet([Edit("move_vertex", {"from": [99, 99, 99], "to": v1})]))
    assert len(r.panels) == len(base.panels)


def test_fill_hole(tmp_path):
    p = lip_prism(str(tmp_path / "lip.stl"))
    m = trimesh.load_mesh(p)
    pts = m.vertices[m.faces[3]].tolist()
    holed = tmp_path / "hole.stl"
    trimesh.Trimesh(m.vertices, np.delete(m.faces, 3, axis=0), process=False).export(holed)
    r0 = process_mesh_to_panels(str(holed), OPTS)
    r1 = process_mesh_to_panels(str(holed), OPTS, EditSet([Edit("fill", {"points": pts})]))
    assert len(r1.panels) == len(r0.panels) + 1


def test_force_merge_near_rectangle(tmp_path):
    V = np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0.03, 1.02, 0]], float)
    F = np.array([[0, 1, 2], [0, 2, 3]])
    p = tmp_path / "quad.stl"
    trimesh.Trimesh(V, F, process=False).export(p)
    m = load_mesh(str(p)).mesh
    c = m.triangles_center
    e = Edit("force_merge", {"faces": [c[0].tolist(), c[1].tolist()]})
    r = process_mesh_to_panels(str(p), ProcessingOptions(verbose=False, area_threshold=0.01), EditSet([e]))
    sq = [q for q in r.panels if q.kind == "square"]
    assert len(sq) == 1 and "forced" in sq[0].tags
    assert np.allclose(sorted(sq[0].dims[:2]), [1.01, 1.985], atol=0.01)


def test_editset_roundtrip(tmp_path):
    model = tmp_path / "x.stl"
    model.write_text("")
    es = EditSet([Edit("delete_plate", {"key": [1, 2, 3]})])
    es.save(model)
    back = EditSet.load(model)
    assert back.to_json() == es.to_json()
    assert EditSet.path_for(model).name == "x.edits.json"


def test_merge_verts(tmp_path):
    p = lip_prism(str(tmp_path / "lip.stl"))
    base = process_mesh_to_panels(p, OPTS)
    V = base.mesh.vertices
    a, b = V[0].tolist(), V[1].tolist()
    for at, exp in (("first", np.array(a)), ("last", np.array(b)), ("center", (np.array(a) + np.array(b)) / 2)):
        r = process_mesh_to_panels(p, OPTS, EditSet([Edit("merge_verts", {"points": [a, b], "at": at})]))
        assert len(r.mesh.vertices) == len(V) - 1
        assert np.min(np.linalg.norm(r.mesh.vertices - exp, axis=1)) < 1e-9
        assert int((~r.mesh.nondegenerate_faces()).sum()) == 0


def test_merge_panels():
    opts = ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="auto")
    base = process_mesh_to_panels(model("MTLB.stl"), opts)
    rear = [p for p in base.panels if p.kind == "square" and p.basis[1, 1] > 0.9 and p.center[1] > 5.5]
    assert len(rear) == 2
    keys = [list(plate_key(p)) for p in rear]
    r = process_mesh_to_panels(model("MTLB.stl"), opts, EditSet([Edit("merge_panels", {"keys": keys})]))
    merged = [p for p in r.panels if "merged" in p.tags]
    assert len(merged) == 1 and merged[0].kind == "square"
    assert len(r.panels) == len(base.panels) - 1
    # covers both originals' extents in the first panel's frame
    a = rear[0]
    x, z = a.basis[:, 0], a.basis[:, 2]
    allv = np.vstack([p.vertices for p in rear])
    ext_x = np.ptp((allv - a.center) @ x)
    ext_z = np.ptp((allv - a.center) @ z)
    assert abs(merged[0].dims[1] - ext_x) < 1e-6 and abs(merged[0].dims[0] - ext_z) < 1e-6
