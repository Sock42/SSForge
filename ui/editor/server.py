"""SlopForge editor backend.

Run from the repo root:  python slopforge_editor.py
(or: python -m uvicorn ui.editor.server:app --port 8765)

Endpoints:
  GET  /                      the editor page
  GET  /api/models            models in the project folder
  POST /api/upload            upload a model (multipart)
  POST /api/convert           run the pipeline with settings + edits -> geometry
  GET  /api/edits?model=      load the model's edits file
  PUT  /api/edits?model=      save it
  POST /api/export            write a .craft, return it
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.mesh_processor import process_mesh_to_panels, ProcessingOptions  # noqa: E402
from core.craft_writer import write_craft  # noqa: E402
from core.edits import EditSet, plate_key  # noqa: E402
from core.craft_reader import craft_to_obj  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
UPLOADS = Path(tempfile.gettempdir()) / "slopforge_editor_uploads"
UPLOADS.mkdir(exist_ok=True)

app = FastAPI(title="SlopForge editor")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class Settings(BaseModel):
    min_area: float = 0.05
    scale: float = 1.0
    thickness_mm: float = 25.0
    flush: bool = True
    trim: bool = True
    merge: bool = False
    rects: str = "off"          # off | pairs | auto
    rect_min_fraction: float = 0.5
    mirror: str = "off"         # off | auto | x | y | z
    mirror_at: Optional[float] = None
    mirror_keep: Optional[str] = None  # "+" | "-" : slice first, keep that side
    orient_up: str = "+z"
    orient_forward: str = "+y"
    rails: bool = False
    rail_length: float = 0.5
    rail_gap: float = 0.0
    rail_width: float = 0.25
    rail_thickness_mm: Optional[float] = None  # None / 0 = same as the hull
    rail_roll: float = 0.0
    rail_anchor: str = "inside"     # inside | center


class ConvertRequest(BaseModel):
    model: str
    settings: Settings
    edits: Dict[str, Any] = {}


class ExportRequest(ConvertRequest):
    name: str = "output.craft"


MODELS = ROOT / "models"


def _resolve_model(name: str) -> Path:
    for base in (MODELS, ROOT, UPLOADS):
        p = base / Path(name).name
        if p.exists() and p.suffix.lower() in (".obj", ".stl"):
            return p
    raise HTTPException(404, f"model not found: {name}")


def _options(s: Settings) -> ProcessingOptions:
    return ProcessingOptions(
        target_parts=10000,
        verbose=False,
        area_threshold=s.min_area,
        trim_sharp=s.trim and s.flush,
        plate_thickness_m=s.thickness_mm / 1000.0,
        merge_rectangles=s.merge,
        rect_mode=s.rects if s.rects != "off" else ("pairs" if s.merge else "off"),
        rect_min_fraction=s.rect_min_fraction,
        mirror=s.mirror,
        mirror_at=s.mirror_at,
        mirror_keep=s.mirror_keep if s.mirror_keep in ("+", "-") else None,
        orient_up=s.orient_up,
        orient_forward=s.orient_forward,
        rails=s.rails,
        rail_plate_length_m=s.rail_length,
        rail_gap_fraction=s.rail_gap,
        rail_width_m=s.rail_width,
        rail_thickness_mm=s.rail_thickness_mm or None,
        rail_roll_deg=s.rail_roll,
        rail_anchor=s.rail_anchor if s.rail_anchor in ("inside", "center") else "inside",
    )


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/models")
def models():
    local = sorted({p.name for d in (MODELS, ROOT) if d.exists() for p in d.iterdir() if p.suffix.lower() in (".obj", ".stl")})
    up = sorted(p.name for p in UPLOADS.iterdir() if p.suffix.lower() in (".obj", ".stl"))
    return {"models": local + [u for u in up if u not in local]}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    dest = UPLOADS / Path(file.filename).name
    dest.write_bytes(await file.read())
    return {"model": dest.name}


@app.post("/api/import_craft")
async def import_craft(file: UploadFile = File(...), surface: str = "outer"):
    """Decompile an uploaded .craft into an OBJ of its armour plates and make
    it available as a model."""
    name = Path(file.filename).name
    craft_path = UPLOADS / name
    craft_path.write_bytes(await file.read())
    obj_path = UPLOADS / (Path(name).stem + ".obj")
    counts = craft_to_obj(craft_path, obj_path, surface=surface)
    return {"model": obj_path.name,
            **{k: v for k, v in counts.items() if k not in ("thicknesses", "square_fit")},
            "square_fit": {str(k): v for k, v in (counts.get("square_fit") or {}).items()},
            "thicknesses": {str(k): v for k, v in counts["thicknesses"].items()}}


@app.post("/api/export_obj")
def export_obj(req: ExportRequest):
    """OBJ of the current result's plates (outer faces), straight from the
    panels, for Blender."""
    path = _resolve_model(req.model)
    edits = EditSet.from_json(req.edits)
    result = process_mesh_to_panels(str(path), _options(req.settings), edits)
    name = Path(req.name).name
    name = (name[:-6] if name.endswith(".craft") else name)
    if not name.endswith(".obj"):
        name += ".obj"
    out = ROOT / "output" / name
    lines = ["# SlopForge plates", ""]
    vcount = 0
    for k, p in enumerate(result.panels):
        pts = np.asarray(p.vertices, float)
        n = p.basis[:, 1]
        a = np.zeros(3)
        for i in range(len(pts)):
            a += np.cross(pts[i], pts[(i + 1) % len(pts)])
        if np.dot(a, n) < 0:
            pts = pts[::-1]
        lines.append(f"o {'square' if p.kind == 'square' else 'tri'}_{k}")
        for v in pts:
            lines.append(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
        lines.append("f " + " ".join(str(vcount + i + 1) for i in range(len(pts))))
        vcount += len(pts)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return FileResponse(str(out), filename=name, media_type="text/plain",
                        headers={"X-Saved-To": str(out.relative_to(ROOT))})


@app.get("/api/edits")
def get_edits(model: str):
    return EditSet.load(_resolve_model(model)).to_json()


@app.put("/api/edits")
def put_edits(model: str, body: Dict[str, Any]):
    p = EditSet.from_json(body).save(_resolve_model(model))
    return {"saved": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)}


@app.post("/api/convert")
def convert(req: ConvertRequest):
    path = _resolve_model(req.model)
    edits = EditSet.from_json(req.edits)
    result = process_mesh_to_panels(str(path), _options(req.settings), edits)
    t = req.settings.thickness_mm / 1000.0
    return _geometry(result, t, req.settings.flush)


@app.post("/api/export")
def export(req: ExportRequest):
    path = _resolve_model(req.model)
    edits = EditSet.from_json(req.edits)
    result = process_mesh_to_panels(str(path), _options(req.settings), edits)
    name = Path(req.name).name
    if not name.endswith(".craft"):
        name += ".craft"
    out = ROOT / "output" / name
    write_craft(
        result.panels, out,
        armor_thickness_mm=req.settings.thickness_mm,
        flush_outer_face=req.settings.flush,
        scale_factor=req.settings.scale,
        mapping_config_path=str(ROOT / "tools" / "panel_frame.json"),
        mirror_plane=result.mirror_plane,
    )
    return FileResponse(str(out), filename=name, media_type="text/plain",
                        headers={"X-Saved-To": str(out.relative_to(ROOT))})


# --------------------------------------------------------------------------- #
# Geometry payload
# --------------------------------------------------------------------------- #


def _geometry(result, thickness_m: float, flush: bool) -> Dict[str, Any]:
    """Flat arrays for the browser: one prism per plate, plus plate metadata,
    the source mesh, mesh vertices (for snapping), and the sharp creases."""
    pos: List[float] = []
    idx: List[int] = []
    plate_of_tri: List[int] = []
    plates: List[Dict[str, Any]] = []

    for k, p in enumerate(result.panels):
        top = np.asarray(p.vertices, float) if p.vertices is not None else None
        if top is None:
            continue
        n = p.basis[:, 1]
        # CCW about the outward normal
        a = np.zeros(3)
        for i in range(len(top)):
            a += np.cross(top[i], top[(i + 1) % len(top)])
        if np.dot(a, n) < 0:
            top = top[::-1]
        flipped = "flip_side" in (p.tags or ())
        own = (p.meta or {}).get("thickness_mm")
        t = own / 1000.0 if own else thickness_m
        if flush and not flipped:
            outer, inner = top, top - n * t
        elif flush and flipped:
            outer, inner = top + n * t, top
        else:
            outer, inner = top + n * t / 2, top - n * t / 2
        m = len(top)
        base = len(pos) // 3
        pos.extend(np.vstack([outer, inner]).ravel().tolist())

        def tri(i, j, l):
            idx.extend((base + i, base + j, base + l))
            plate_of_tri.append(k)

        for i in range(1, m - 1):
            tri(0, i, i + 1)
            tri(m, m + i + 1, m + i)
        for i in range(m):
            j = (i + 1) % m
            tri(i, m + i, j)
            tri(j, m + i, m + j)

        plates.append({
            "id": k,
            "kind": "square" if p.kind == "square" else "triangle",
            "tags": list(p.tags or ()),
            "key": list(plate_key(p)),
            "dims": [float(x) for x in p.dims],
            "outline": top.tolist(),
            "normal": n.tolist(),
            "region": (p.meta or {}).get("region"),
            "edit_index": (p.meta or {}).get("edit_index"),
            "thickness_mm": (p.meta or {}).get("thickness_mm"),
        })

    mesh = result.mesh
    verts = np.asarray(mesh.vertices, float)
    faces = np.asarray(mesh.faces, int)
    creases = [{
        "a": c.a, "b": c.b, "mid": c.mid, "phi": c.phi_deg,
        "cap_normal": c.cap_normal, "tuck_normal": c.tuck_normal,
        "skipped": c.skipped, "flipped": c.flipped,
    } for c in (result.creases or [])]

    st = result.stats
    mp = result.mirror_plane
    return {
        "mirror": ({"axis": mp.name, "value": mp.value, "confidence": mp.confidence} if mp else None),
        "positions": pos,
        "indices": idx,
        "plate_of_tri": plate_of_tri,
        "plates": plates,
        "mesh": {"positions": verts.ravel().tolist(), "indices": faces.ravel().tolist(),
                 "centers": np.asarray(mesh.triangles_center).tolist()},
        "creases": creases,
        "stats": {
            "parts": len(result.panels),
            "triangles": st["isosceles_count"] + st["scalene_count"],
            "squares": st.get("square_count", 0),
            "sharp_creases": st.get("sharp_creases", 0),
            "trim_extra": st.get("trim_extra_panels", 0),
            "dropped": st["filtered_triangles"],
            "flat_regions": st.get("flat_regions", 0),
            "regions_decomposed": st.get("regions_decomposed", 0),
            "loose_edges": st.get("loose_edges", 0),
            "rail_panels": st.get("rail_panels", 0),
            "imported_thickness": st.get("imported_thickness", 0),
        },
    }
