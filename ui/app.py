"""SlopForge previewer: tweak the conversion settings and see the plates
exactly as BD will place them, before spending a KSP load.

Run from the repo root:  streamlit run ui/app.py
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

import numpy as np
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.mesh_processor import process_mesh_to_panels, ProcessingOptions  # noqa: E402
from core.craft_writer import write_craft  # noqa: E402
from core.importer import load_mesh  # noqa: E402
from ui.preview import build_prisms, make_figure, outline_trace  # noqa: E402

st.set_page_config(page_title="SlopForge previewer", layout="wide", page_icon="🔧")

st.markdown(
    """
    <style>
      .block-container { padding-top: 3.5rem; padding-bottom: 0.5rem; }
      header[data-testid="stHeader"] { background: transparent; }
      div[data-testid="stMetric"] { background: #1B1F23; border: 1px solid #2A2F35;
        border-radius: 6px; padding: 8px 12px; }
      div[data-testid="stMetricLabel"] { color: #9AA3AC; font-size: 0.78rem;
        letter-spacing: 0.04em; text-transform: uppercase; }
      div[data-testid="stMetricValue"] { font-family: ui-monospace, Menlo, monospace; }
      .legend { color: #9AA3AC; font-size: 0.85rem; }
      .legend span { display: inline-block; width: 11px; height: 11px;
        border-radius: 2px; margin: 0 5px 0 14px; vertical-align: -1px; }
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #

with st.sidebar:
    st.title("SlopForge")
    st.caption("Mesh to BD armour, previewed before it hits KSP.")

    st.subheader("Model")
    local = sorted(
        [p for d in (ROOT / "models", ROOT) if d.exists() for p in d.iterdir() if p.suffix.lower() in (".obj", ".stl")],
        key=lambda p: p.name.lower(),
    )
    upload = st.file_uploader("Upload an .obj or .stl", type=["obj", "stl"])
    chosen = None
    if upload is None and local:
        chosen = st.selectbox("or pick one from the project folder", local, format_func=lambda p: p.name)

    st.subheader("Detail")
    min_area = st.select_slider(
        "Minimum triangle area  (-s)",
        options=[0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0],
        value=0.05,
        help="Triangles smaller than this are dropped. Bigger number = fewer parts.",
    )
    scale = st.slider("Scale  (--scale)", 0.1, 10.0, 1.0, 0.1)

    st.subheader("Plates")
    thickness = st.slider("Armour thickness, mm  (--armor-thickness)", 5, 200, 25, 5)
    flush = st.toggle("Flush outer face", value=True,
                      help="Outer face on the mesh surface (off = legacy centred placement, --no-flush)")
    trim = st.toggle("Trim sharp creases", value=True, disabled=not flush,
                     help="Lap-joint plates at creases sharper than 90° (--no-trim-sharp to disable)")
    merge = st.toggle("Merge rectangles into square panels", value=False,
                      help="Exact-rectangle triangle pairs become one BD.PanelArmor (--merge-rects)")

    st.subheader("View")
    color_mode = st.radio("Colour plates by", ["type", "trimmed", "none"], horizontal=True,
                          format_func=lambda k: {"type": "type", "trimmed": "trimmed", "none": "flat"}[k])
    show_ghost = st.toggle("Show source mesh ghost", value=True)
    show_seams = st.toggle("Outline plate edges", value=True)
    up_axis = st.radio("Up axis", ["z", "y"], horizontal=True)


# --------------------------------------------------------------------------- #
# Pipeline (cached on inputs)
# --------------------------------------------------------------------------- #

@st.cache_data(show_spinner=False)
def _mesh_path_for_upload(name: str, data: bytes) -> str:
    d = Path(tempfile.gettempdir()) / "slopforge_preview"
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_bytes(data)
    return str(p)


@st.cache_resource(show_spinner=False)
def _run(path: str, mtime: float, min_area: float, thickness: int, flush: bool,
         trim: bool, merge: bool):
    opts = ProcessingOptions(
        target_parts=10000, verbose=False, area_threshold=min_area,
        trim_sharp=trim and flush, plate_thickness_m=thickness / 1000.0,
        merge_rectangles=merge,
    )
    result = process_mesh_to_panels(path, opts)
    mesh = load_mesh(path).mesh
    return result, (np.asarray(mesh.vertices), np.asarray(mesh.faces))


if upload is not None:
    mesh_path = _mesh_path_for_upload(upload.name, upload.getvalue())
    model_name = upload.name
elif chosen is not None:
    mesh_path = str(chosen)
    model_name = chosen.name
else:
    st.info("Upload a mesh or drop one in the project folder to begin.")
    st.stop()

with st.spinner("Converting…"):
    result, ghost = _run(mesh_path, Path(mesh_path).stat().st_mtime, min_area, thickness, flush, trim, merge)

panels = result.panels
stats = result.stats


# --------------------------------------------------------------------------- #
# Header: what you'd get
# --------------------------------------------------------------------------- #

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Parts", f"{len(panels):,}")
c2.metric("Triangles", f"{stats['isosceles_count'] + stats['scalene_count']:,}")
c3.metric("Squares", f"{stats.get('square_count', 0):,}")
c4.metric("Sharp creases", f"{stats.get('sharp_creases', 0):,}",
          help="Convex creases under 90° that were lap-jointed")
c5.metric("Extra from trim", f"+{stats.get('trim_extra_panels', 0):,}",
          help="Panels added by clipping corner-touching triangles")
c6.metric("Dropped", f"{stats['filtered_triangles']:,}", help="Triangles below the area threshold")


# --------------------------------------------------------------------------- #
# The view
# --------------------------------------------------------------------------- #

prisms = build_prisms(panels, thickness / 1000.0, flush, color_mode)
fig = make_figure(prisms, ghost if show_ghost else None, up_axis=up_axis)
if show_seams and panels:
    fig.add_trace(outline_trace(panels, thickness / 1000.0, flush))
st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False})

st.markdown(
    '<div class="legend">'
    '<span style="background:#8E949B"></span>triangle plate'
    '<span style="background:#B8944F"></span>square plate'
    '<span style="background:#E5762D"></span>trimmed at a sharp crease'
    '<span style="background:#3FA7B5;opacity:.5"></span>source mesh'
    '</div>',
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #

st.divider()
e1, e2, e3 = st.columns([3, 1, 2])
default_name = Path(model_name).stem + ".craft"
craft_name = e1.text_input("Craft file name", value=default_name)
if not craft_name.endswith(".craft"):
    craft_name += ".craft"

if e2.button("Write craft", type="primary", use_container_width=True):
    out = ROOT / "output" / craft_name
    write_craft(
        panels, out, armor_thickness_mm=float(thickness),
        flush_outer_face=flush, scale_factor=scale,
        mapping_config_path=str(ROOT / "tools" / "panel_frame.json"),
    )
    st.session_state["last_craft"] = str(out)

last = st.session_state.get("last_craft")
if last and Path(last).exists():
    data = Path(last).read_bytes()
    e3.download_button("Download " + Path(last).name, data=data, file_name=Path(last).name,
                       mime="text/plain", use_container_width=True)
    st.caption(f"Saved to `{Path(last).relative_to(ROOT)}` — copy it to your save's `Ships/SPH/` folder.")

with st.expander("Equivalent command line"):
    flags = [f"-i {model_name}", f"-s {min_area}", f"-o {craft_name}"]
    if scale != 1.0:
        flags.append(f"--scale {scale}")
    if thickness != 25:
        flags.append(f"--armor-thickness {thickness}")
    if not flush:
        flags.append("--no-flush")
    elif not trim:
        flags.append("--no-trim-sharp")
    if merge:
        flags.append("--merge-rects")
    st.code("python slopforge.py " + " ".join(flags), language="bash")
