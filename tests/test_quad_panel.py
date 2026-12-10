"""Four-vertex (and three-vertex) user panels."""
from conftest import model
import numpy as np

from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.edits import EditSet, Edit

CORNERS = [[0.42, 6.1, 0.61], [2.35, 6.1, 0.61], [2.18, 6.12, 1.16], [0.6, 6.12, 1.16]]
OPTS = ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="off")


def test_rectangle_across_bent_rear_plate():
    base = process_mesh_to_panels(model("MTLB.stl"), OPTS)
    r = process_mesh_to_panels(model("MTLB.stl"), OPTS, EditSet([Edit("quad_panel", {"points": CORNERS})]))
    q = [p for p in r.panels if "quad" in p.tags]
    assert len(q) == 1 and q[0].kind == "square"
    assert np.allclose(sorted(q[0].dims[:2]), [0.55, 1.59], atol=0.02)  # inscribed rectangle of the trapezoid
    sl = [p for p in r.panels if "sliver" in p.tags and p.meta.get("region") == q[0].meta.get("region")]
    assert len(sl) == 2  # the two slanted side wedges only
    assert len(r.panels) == len(base.panels) - 1  # 4 triangles -> 1 square + 2 slivers


def test_exact_keeps_corners():
    r = process_mesh_to_panels(model("MTLB.stl"), OPTS, EditSet([Edit("quad_panel", {"points": CORNERS, "exact": True})]))
    q = [p for p in r.panels if "quad" in p.tags][0]
    assert max(q.dims[:2]) > 1.7  # the fitted rectangle averages the slanted sides


def test_takes_precedence_over_auto():
    r = process_mesh_to_panels(model("MTLB.stl"), ProcessingOptions(verbose=False, area_threshold=0.05, rect_mode="auto"),
                               EditSet([Edit("quad_panel", {"points": CORNERS})]))
    quads = [p for p in r.panels if "quad" in p.tags]
    auto_rear = [p for p in r.panels if "rect" in p.tags and p.basis[1, 1] > 0.9 and p.center[1] > 5.5 and p.center[2] > 0.6]
    assert len(quads) == 1 and not auto_rear


def test_triangle_from_three_points():
    r = process_mesh_to_panels(model("MTLB.stl"), OPTS, EditSet([Edit("quad_panel", {"points": CORNERS[:3]})]))
    q = [p for p in r.panels if "quad" in p.tags]
    assert len(q) == 1 and q[0].kind != "square"


def test_too_bent_is_refused():
    pts = [[0.42, 6.1, 0.61], [2.35, 6.1, 0.61], [2.18, 6.12, 1.16], [0.6, 6.5, 1.16]]  # one corner 40 cm out of plane
    r = process_mesh_to_panels(model("MTLB.stl"), OPTS, EditSet([Edit("quad_panel", {"points": pts})]))
    assert not [p for p in r.panels if "quad" in p.tags]
