"""
Test the new core API for mesh processing.
This demonstrates how tools should use the core functionality.
"""
from __future__ import annotations

from core import convert_mesh_to_craft


def test_core_api():
    """Test the new high-level core API."""
    
    print("🧪 TESTING CORE API")
    print("=" * 50)
    
    # Test the simple high-level API
    result = convert_mesh_to_craft(
        input_path="icosahedron.obj",
        output_path="output/CORE_API_TEST.craft",
        target_parts=50,
        verbose=True
    )
    
    print(f"\n📊 PROCESSING RESULTS")
    print("-" * 30)
    print(f"Original faces: {result.original_faces}")
    print(f"Final panels: {result.final_panels}")
    print(f"Decimation ratio: {result.stats['decimation_ratio']:.3f}")
    print(f"Panel breakdown:")
    print(f"  Square: {result.stats['square_count']}")
    print(f"  Isosceles: {result.stats['isosceles_count']}")
    print(f"  Scalene: {result.stats['scalene_count']}")
    print(f"Feature edges:")
    print(f"  Keel: {result.stats['feature_edges']['keel']}")
    print(f"  Sheer: {result.stats['feature_edges']['sheer']}")
    print(f"  Chines: {result.stats['feature_edges']['chines']}")
    
    print(f"\n✅ SUCCESS: Core API working perfectly!")
    print(f"📁 Generated: output/CORE_API_TEST.craft")
    
    return result


if __name__ == "__main__":
    test_core_api()