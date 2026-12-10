"""
Debug triangle orientations in the icosahedron to understand rotation issues.
"""
from __future__ import annotations

import numpy as np
from pathlib import Path
from typing import List, Tuple
import json

from core.importer import load_mesh
from core.tri_to_panel import panel_from_triangle
from core.coordinate_fix import apply_ksp_coordinate_fix


def analyze_triangle_orientations():
    """Analyze triangle orientations in the icosahedron."""
    
    print("🔍 DEBUGGING TRIANGLE ORIENTATIONS")
    print("=" * 60)
    
    # Load the icosahedron
    imported_mesh = load_mesh("icosahedron.obj")
    mesh = imported_mesh.mesh
    
    print(f"📊 Mesh info:")
    print(f"  Vertices: {len(mesh.vertices)}")
    print(f"  Faces: {len(mesh.faces)}")
    print(f"  Centroid: {mesh.centroid}")
    
    # Process first few triangles to debug
    debug_triangles = []
    centroid = mesh.centroid
    
    for i, face in enumerate(mesh.faces[:5]):  # Just first 5 for debugging
        vertices = mesh.vertices[face]
        v1, v2, v3 = vertices
        
        # Calculate triangle properties
        triangle_center = (v1 + v2 + v3) / 3.0
        
        # Calculate normal (before panel conversion)
        edge1 = v2 - v1
        edge2 = v3 - v1
        normal_raw = np.cross(edge1, edge2)
        normal_raw = normal_raw / np.linalg.norm(normal_raw)
        
        # Ensure outward-pointing
        to_center = triangle_center - centroid
        if np.dot(normal_raw, to_center) < 0:
            normal_raw = -normal_raw
        
        print(f"\n🔺 Triangle {i}:")
        print(f"  Vertices:")
        print(f"    V1: [{v1[0]:.3f}, {v1[1]:.3f}, {v1[2]:.3f}]")
        print(f"    V2: [{v2[0]:.3f}, {v2[1]:.3f}, {v2[2]:.3f}]")
        print(f"    V3: [{v3[0]:.3f}, {v3[1]:.3f}, {v3[2]:.3f}]")
        print(f"  Center: [{triangle_center[0]:.3f}, {triangle_center[1]:.3f}, {triangle_center[2]:.3f}]")
        print(f"  Normal (raw): [{normal_raw[0]:.3f}, {normal_raw[1]:.3f}, {normal_raw[2]:.3f}]")
        
        # Convert to panel
        try:
            outward_hint = triangle_center + 0.1 * (triangle_center - centroid)
            panel = panel_from_triangle(v1, v2, v3, outward_hint)
            
            # Extract panel properties
            panel_normal = panel.basis[:, 2]  # Z-axis is normal
            panel_x = panel.basis[:, 0]      # X-axis (base direction)
            panel_y = panel.basis[:, 1]      # Y-axis (height direction)
            
            print(f"  Panel basis:")
            print(f"    X-axis: [{panel_x[0]:.3f}, {panel_x[1]:.3f}, {panel_x[2]:.3f}]")
            print(f"    Y-axis: [{panel_y[0]:.3f}, {panel_y[1]:.3f}, {panel_y[2]:.3f}]")
            print(f"    Z-axis (normal): [{panel_normal[0]:.3f}, {panel_normal[1]:.3f}, {panel_normal[2]:.3f}]")
            print(f"  Dimensions: L={panel.dims[0]:.3f}, W={panel.dims[1]:.3f}, sW={panel.dims[2]:.3f}")
            
            # Apply coordinate fix
            fixed_center, fixed_basis = apply_ksp_coordinate_fix(panel.center, panel.basis)
            fixed_normal = fixed_basis[:, 2]
            
            print(f"  After coordinate fix:")
            print(f"    Center: [{fixed_center[0]:.3f}, {fixed_center[1]:.3f}, {fixed_center[2]:.3f}]")
            print(f"    Normal: [{fixed_normal[0]:.3f}, {fixed_normal[1]:.3f}, {fixed_normal[2]:.3f}]")
            
            # Check if normal still points outward after fix
            to_center_fixed = fixed_center - centroid
            outward_after_fix = np.dot(fixed_normal, to_center_fixed) > 0
            print(f"    Still outward-pointing: {outward_after_fix}")
            
            debug_triangles.append({
                "index": i,
                "original_center": triangle_center.tolist(),
                "original_normal": normal_raw.tolist(),
                "panel_center": panel.center.tolist(),
                "panel_normal": panel_normal.tolist(),
                "fixed_center": fixed_center.tolist(),
                "fixed_normal": fixed_normal.tolist(),
                "outward_after_fix": outward_after_fix,
                "dimensions": panel.dims
            })
            
        except Exception as e:
            print(f"  ❌ Panel conversion failed: {e}")
    
    # Analyze overall patterns
    print(f"\n📊 PATTERN ANALYSIS")
    print("-" * 40)
    
    if debug_triangles:
        # Check if normals are consistently pointing outward
        outward_count = sum(1 for t in debug_triangles if t["outward_after_fix"])
        print(f"Triangles pointing outward after fix: {outward_count}/{len(debug_triangles)}")
        
        # Check normal distribution
        normals = np.array([t["fixed_normal"] for t in debug_triangles])
        mean_normal = np.mean(normals, axis=0)
        print(f"Mean normal direction: [{mean_normal[0]:.3f}, {mean_normal[1]:.3f}, {mean_normal[2]:.3f}]")
        
        # Check if normals are too similar (would indicate they're all pointing the same way)
        normal_similarities = []
        for i in range(len(debug_triangles)):
            for j in range(i+1, len(debug_triangles)):
                dot_product = np.dot(debug_triangles[i]["fixed_normal"], debug_triangles[j]["fixed_normal"])
                normal_similarities.append(abs(dot_product))
        
        if normal_similarities:
            mean_similarity = np.mean(normal_similarities)
            print(f"Mean normal similarity: {mean_similarity:.3f} (should be ~0.2-0.6 for icosahedron)")
            
            if mean_similarity > 0.8:
                print("⚠️ WARNING: Normals are too similar - may all be pointing same direction")
            elif mean_similarity < 0.1:
                print("⚠️ WARNING: Normals are too different - may be random")
            else:
                print("✅ Normal diversity looks reasonable for icosahedron")
    
    # Save debug data
    debug_report = {
        "mesh_info": {
            "vertices": len(mesh.vertices),
            "faces": len(mesh.faces),
            "centroid": mesh.centroid.tolist()
        },
        "debug_triangles": debug_triangles
    }
    
    debug_path = Path("output/triangle_orientation_debug.json")
    with open(debug_path, 'w') as f:
        json.dump(debug_report, f, indent=2)
    
    print(f"\n💾 Debug report saved to: {debug_path}")
    
    # Recommendations
    print(f"\n🎯 RECOMMENDATIONS")
    print("-" * 40)
    
    if debug_triangles:
        outward_ratio = outward_count / len(debug_triangles)
        
        if outward_ratio < 0.5:
            print("❌ MAJOR ISSUE: Most normals pointing inward after coordinate fix")
            print("   → Check coordinate fix logic")
            print("   → May need to invert Z-axis or adjust rotation")
        elif outward_ratio < 0.8:
            print("⚠️ ISSUE: Some normals pointing wrong direction")
            print("   → Check outward hint calculation")
            print("   → Verify triangle winding order")
        else:
            print("✅ Normal directions look correct")
        
        if len(debug_triangles) >= 3:
            mean_sim = np.mean(normal_similarities) if normal_similarities else 0
            if mean_sim > 0.8:
                print("❌ MAJOR ISSUE: All triangles have similar orientations")
                print("   → Basis calculation may be ignoring triangle geometry")
                print("   → Check panel_from_triangle logic")
            elif mean_sim < 0.1:
                print("⚠️ ISSUE: Triangle orientations too random")
                print("   → May indicate numerical instability")
            else:
                print("✅ Triangle orientation diversity looks good")
    
    return debug_report


if __name__ == "__main__":
    analyze_triangle_orientations()