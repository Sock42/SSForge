"""Preview geometry: turn SlopForge panels into thick plate prisms and a
Plotly figure. No Streamlit here so it can be tested headlessly.

The prisms are exactly what BD renders given the calibrated conventions:
the panel's outline (triangle or rectangle) on the mesh surface, extruded
inward by the plate thickness (flush) or +/- half of it (legacy placement).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

import numpy as np
import plotly.graph_objects as go

from core.panels import Panel


# Palette: plates are steel, squares are brass, trimmed plates are safety
# orange, and the source mesh is a cool translucent ghost.
COLORS = {
    "triangle": "#8E949B",
    "square": "#B8944F",
    "trimmed": "#E5762D",
    "ghost": "#3FA7B5",
}


@dataclass
class PrismSet:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    i: np.ndarray
    j: np.ndarray
    k: np.ndarray
    facecolor: List[str]
    hover: List[str]
    counts: dict


def _panel_outline(p: Panel) -> np.ndarray:
    """Polygon (n,3) of the panel's outer face, CCW about its outward normal."""
    if p.vertices is not None:
        pts = np.asarray(p.vertices, float)
    else:
        # Fall back to reconstructing from dims (square only)
        L, W, _ = p.dims
        x, y, z = p.basis[:, 0], p.basis[:, 1], p.basis[:, 2]
        c = p.center
        pts = np.array([c - x * W / 2 - z * L / 2, c + x * W / 2 - z * L / 2,
                        c + x * W / 2 + z * L / 2, c - x * W / 2 + z * L / 2])
    n = p.basis[:, 1]
    # Ensure CCW winding about the outward normal
    area = np.zeros(3)
    for a in range(len(pts)):
        area += np.cross(pts[a], pts[(a + 1) % len(pts)])
    if np.dot(area, n) < 0:
        pts = pts[::-1]
    return pts


def build_prisms(
    panels: Iterable[Panel],
    thickness_m: float,
    flush: bool,
    color_mode: str = "type",
) -> PrismSet:
    xs, ys, zs = [], [], []
    I, J, K = [], [], []
    facecolor: List[str] = []
    hover: List[str] = []
    counts = {"triangle": 0, "square": 0, "trimmed": 0}
    base = 0
    for idx, p in enumerate(panels):
        top = _panel_outline(p)
        n = p.basis[:, 1]
        flipped = "flip_side" in (p.tags or ())
        if flush and not flipped:
            outer, inner = top, top - n * thickness_m
        elif flush and flipped:
            outer, inner = top + n * thickness_m, top
        else:
            outer, inner = top + n * thickness_m / 2, top - n * thickness_m / 2
        m = len(top)
        pts = np.vstack([outer, inner])
        xs.append(pts[:, 0]); ys.append(pts[:, 1]); zs.append(pts[:, 2])

        is_sq = p.kind == "square"
        is_trim = "trimmed" in (p.tags or ())
        counts["square" if is_sq else "triangle"] += 1
        if is_trim:
            counts["trimmed"] += 1
        if color_mode == "trimmed" and is_trim:
            col = COLORS["trimmed"]
        elif color_mode in ("type", "trimmed"):
            col = COLORS["square"] if is_sq else COLORS["triangle"]
        else:
            col = COLORS["triangle"]
        L, W, SW = p.dims
        label = (
            f"#{idx} {'square' if is_sq else p.kind}"
            + (" (trimmed)" if is_trim else "")
            + f"<br>L {L:.2f} m, W {W:.2f}" + ("" if is_sq else f" / {SW:.2f}") + " m"
        )

        def tri(a, b, c):
            I.append(base + a); J.append(base + b); K.append(base + c)
            facecolor.append(col); hover.append(label)

        # outer face (fan), inner face reversed, sides
        for a in range(1, m - 1):
            tri(0, a, a + 1)
            tri(m, m + a + 1, m + a)
        for a in range(m):
            b = (a + 1) % m
            tri(a, m + a, b)
            tri(b, m + a, m + b)
        base += 2 * m

    if not xs:
        e = np.zeros(0)
        return PrismSet(e, e, e, e, e, e, [], [], counts)
    return PrismSet(
        np.concatenate(xs), np.concatenate(ys), np.concatenate(zs),
        np.array(I), np.array(J), np.array(K), facecolor, hover, counts,
    )


def make_figure(
    prisms: PrismSet,
    ghost: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    up_axis: str = "z",
) -> go.Figure:
    fig = go.Figure()
    if ghost is not None:
        v, f = ghost
        fig.add_trace(go.Mesh3d(
            x=v[:, 0], y=v[:, 1], z=v[:, 2], i=f[:, 0], j=f[:, 1], k=f[:, 2],
            color=COLORS["ghost"], opacity=0.22, flatshading=True,
            hoverinfo="skip", name="source mesh", showlegend=True,
        ))
    if len(prisms.x):
        fig.add_trace(go.Mesh3d(
            x=prisms.x, y=prisms.y, z=prisms.z,
            i=prisms.i, j=prisms.j, k=prisms.k,
            facecolor=prisms.facecolor, flatshading=True,
            hovertext=prisms.hover, hoverinfo="text",
            lighting=dict(ambient=0.45, diffuse=0.75, specular=0.15, roughness=0.6),
            lightposition=dict(x=1000, y=1500, z=2500),
            name="plates", showlegend=False,
        ))
    up = dict(x=0, y=0, z=1) if up_axis == "z" else dict(x=0, y=1, z=0)
    fig.update_layout(
        scene=dict(
            aspectmode="data",
            xaxis=dict(visible=False), yaxis=dict(visible=False), zaxis=dict(visible=False),
            camera=dict(up=up, eye=dict(x=1.6, y=-1.6, z=1.1)),
            bgcolor="#14171A",
        ),
        paper_bgcolor="#14171A",
        margin=dict(l=0, r=0, t=0, b=0),
        legend=dict(font=dict(color="#C9CED3"), bgcolor="rgba(0,0,0,0)",
                    x=0.01, y=0.99, xanchor="left", yanchor="top"),
        height=720,
    )
    return fig


def outline_trace(panels: Iterable[Panel], thickness_m: float, flush: bool) -> go.Scatter3d:
    """Thin dark outlines of every plate's outer face, so seams are visible."""
    xs, ys, zs = [], [], []
    for p in panels:
        top = _panel_outline(p)
        if not flush:
            top = top + p.basis[:, 1] * thickness_m / 2
        ring = np.vstack([top, top[:1]])
        xs.extend(ring[:, 0].tolist() + [None])
        ys.extend(ring[:, 1].tolist() + [None])
        zs.extend(ring[:, 2].tolist() + [None])
    return go.Scatter3d(
        x=xs, y=ys, z=zs, mode="lines",
        line=dict(color="#1B1E21", width=1.5), hoverinfo="skip",
        name="seams", showlegend=False,
    )
