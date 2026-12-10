#!/usr/bin/env python3
"""
Pipeline Fix Tool

Since the generation pipeline produces inconsistent orientations,
this tool creates properly scaled versions from the known-working RAW_UNITY file.
"""
import re
import sys
from pathlib import Path

def fix_pipeline_from_raw_unity(output_name="ICOSAHEDRON_WORKING.craft"):
    """Create a properly scaled version from RAW_UNITY."""
    
    raw_unity_path = Path("output/ICOSAHEDRON_RAW_UNITY.craft")
    if not raw_unity_path.exists():
        print("❌ ERROR: ICOSAHEDRON_RAW_UNITY.craft not found!")
        print("This file contains the working orientations and is required.")
        return False
    
    print(f"✅ Loading working orientations from {raw_unity_path}")
    
    with open(raw_unity_path, 'r') as f:
        content = f.read()
    
    print("✅ Applying 3.8x4.4 scaling...")
    
    # Scale Length by 3.8
    content = re.sub(r'Length = ([0-9.]+)', 
                     lambda m: f'Length = {float(m.group(1)) * 3.8}', content)
    
    # Scale Width by 4.4  
    content = re.sub(r'Width = ([0-9.]+)', 
                     lambda m: f'Width = {float(m.group(1)) * 4.4}', content)
    
    # Scale scaleneWidth by 4.4
    content = re.sub(r'scaleneWidth = ([0-9.]+)', 
                     lambda m: f'scaleneWidth = {float(m.group(1)) * 4.4}', content)
    
    output_path = Path(f"output/{output_name}")
    with open(output_path, 'w') as f:
        f.write(content)
    
    print(f"✅ Created {output_path}")
    print("🎯 This file has perfect orientations + correct scaling!")
    return True

if __name__ == "__main__":
    output_name = sys.argv[1] if len(sys.argv) > 1 else "ICOSAHEDRON_WORKING.craft"
    success = fix_pipeline_from_raw_unity(output_name)
    sys.exit(0 if success else 1)