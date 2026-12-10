from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import trimesh


@dataclass
class ImportedMesh:
    mesh: trimesh.Trimesh
    centroid: np.ndarray
    scale_meters: float
    # What load_mesh subtracted to move the model's minimum corner to the
    # origin: a point p in the file is at (p - offset) * scale_meters here.
    # Anything read from the file separately (rail lines, thickness markers)
    # goes through the same shift.
    offset: np.ndarray = None


def load_mesh(path: str | Path, scale_meters: Optional[float] = None) -> ImportedMesh:
    """Load and normalize a mesh from OBJ/STL.

    - Deduplicates vertices
    - Ensures normals exist
    - Attempts to orient consistently (no rotation here; PCA elsewhere)
    - Optional scaling to meters (defaults to 1.0)
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Mesh not found: {p}")

    mesh = trimesh.load_mesh(p, force="mesh", process=True)
    if not isinstance(mesh, trimesh.Trimesh):
        # Some files contain scenes; try to merge
        if hasattr(mesh, "dump"):  # trimesh.Scene
            mesh = trimesh.util.concatenate(mesh.dump())
        else:
            raise ValueError("Unsupported mesh container")

    # Weld by position only. OBJ exports (Blender included) duplicate
    # vertices along UV and normal seams, and trimesh keeps those apart by
    # default, which makes neighbouring faces look disconnected: flat regions
    # split, creases go undetected. Geometry is all we need, so drop the
    # visuals and merge purely on position.
    mesh = trimesh.Trimesh(
        vertices=np.asarray(mesh.vertices, float),
        faces=np.asarray(mesh.faces, int),
        process=False,
    )
    mesh.merge_vertices(merge_tex=True, merge_norm=True)

    # Clean up mesh (methods may not exist in all trimesh versions)
    if hasattr(mesh, "remove_duplicate_faces"):
        mesh.remove_duplicate_faces()
    if hasattr(mesh, "remove_degenerate_faces"):
        mesh.remove_degenerate_faces()
    if hasattr(mesh, "remove_unreferenced_vertices"):
        mesh.remove_unreferenced_vertices()
    offset = np.asarray(mesh.bounds[0], float).copy()
    mesh.rezero()

    # Fix mesh normal consistency using trimesh's robust topology algorithms
    # This ensures consistent winding and correct outward-pointing normals
    trimesh.repair.fix_winding(
        mesh
    )  # Ensure consistent edge directions between adjacent faces
    trimesh.repair.fix_normals(
        mesh
    )  # Fix normal directions using mesh topology analysis

    if mesh.vertex_normals is None:
        mesh.recompute_vertex_normals()

    centroid = mesh.bounds.mean(axis=0)
    if scale_meters is None:
        scale_meters = 1.0

    if scale_meters != 1.0:
        mesh.apply_scale(scale_meters)

    return ImportedMesh(mesh=mesh, centroid=centroid, scale_meters=scale_meters, offset=offset)
