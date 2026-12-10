#!/usr/bin/env python3
"""
Orientation Validation Tool

This script validates that orientation settings haven't been broken.
Run this before any changes to verify orientations are preserved.
"""
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.coordinate_fix import should_apply_ksp_fix
from core.mesh_processor import ProcessingOptions

def validate_orientation_config():
    """Validate critical orientation settings."""
    issues = []
    
    # Check coordinate fix is disabled
    if should_apply_ksp_fix():
        issues.append("❌ CRITICAL: should_apply_ksp_fix() returns True - WILL BREAK ORIENTATIONS!")
    else:
        print("✅ Coordinate fix disabled: should_apply_ksp_fix() = False")
    
    # Check symmetry is disabled
    options = ProcessingOptions()
    if options.apply_symmetry:
        issues.append("❌ CRITICAL: apply_symmetry is True - WILL BREAK ORIENTATIONS!")
    else:
        print("✅ Symmetry disabled: apply_symmetry = False")
    
    # Check panel frame config
    try:
        import json
        from pathlib import Path
        config_path = Path("tools/panel_frame.json")
        if config_path.exists():
            with open(config_path) as f:
                cfg = json.load(f)
            
            # Check S matrix is identity
            S = cfg.get('S', [])
            identity = [[1,0,0], [0,1,0], [0,0,1]]
            if S != identity:
                issues.append(f"❌ CRITICAL: S matrix is not identity - WILL BREAK ORIENTATIONS!\nFound: {S}\nExpected: {identity}")
            else:
                print("✅ S matrix is identity (no coordinate transforms)")
            
            # Check Q_post is no rotation
            Q_post = cfg.get('Q_post', [])
            no_rotation = [0,0,0,1]
            if Q_post != no_rotation:
                issues.append(f"❌ WARNING: Q_post is not identity - may affect orientations\nFound: {Q_post}\nExpected: {no_rotation}")
            else:
                print("✅ Q_post is identity (no post-rotation)")
        else:
            issues.append("❌ WARNING: panel_frame.json not found")
    except Exception as e:
        issues.append(f"❌ ERROR checking panel_frame.json: {e}")
    
    # Summary
    if issues:
        print("\n" + "="*60)
        print("🚨 ORIENTATION VALIDATION FAILED! 🚨")
        print("="*60)
        for issue in issues:
            print(issue)
        print("\nSee ORIENTATION_LOCK_CONFIG.md for correct settings")
        return False
    else:
        print("\n" + "="*60)
        print("✅ ORIENTATION VALIDATION PASSED! ✅")
        print("="*60)
        print("All critical settings are correct for perfect orientations")
        return True

if __name__ == "__main__":
    success = validate_orientation_config()
    sys.exit(0 if success else 1)