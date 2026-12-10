"""
Coordinate system fixes for KSP/BD Armory panel alignment.

Based on empirical testing, BD panels in KSP exhibit:
1. 45-degree clockwise rotation relative to our coordinate system
2. Z-axis inversion (depth axis inverted)

This module provides the corrective transforms.
"""

from __future__ import annotations

import numpy as np


def get_ksp_coordinate_transform() -> np.ndarray:
    """
    Get the coordinate transform matrix to convert from our geometric
    coordinate system to KSP/BD panel coordinate system.

    Based on empirical observations:
    - BD panels are rotated 45° clockwise → apply +45° counter-rotation
    - Z-axis is inverted → apply Z-flip

    Returns:
        3x3 transformation matrix
    """

    # Counter-rotate by +45° around Z-axis to compensate for observed -45° rotation
    rotation_fix = np.array(
        [
            [np.cos(np.pi / 4), -np.sin(np.pi / 4), 0],  # +45° = pi/4 radians
            [np.sin(np.pi / 4), np.cos(np.pi / 4), 0],
            [0, 0, 1],
        ]
    )

    # Flip Z-axis to compensate for depth inversion
    z_flip = np.array([[1, 0, 0], [0, 1, 0], [0, 0, -1]])

    # Combined transform: first flip Z, then rotate
    transform = rotation_fix @ z_flip

    return transform


def apply_ksp_coordinate_fix(
    position: np.ndarray, basis: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """
    Apply KSP coordinate system fix to position and basis vectors.

    Args:
        position: 3D position vector
        basis: 3x3 basis matrix (columns are local X, Y, Z axes)

    Returns:
        Tuple of (corrected_position, corrected_basis)
    """

    transform = get_ksp_coordinate_transform()

    # Apply transform to position
    corrected_position = transform @ position

    # Apply transform to basis matrix (transform each column)
    corrected_basis = transform @ basis

    return corrected_position, corrected_basis


def should_apply_ksp_fix() -> bool:
    """
    ⚠️  CRITICAL: MUST RETURN FALSE TO PRESERVE ORIENTATIONS! ⚠️

    This function MUST return False to maintain perfect orientations.
    Returning True will break the orientation system.
    See ORIENTATION_LOCK_CONFIG.md for details.
    """
    return False  # LOCKED: DO NOT CHANGE - BREAKS ORIENTATIONS!


# Pre-computed transform matrix for efficiency
KSP_TRANSFORM_MATRIX = get_ksp_coordinate_transform()


def quick_transform_position(position: np.ndarray) -> np.ndarray:
    """Quick position-only transform using pre-computed matrix."""
    return KSP_TRANSFORM_MATRIX @ position


def quick_transform_basis(basis: np.ndarray) -> np.ndarray:
    """Quick basis-only transform using pre-computed matrix."""
    return KSP_TRANSFORM_MATRIX @ basis
