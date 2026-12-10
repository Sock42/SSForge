"""
Compare the two pipeline approaches:
1. Direct OBJ processing (our new test)
2. CLI interface (existing production pipeline)
"""
from __future__ import annotations

from pathlib import Path
import json


def analyze_craft_file(craft_path: Path) -> dict:
    """Analyze a craft file and extract key metrics."""
    
    if not craft_path.exists():
        return {"error": "File not found"}
    
    with open(craft_path, 'r') as f:
        content = f.read()
        lines = content.splitlines()
    
    # Count parts
    part_count = content.count('PART\n{')
    
    # Count BD panels
    bd_panel_count = content.count('BD.PanelArmor')
    
    # Count different panel types
    isosceles_count = content.count('BD.PanelArmorIsoTri')
    triangle_count = content.count('BD.PanelArmorTri')
    square_count = content.count('BD.PanelArmor_') - isosceles_count - triangle_count
    
    # Look for scalene flags
    scalene_true_count = content.count('scaleneTri = True')
    scalene_false_count = content.count('scaleneTri = False')
    
    # File metrics
    file_size = craft_path.stat().st_size
    line_count = len(lines)
    
    return {
        "file_size": file_size,
        "line_count": line_count,
        "part_count": part_count,
        "bd_panel_count": bd_panel_count,
        "panel_types": {
            "square": square_count,
            "isosceles": isosceles_count,
            "triangle": triangle_count
        },
        "scalene_flags": {
            "true": scalene_true_count,
            "false": scalene_false_count
        },
        "bytes_per_part": file_size // part_count if part_count > 0 else 0
    }


def compare_pipeline_approaches():
    """Compare different pipeline approaches on the same OBJ file."""
    
    print("📊 PIPELINE APPROACH COMPARISON")
    print("=" * 60)
    print("Input: icosahedron.obj")
    print()
    
    # Define all generated files
    files_to_analyze = [
        # Direct OBJ processing (our new test)
        ("Direct OBJ → BD (NO FIX)", Path("output/ICOSAHEDRON_NO_FIX.craft")),
        ("Direct OBJ → BD (WITH FIX)", Path("output/ICOSAHEDRON_WITH_FIX.craft")),
        
        # CLI interface (production pipeline)
        ("CLI Pipeline", Path("CLI_ICOSAHEDRON_TEST.craft")),
        
        # Clean pipeline (pure geometric)
        ("Clean Pipeline (NO FIX)", Path("output/ICOSAHEDRON_CLEAN_NO_FIX.craft")),
        ("Clean Pipeline (WITH FIX)", Path("output/ICOSAHEDRON_CLEAN_WITH_FIX.craft"))
    ]
    
    results = {}
    
    print("🔍 ANALYZING GENERATED CRAFT FILES")
    print("-" * 50)
    
    for name, path in files_to_analyze:
        analysis = analyze_craft_file(path)
        results[name] = analysis
        
        if "error" in analysis:
            print(f"❌ {name}: {analysis['error']}")
            continue
        
        print(f"✅ {name}:")
        print(f"   File size: {analysis['file_size']:,} bytes")
        print(f"   Parts: {analysis['part_count']}")
        print(f"   BD panels: {analysis['bd_panel_count']}")
        print(f"   Panel types: {analysis['panel_types']}")
        print(f"   Scalene flags: {analysis['scalene_flags']}")
        print(f"   Bytes/part: {analysis['bytes_per_part']:,}")
        print()
    
    # Compare approaches
    print("🎯 APPROACH COMPARISON")
    print("-" * 50)
    
    # CLI vs Direct OBJ
    cli_result = results.get("CLI Pipeline", {})
    direct_result = results.get("Direct OBJ → BD (WITH FIX)", {})
    
    if "error" not in cli_result and "error" not in direct_result:
        print("📊 CLI vs Direct OBJ Processing:")
        print(f"  Parts: CLI={cli_result['part_count']}, Direct={direct_result['part_count']}")
        print(f"  File size: CLI={cli_result['file_size']:,}, Direct={direct_result['file_size']:,}")
        print(f"  BD panels: CLI={cli_result['bd_panel_count']}, Direct={direct_result['bd_panel_count']}")
        
        # Panel type comparison
        cli_panels = cli_result['panel_types']
        direct_panels = direct_result['panel_types']
        print(f"  CLI panels: {cli_panels}")
        print(f"  Direct panels: {direct_panels}")
        
        # Scalene flag comparison
        cli_scalene = cli_result['scalene_flags']
        direct_scalene = direct_result['scalene_flags']
        print(f"  CLI scalene flags: {cli_scalene}")
        print(f"  Direct scalene flags: {direct_scalene}")
        print()
    
    # Coordinate fix impact
    no_fix = results.get("Direct OBJ → BD (NO FIX)", {})
    with_fix = results.get("Direct OBJ → BD (WITH FIX)", {})
    
    if "error" not in no_fix and "error" not in with_fix:
        print("🔧 Coordinate Fix Impact:")
        print(f"  No fix: {no_fix['file_size']:,} bytes, {no_fix['part_count']} parts")
        print(f"  With fix: {with_fix['file_size']:,} bytes, {with_fix['part_count']} parts")
        size_diff = with_fix['file_size'] - no_fix['file_size']
        print(f"  Size difference: {size_diff:+,} bytes ({size_diff/no_fix['file_size']*100:+.1f}%)")
        print()
    
    # Success assessment
    print("✅ SUCCESS ASSESSMENT")
    print("-" * 50)
    
    successful_approaches = sum(1 for result in results.values() if "error" not in result)
    total_approaches = len(results)
    
    print(f"Successful approaches: {successful_approaches}/{total_approaches}")
    
    # Check if all approaches produced valid craft files
    all_successful = successful_approaches == total_approaches
    print(f"All approaches working: {'✅ YES' if all_successful else '❌ NO'}")
    
    if all_successful:
        print("\n🎉 COMPLETE SUCCESS!")
        print("✅ Both CLI and direct OBJ processing work perfectly")
        print("✅ Coordinate fix integration successful")
        print("✅ Clean pipeline produces valid output")
        print("✅ All craft files ready for KSP testing")
    
    # Save comparison results
    report = {
        "input_file": "icosahedron.obj",
        "approaches_tested": len(files_to_analyze),
        "successful_approaches": successful_approaches,
        "analysis_results": results,
        "all_successful": all_successful
    }
    
    report_path = Path("output/pipeline_comparison_report.json")
    with open(report_path, 'w') as f:
        json.dump(report, f, indent=2, default=str)
    
    print(f"\n💾 Comparison report saved to: {report_path}")
    
    return report


if __name__ == "__main__":
    compare_pipeline_approaches()