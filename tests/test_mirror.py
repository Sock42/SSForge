from conftest import model
import numpy as np
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.edits import EditSet, Edit, plate_key
from core.mirror import detect_mirror_plane
from core.importer import load_mesh


def test_detects_centreline_on_half_hull():
    for f in (model("hatsub2.stl"), model("hatsuf2.stl")):
        mp = detect_mirror_plane(load_mesh(f).mesh)
        assert mp is not None and mp.name == "y" and abs(mp.value) < 0.03


def test_mirror_doubles_and_welds():
    half = process_mesh_to_panels(model("hatsuf2.stl"), ProcessingOptions(verbose=False, area_threshold=0.05))
    full = process_mesh_to_panels(model("hatsuf2.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, mirror="auto"))
    # roughly doubled (seam dissolve may merge a few across the centreline)
    assert 1.8 * len(half.panels) <= len(full.panels) <= 2 * len(half.panels)
    ys = np.array([p.center[1] for p in full.panels])
    assert abs((ys > 0).sum() - (ys < 0).sum()) <= 2  # panels centred on the plane count for neither
    # seam welded: no open edges left along the centreline
    e = full.mesh.edges_sorted
    uniq, counts = np.unique(e, axis=0, return_counts=True)
    open_edges = uniq[counts == 1]
    V = full.mesh.vertices
    on_seam = [(abs(V[a][1]) < 0.02 and abs(V[b][1]) < 0.02) for a, b in open_edges]
    assert sum(on_seam) == 0


def test_edits_reflect():
    opts = ProcessingOptions(verbose=False, area_threshold=0.05, mirror="auto")
    half = process_mesh_to_panels(model("hatsuf2.stl"), ProcessingOptions(verbose=False, area_threshold=0.05))
    full = process_mesh_to_panels(model("hatsuf2.stl"), opts)
    # pick a plate well away from the centreline so it and its twin both exist
    cand = max(half.panels, key=lambda p: p.center[1])
    k = list(plate_key(cand))
    r = process_mesh_to_panels(model("hatsuf2.stl"), opts, EditSet([Edit("delete_plate", {"key": k})]))
    assert len(full.panels) - len(r.panels) == 2


def test_slice_and_mirror_full_model():
    r = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, mirror="x", mirror_keep="+"))
    mid = r.mirror_plane.value
    xs = np.array([p.center[0] for p in r.panels])
    # balanced, allowing for triangles that straddle the dissolved seam
    assert abs((xs > mid + 1e-6).sum() - (xs < mid - 1e-6).sum()) <= 3
    # the mesh itself is exactly symmetric
    V = np.asarray(r.mesh.vertices); Vm = V.copy(); Vm[:, 0] = 2 * mid - Vm[:, 0]
    dv = np.array([np.min(np.linalg.norm(V - v, axis=1)) for v in Vm])
    assert dv.max() < 1e-6


def test_seam_dissolved_on_flat_regions():
    a = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, mirror="x", mirror_keep="+", mirror_dissolve=False))
    b = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, mirror="x", mirror_keep="+"))
    mid = b.mirror_plane.value

    def seam_faces(res):
        V = np.asarray(res.mesh.vertices); F = np.asarray(res.mesh.faces)
        return sum(1 for f in F if sum(abs(V[v][0] - mid) < 1e-4 for v in f) >= 2)
    assert seam_faces(b) < seam_faces(a) / 2
    assert len(b.panels) < len(a.panels)
