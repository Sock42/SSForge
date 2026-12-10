"""Triangle-to-panel conversion with consistent, deterministic basis construction.

This module provides the canonical triangle-to-panel conversion function that
ensures consistent geometry between generation and calibration.
"""

from __future__ import annotations

import numpy as np
from typing import TYPE_CHECKING
from .panels import Panel

if TYPE_CHECKING:
    import trimesh


def panel_from_triangle(
    v1: np.ndarray,
    v2: np.ndarray,
    v3: np.ndarray,
    mesh: "trimesh.Trimesh",
    face_index: int,
    mesh_axes=None,
) -> Panel:
    """Convert a triangle to a Panel with deterministic basis construction.

    Rules:
    1. Choose base edge using global mesh context for consistent roll
    2. X-axis: base direction (aligned with mesh principal axes when possible)
    3. Y-axis: outward normal (using outward_hint for direction)
    4. Z-axis: perpendicular to X and Y (right-handed system)
    5. Dimensions: Length=height, Width=left_segment, scaleneWidth=right_segment

    Args:
        v1, v2, v3: Triangle vertices in world coordinates
        outward_hint: Point inside the mesh (e.g., centroid) for normal direction
        mesh_axes: Optional mesh principal axes for consistent base edge selection

    Returns:
        Panel with consistent basis and BD-compatible dimensions
    """
    # Validate inputs
    eps = 1e-12

    # Choose base edge with consistent orientation for coherent panel roll
    edges = [(v1, v2, 0), (v2, v3, 1), (v3, v1, 2)]
    lengths = [np.linalg.norm(edge[1] - edge[0]) for edge in edges]

    # Find longest edge(s)
    max_length = max(lengths)
    longest_indices = [
        i for i, length in enumerate(lengths) if abs(length - max_length) < eps
    ]

    # Smart tie-breaking for consistent roll across similar faces
    if len(longest_indices) > 1 and mesh_axes is not None:
        # Choose edge that best aligns with mesh principal axes
        def axis_alignment_score(idx):
            edge_vec = edges[idx][1] - edges[idx][0]
            edge_vec = edge_vec / np.linalg.norm(edge_vec)

            # Score by alignment with primary axes (length > beam > height priority)
            length_align = abs(np.dot(edge_vec, mesh_axes.length_axis))
            beam_align = abs(np.dot(edge_vec, mesh_axes.beam_axis))
            height_align = abs(np.dot(edge_vec, mesh_axes.height_axis))

            # Weighted scoring: prefer length axis alignment, then beam, then height
            return 3.0 * length_align + 2.0 * beam_align + 1.0 * height_align

        base_idx = max(longest_indices, key=axis_alignment_score)
    elif len(longest_indices) > 1:
        # Fallback to deterministic vertex index tie-breaking
        def edge_priority(idx):
            edge_vertices = edges[idx][2]  # This is the edge index
            vertex_indices = [(0, 1), (1, 2), (2, 0)][edge_vertices]  # v1v2, v2v3, v3v1
            return sum(vertex_indices)

        base_idx = min(longest_indices, key=edge_priority)
    else:
        base_idx = longest_indices[0]

    base_left, base_right, _ = edges[base_idx]
    base_vec = base_right - base_left
    base_length = np.linalg.norm(base_vec)

    # Ensure consistent left/right orientation from exterior viewpoint
    # Calculate triangle normal first to establish orientation context
    edge1 = v2 - v1
    edge2 = v3 - v1
    triangle_normal = np.cross(edge1, edge2)
    triangle_normal = triangle_normal / np.linalg.norm(triangle_normal)

    # The apex vertex (not on base edge)
    apex_vertex = [v1, v2, v3][(base_idx + 2) % 3]
    base_center = (base_left + base_right) / 2.0

    # Vector from base center to apex
    base_to_apex = apex_vertex - base_center

    # Check if current base direction gives proper left/right orientation
    # Cross product of base_vec and base_to_apex should align with triangle normal
    orientation_check = np.cross(base_vec, base_to_apex)

    # If orientation is reversed, swap left and right
    if np.dot(orientation_check, triangle_normal) < 0:
        base_left, base_right = base_right, base_left
        base_vec = base_right - base_left

    # Guard against degenerate triangles
    if base_length < eps:
        raise ValueError(f"Degenerate triangle: base length {base_length} < {eps}")

    # Use the mesh's corrected face normal directly
    # trimesh.fix_normals() has already determined the correct outward direction
    # using robust topology analysis, so we can trust this normal
    corrected_normal = mesh.face_normals[face_index]
    triangle_normal = corrected_normal

    # For BD Armory panels:
    # Y-axis: Normal to the panel (thickness direction)
    y_axis = triangle_normal

    # Height direction and base alignment
    # Apex: the vertex not on the base edge (already calculated above)
    apex = apex_vertex

    # Base direction (left -> right) and perpendicular foot from apex to base
    base_dir = base_vec / base_length
    apex_to_base = apex - base_left
    # Use a single clamped parameter t for all subsequent calculations to keep
    # Z/center/dimensions consistent even for obtuse triangles
    t_raw = np.dot(apex_to_base, base_dir)
    t = max(0.0, min(base_length, float(t_raw)))
    foot_point = base_left + base_dir * t

    # Construct axes in the triangle plane consistent with BD semantics
    # X-axis: along the base direction, but orthogonalized against Y to avoid drift
    x_axis = base_dir - np.dot(base_dir, y_axis) * y_axis
    x_axis = x_axis / np.linalg.norm(x_axis)

    # Z-axis: perpendicular to both X and Y (altitude direction) with sign toward foot
    z_axis = np.cross(x_axis, y_axis)
    z_axis = z_axis / np.linalg.norm(z_axis)
    # Ensure X aligns positively with base_dir. If we flip X, also flip Z to
    # preserve a right-handed basis and keep altitude direction consistent.
    if np.dot(x_axis, base_dir) < 0:
        x_axis = -x_axis
        z_axis = -z_axis

    # Calculate height for dimension purposes using the altitude vector
    height_vector = foot_point - apex
    height = np.linalg.norm(height_vector)

    if height < eps:
        raise ValueError(f"Degenerate triangle: height {height} < {eps}")

    # Construct orthonormal basis matrix
    basis = np.column_stack([x_axis, y_axis, z_axis])

    # Verify orthonormality (debugging aid)
    if abs(np.linalg.det(basis) - 1.0) > eps:
        raise ValueError(f"Non-orthonormal basis: det={np.linalg.det(basis)}")

    # Calculate BD dimensions using "two right triangles" concept
    # Project apex onto base to find foot position
    # Reuse the same clamped t for the base split so widths match the frame
    # (t computed above). This guarantees left/right segmentation and axes agree.

    # Clamp t to ensure foot stays within base segment
    t = max(0.0, min(base_length, t))

    # Split base into left and right segments
    left_segment = t
    right_segment = base_length - t

    # Validate final results
    assert abs(left_segment + right_segment - base_length) < eps, (
        f"Segment sum {left_segment + right_segment} != base length {base_length}"
    )
    assert left_segment >= -eps, f"Negative left segment: {left_segment}"
    assert right_segment >= -eps, f"Negative right segment: {right_segment}"
    assert height > eps, f"Zero height: {height}"

    # Clamp segments to [0, base_length] if needed due to numerical precision
    if left_segment < 0:
        right_segment += left_segment  # compensate
        left_segment = 0
    if right_segment < 0:
        left_segment += right_segment  # compensate
        right_segment = 0

    # Renormalize to ensure exact sum
    total_seg = left_segment + right_segment
    if total_seg > eps:
        scale = base_length / total_seg
        left_segment *= scale
        right_segment *= scale

    # Final validation
    assert abs(left_segment + right_segment - base_length) < eps

    # Store original vertices for reference
    vertices = np.vstack([v1, v2, v3])

    # Always use scalene mode since it can represent both isosceles and scalene
    # For isosceles: left_segment ≈ right_segment
    # For scalene: left_segment ≠ right_segment
    # BD Armory panel center: halfway between apex and the altitude foot
    # This is where the left/right widths meet and the middle of the height
    bd_center = (apex + foot_point) / 2.0

    panel = Panel(
        kind="scalene",  # Always scalene - the most flexible mode
        center=bd_center,  # BD Armory pivot: middle of height, where widths meet
        basis=basis,
        dims=(height, left_segment, right_segment),  # Length, Width, scaleneWidth
        vertices=vertices,
    )

    # Validate panel is reasonable
    if not validate_panel_dimensions(panel, eps):
        raise ValueError(f"Invalid panel dimensions: {panel.dims}")

    return panel


def validate_panel_dimensions(panel: Panel, eps: float = 1e-6) -> bool:
    """Validate that panel dimensions are physically reasonable."""
    length, width, scalene_width = panel.dims

    # All dimensions must be positive
    if length <= eps or width <= eps or scalene_width <= eps:
        return False

    # For scalene triangles, ensure segments make sense
    if panel.kind == "scalene":
        # Base length should equal sum of segments
        base_length = width + scalene_width
        if base_length <= eps:
            return False

    return True


def compute_triangle_area(v1: np.ndarray, v2: np.ndarray, v3: np.ndarray) -> float:
    """Compute triangle area using cross product."""
    return 0.5 * np.linalg.norm(np.cross(v2 - v1, v3 - v1))


def triangle_aspect_ratio(v1: np.ndarray, v2: np.ndarray, v3: np.ndarray) -> float:
    """Compute triangle aspect ratio (longest_edge / shortest_edge)."""
    edges = [np.linalg.norm(v2 - v1), np.linalg.norm(v3 - v2), np.linalg.norm(v1 - v3)]
    return max(edges) / max(min(edges), 1e-12)
