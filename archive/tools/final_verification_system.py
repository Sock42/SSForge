"""
Final, robust verification system for triangle → BD panel conversion.
Tests the DIRECT relationship with clear pass/fail criteria.
"""
from __future__ import annotations

import numpy as np
from pathlib import Path
from typing import List, Tuple, Dict
import json

from core.tri_to_panel import panel_from_triangle
from core.craft_writer import write_craft
from tools.verify_craft import parse_craft, _parse_vector as parse_vec


class TriangleVerificationTest:
    """A single triangle verification test case."""
    
    def __init__(self, name: str, vertices: np.ndarray, tolerance: float = 1e-6):
        self.name = name
        self.vertices = vertices  # (3, 3) array
        self.tolerance = tolerance
        self.results = {}
    
    def run_conversion_test(self) -> bool:
        """Test triangle → panel conversion."""
        
        v1, v2, v3 = self.vertices
        triangle_center = (v1 + v2 + v3) / 3.0
        
        # Convert to panel
        panel = panel_from_triangle(v1, v2, v3, triangle_center)
        
        # Calculate expected properties
        expected_center = triangle_center
        
        # Find longest edge and calculate dimensions
        edges = [v2 - v1, v3 - v2, v1 - v3]
        edge_lengths = [np.linalg.norm(edge) for edge in edges]
        max_idx = np.argmax(edge_lengths)
        base_length = edge_lengths[max_idx]
        
        # Calculate height
        if max_idx == 0:  # v1-v2 is base
            base_start, base_end, apex = v1, v2, v3
        elif max_idx == 1:  # v2-v3 is base
            base_start, base_end, apex = v2, v3, v1
        else:  # v3-v1 is base
            base_start, base_end, apex = v3, v1, v2
        
        base_vec = base_end - base_start
        base_unit = base_vec / np.linalg.norm(base_vec)
        apex_to_base_start = apex - base_start
        projection_length = np.dot(apex_to_base_start, base_unit)
        projection_point = base_start + projection_length * base_unit
        height_vec = apex - projection_point
        expected_height = np.linalg.norm(height_vec)
        
        left_segment = max(0, projection_length)
        right_segment = max(0, base_length - projection_length)
        
        # Verify results
        center_ok = np.allclose(panel.center, expected_center, atol=self.tolerance)
        height_ok = abs(panel.dims[0] - expected_height) < self.tolerance
        width_ok = abs(panel.dims[1] - left_segment) < self.tolerance
        scalene_width_ok = abs(panel.dims[2] - right_segment) < self.tolerance
        kind_ok = panel.kind == 'scalene'
        
        self.results['conversion'] = {
            'passed': center_ok and height_ok and width_ok and scalene_width_ok and kind_ok,
            'panel': panel,
            'expected_center': expected_center.tolist(),
            'expected_height': expected_height,
            'expected_left': left_segment,
            'expected_right': right_segment,
            'checks': {
                'center': center_ok,
                'height': height_ok,
                'width': width_ok,
                'scalene_width': scalene_width_ok,
                'kind': kind_ok
            }
        }
        
        return self.results['conversion']['passed']
    
    def run_craft_test(self, coordinate_fix: bool = False) -> bool:
        """Test panel → craft file accuracy."""
        
        if 'conversion' not in self.results:
            raise ValueError("Must run conversion test first")
        
        panel = self.results['conversion']['panel']
        
        # Generate craft file
        craft_path = Path(f"output/TEST_{self.name}_{'WITH' if coordinate_fix else 'NO'}_FIX.craft")
        write_craft([panel], craft_path, apply_ksp_fix=coordinate_fix, 
                   apply_centering=False, apply_mapping=False)
        
        # Parse and verify
        craft = parse_craft(craft_path)
        parts = [n for n in craft.root.children if n.name == 'PART']
        panel_parts = [p for p in parts if p.kv.get('part', [None])[0] and 'BD.PanelArmor' in p.kv.get('part', [None])[0]]
        
        if len(panel_parts) != 1:
            self.results[f'craft_{coordinate_fix}'] = {
                'passed': False,
                'error': f"Expected 1 panel part, found {len(panel_parts)}"
            }
            return False
        
        part = panel_parts[0]
        
        # Find BDAdjustableArmor module
        armor_modules = [m for m in part.children if m.name == 'MODULE' and 
                        m.kv.get('name', [None])[0] == 'BDAdjustableArmor']
        
        if not armor_modules:
            self.results[f'craft_{coordinate_fix}'] = {
                'passed': False,
                'error': "No BDAdjustableArmor module found"
            }
            return False
        
        module = armor_modules[0]
        
        # Extract dimensions
        craft_length = float(module.kv.get('Length', [0])[0])
        craft_width = float(module.kv.get('Width', [0])[0])
        craft_scalene_width = float(module.kv.get('scaleneWidth', [0])[0])
        craft_scalene_tri = module.kv.get('scaleneTri', [None])[0]
        
        # Verify
        length_ok = abs(craft_length - panel.dims[0]) < self.tolerance
        width_ok = abs(craft_width - panel.dims[1]) < self.tolerance
        scalene_width_ok = abs(craft_scalene_width - panel.dims[2]) < self.tolerance
        scalene_tri_ok = craft_scalene_tri == "True"
        
        passed = length_ok and width_ok and scalene_width_ok and scalene_tri_ok
        
        self.results[f'craft_{coordinate_fix}'] = {
            'passed': passed,
            'craft_path': str(craft_path),
            'craft_dims': [craft_length, craft_width, craft_scalene_width],
            'expected_dims': list(panel.dims),
            'craft_scalene_tri': craft_scalene_tri,
            'checks': {
                'length': length_ok,
                'width': width_ok,
                'scalene_width': scalene_width_ok,
                'scalene_tri': scalene_tri_ok
            }
        }
        
        return passed


def create_verification_test_suite() -> List[TriangleVerificationTest]:
    """Create comprehensive test suite."""
    
    tests = []
    
    # 1. Perfect equilateral triangle
    tests.append(TriangleVerificationTest(
        "equilateral",
        np.array([
            [0.0, 1.732, 0.0],
            [-1.0, 0.0, 0.0],
            [1.0, 0.0, 0.0]
        ])
    ))
    
    # 2. Simple right triangle
    tests.append(TriangleVerificationTest(
        "right_triangle",
        np.array([
            [0.0, 0.0, 0.0],
            [3.0, 0.0, 0.0],
            [0.0, 4.0, 0.0]
        ])
    ))
    
    # 3. Isosceles triangle
    tests.append(TriangleVerificationTest(
        "isosceles",
        np.array([
            [0.0, 2.0, 0.0],
            [-1.5, 0.0, 0.0],
            [1.5, 0.0, 0.0]
        ])
    ))
    
    # 4. Scalene triangle
    tests.append(TriangleVerificationTest(
        "scalene",
        np.array([
            [1.0, 3.0, 0.0],
            [-2.0, 0.0, 0.0],
            [4.0, 0.0, 0.0]
        ])
    ))
    
    return tests


def run_final_verification():
    """Run final verification system."""
    
    print("🎯 FINAL TRIANGLE → BD PANEL VERIFICATION SYSTEM")
    print("=" * 70)
    
    tests = create_verification_test_suite()
    
    print(f"📋 Running {len(tests)} verification tests:")
    for test in tests:
        print(f"  • {test.name}")
    print()
    
    # Phase 1: Triangle → Panel conversion tests
    print("🔄 PHASE 1: Triangle → Panel Conversion")
    print("-" * 50)
    
    conversion_results = []
    for test in tests:
        passed = test.run_conversion_test()
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status} {test.name}")
        conversion_results.append(passed)
        
        if not passed:
            checks = test.results['conversion']['checks']
            print(f"  Failed checks: {[k for k, v in checks.items() if not v]}")
    
    conversion_pass_rate = sum(conversion_results) / len(conversion_results)
    print(f"\n📊 Conversion pass rate: {conversion_pass_rate:.1%}")
    
    # Phase 2: Craft file tests (without coordinate fix)
    print(f"\n🔄 PHASE 2: Panel → Craft File (No Coordinate Fix)")
    print("-" * 50)
    
    craft_no_fix_results = []
    for test in tests:
        passed = test.run_craft_test(coordinate_fix=False)
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status} {test.name}")
        craft_no_fix_results.append(passed)
        
        if not passed:
            result = test.results['craft_False']
            if 'error' in result:
                print(f"  Error: {result['error']}")
            else:
                checks = result['checks']
                print(f"  Failed checks: {[k for k, v in checks.items() if not v]}")
    
    craft_no_fix_pass_rate = sum(craft_no_fix_results) / len(craft_no_fix_results)
    print(f"\n📊 Craft (no fix) pass rate: {craft_no_fix_pass_rate:.1%}")
    
    # Phase 3: Craft file tests (with coordinate fix)
    print(f"\n🔄 PHASE 3: Panel → Craft File (With Coordinate Fix)")
    print("-" * 50)
    
    craft_fix_results = []
    for test in tests:
        passed = test.run_craft_test(coordinate_fix=True)
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status} {test.name}")
        craft_fix_results.append(passed)
        
        if not passed:
            result = test.results['craft_True']
            if 'error' in result:
                print(f"  Error: {result['error']}")
            else:
                checks = result['checks']
                print(f"  Failed checks: {[k for k, v in checks.items() if not v]}")
    
    craft_fix_pass_rate = sum(craft_fix_results) / len(craft_fix_results)
    print(f"\n📊 Craft (with fix) pass rate: {craft_fix_pass_rate:.1%}")
    
    # Final summary
    print(f"\n🎯 FINAL VERIFICATION SUMMARY")
    print("=" * 50)
    print(f"Triangle → Panel conversion: {conversion_pass_rate:.1%}")
    print(f"Panel → Craft (no fix):      {craft_no_fix_pass_rate:.1%}")
    print(f"Panel → Craft (with fix):    {craft_fix_pass_rate:.1%}")
    
    overall_pass_rate = (conversion_pass_rate + craft_no_fix_pass_rate + craft_fix_pass_rate) / 3
    print(f"Overall system accuracy:     {overall_pass_rate:.1%}")
    
    if overall_pass_rate == 1.0:
        print(f"\n🚀 SUCCESS: All tests passed!")
        print(f"✅ Triangle → BD Panel conversion is PERFECT")
        print(f"✅ Ready for production use with any triangle model")
    elif overall_pass_rate >= 0.9:
        print(f"\n✅ GOOD: System is highly accurate")
        print(f"⚠️ Minor issues in {100 * (1 - overall_pass_rate):.1f}% of tests")
    else:
        print(f"\n⚠️ WARNING: System needs improvement")
        print(f"❌ {100 * (1 - overall_pass_rate):.1f}% of tests failed")
    
    # Save minimal report (avoid JSON serialization issues)
    summary = {
        "conversion_pass_rate": conversion_pass_rate,
        "craft_no_fix_pass_rate": craft_no_fix_pass_rate,
        "craft_fix_pass_rate": craft_fix_pass_rate,
        "overall_pass_rate": overall_pass_rate,
        "test_count": len(tests)
    }
    
    report_path = Path("output/final_verification_summary.json")
    with open(report_path, 'w') as f:
        json.dump(summary, f, indent=2)
    
    print(f"\n💾 Summary saved to: {report_path}")
    
    return summary


if __name__ == "__main__":
    run_final_verification()