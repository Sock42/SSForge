from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple, Optional
import numpy as np


@dataclass
class Panel:
    kind: str  # 'square' | 'isosceles' | 'scalene'
    center: np.ndarray  # (3,)
    basis: np.ndarray  # (3,3) columns are local x,y,z axes
    dims: Tuple[float, float, float]  # Length, Width, ScaleneWidth
    # Optional original triangle vertices (world frame), for accurate anchoring
    vertices: Optional[np.ndarray] = None  # shape (3,3) rows are v1,v2,v3
    # Optional overrides for precise test cases (values in KSP format)
    override_pos: Optional[Tuple[float, float, float]] = None  # (x,y,z)
    override_rot_xyzw: Optional[Tuple[float, float, float, float]] = None  # (x,y,z,w)
    override_attRot_xyzw: Optional[Tuple[float, float, float, float]] = None
    override_attRot0_xyzw: Optional[Tuple[float, float, float, float]] = None
    # Provenance tags for tooling/preview, e.g. ("trimmed",). Not written to the craft.
    tags: Tuple[str, ...] = ()
    # Free-form metadata for tooling (e.g. region key); not written to the craft.
    meta: dict = field(default_factory=dict)


def quaternion_from_basis(basis: np.ndarray) -> Tuple[float, float, float, float]:
    """Compute a unit quaternion (w,x,y,z) from orthonormal basis.

    basis: 3x3 matrix with columns as local axes in world frame.
    """
    m = basis
    # Convert rotation matrix to quaternion (left-handed safe if basis built consistently)
    t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        w = 0.25 * s
        x = (m[2, 1] - m[1, 2]) / s
        y = (m[0, 2] - m[2, 0]) / s
        z = (m[1, 0] - m[0, 1]) / s
    else:
        # Find largest diagonal term
        if (m[0, 0] > m[1, 1]) and (m[0, 0] > m[2, 2]):
            s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
            w = (m[2, 1] - m[1, 2]) / s
            x = 0.25 * s
            y = (m[0, 1] + m[1, 0]) / s
            z = (m[0, 2] + m[2, 0]) / s
        elif m[1, 1] > m[2, 2]:
            s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
            w = (m[0, 2] - m[2, 0]) / s
            x = (m[0, 1] + m[1, 0]) / s
            y = 0.25 * s
            z = (m[1, 2] + m[2, 1]) / s
        else:
            s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
            w = (m[1, 0] - m[0, 1]) / s
            x = (m[0, 2] + m[2, 0]) / s
            y = (m[1, 2] + m[2, 1]) / s
            z = 0.25 * s

    q = np.array([w, x, y, z], dtype=float)
    q = q / np.linalg.norm(q)
    return tuple(q.tolist())
