from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple
import numpy as np
import trimesh


@dataclass
class FeatureEdges:
    crease_edges: np.ndarray  # (E, 2) indices of vertex pairs forming creases
    keel_edges: np.ndarray    # Bottom centerline edges
    sheer_edges: np.ndarray   # Deck/gunwale edges
    chine_edges: np.ndarray   # Hard corner edges


def detect_crease_edges(mesh: trimesh.Trimesh, dihedral_threshold_deg: float = 25.0) -> FeatureEdges:
    """Detect crease edges using dihedral angle threshold (degrees)."""
    # trimesh provides face_adjacency and face_adjacency_angles (radians)
    if mesh.face_adjacency_angles is None:
        mesh.face_adjacency

    angles = mesh.face_adjacency_angles  # radians
    adj = mesh.face_adjacency
    # Edge indices corresponding to adjacencies
    edges = mesh.face_adjacency_edges

    thresh = np.deg2rad(dihedral_threshold_deg)
    mask = angles > thresh
    crease_edges = edges[mask]

    return FeatureEdges(
        crease_edges=crease_edges,
        keel_edges=np.array([]),  # Will be populated by ship-specific detection
        sheer_edges=np.array([]),
        chine_edges=np.array([])
    )


def detect_ship_features(mesh: trimesh.Trimesh, ship_axes) -> FeatureEdges:
    """Detect ship-specific feature edges (keel, sheer, chines)."""
    
    # Start with general crease detection
    features = detect_crease_edges(mesh, dihedral_threshold_deg=20.0)
    
    # Get mesh edges and their midpoints
    edges = mesh.edges_unique
    edge_midpoints = mesh.vertices[edges].mean(axis=1)
    
    # Classify edges based on position relative to ship axes
    centroid = mesh.bounds.mean(axis=0)
    height_axis = ship_axes.height_axis
    beam_axis = ship_axes.beam_axis
    length_axis = ship_axes.length_axis
    
    # Height relative to centroid (negative = below, positive = above)
    edge_heights = np.dot(edge_midpoints - centroid, height_axis)
    # Beam distance from centerline (absolute value)
    edge_beam_distances = np.abs(np.dot(edge_midpoints - centroid, beam_axis))
    
    # KEEL: Bottom edges near centerline
    keel_mask = (edge_heights < -0.3 * np.std(edge_heights)) & (edge_beam_distances < 0.1)
    keel_edges = edges[keel_mask]
    
    # SHEER: Top edges away from centerline  
    sheer_mask = (edge_heights > 0.5 * np.std(edge_heights)) & (edge_beam_distances > 0.2)
    sheer_edges = edges[sheer_mask]
    
    # CHINES: Combine with detected creases that are significant
    # Use edges from crease detection but filter by position
    if len(features.crease_edges) > 0:
        crease_midpoints = mesh.vertices[features.crease_edges].mean(axis=1)
        crease_beam_distances = np.abs(np.dot(crease_midpoints - centroid, beam_axis))
        # Chines are typically at intermediate beam distances
        chine_mask = (crease_beam_distances > 0.1) & (crease_beam_distances < 0.8)
        chine_edges = features.crease_edges[chine_mask]
    else:
        chine_edges = np.array([])
    
    return FeatureEdges(
        crease_edges=features.crease_edges,
        keel_edges=keel_edges,
        sheer_edges=sheer_edges, 
        chine_edges=chine_edges
    )

