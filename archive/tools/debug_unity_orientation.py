#!/usr/bin/env python3
"""Debug Unity orientation expectations."""

import numpy as np
from core.tri_to_panel import panel_from_triangle

# Create a simple test triangle in XY plane
# This should be easy to verify
v1 = np.array([0, 0, 0])
v2 = np.array([1, 0, 0])  
v3 = np.array([0.5, 1, 0])

# Outward hint above the triangle (in +Z)
outward_hint = np.array([0.5, 0.5, 1])

print("Test triangle vertices:")
print(f"v1: {v1}")
print(f"v2: {v2}")
print(f"v3: {v3}")
print(f"Outward hint: {outward_hint}")
print()

# Generate panel
panel = panel_from_triangle(v1, v2, v3, outward_hint)

print("Generated panel:")
print(f"Center: {panel.center}")
print(f"Basis X-axis: {panel.basis[:, 0]}")
print(f"Basis Y-axis: {panel.basis[:, 1]}")
print(f"Basis Z-axis: {panel.basis[:, 2]}")
print(f"Dimensions: {panel.dims}")
print()

# What we expect for Unity:
# - Panel surface in XY plane means Z should be the normal
# - For a triangle in XY plane, normal should be [0, 0, 1] or [0, 0, -1]
expected_normal = np.array([0, 0, 1])
actual_normal = panel.basis[:, 2]

print("Expected vs Actual:")
print(f"Expected normal (Z-axis): {expected_normal}")
print(f"Actual Z-axis: {actual_normal}")
print(f"Dot product: {np.dot(expected_normal, actual_normal)}")