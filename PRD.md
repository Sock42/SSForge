# Design Notes

SlopForge started as a tool to convert real-world 3D models into playable KSP ships. The core idea: take an `.obj` or `.stl`, convert each triangle to a BD Armory armor panel with the correct position, rotation, and dimensions, and write a valid `.craft` file.

## Goals

- Load `.obj` / `.stl` files
- Filter triangles below a minimum area threshold
- Convert triangles to BD Armory armor panels (scalene, isosceles, square)
- Generate valid `.craft` files with proper part hierarchy
- Panel customization: thickness, material, dimensions
- Cross-platform CLI + standalone executables

## Non-goals

- Importing or modifying existing `.craft` files
- Importing `.mu` files or KSP part assets
- Texture/material transfer
- Launching KSP or managing save files

## Tech stack

| Layer | Library |
|-------|---------|
| Mesh processing | `trimesh`, `numpy`, `scipy` |
| Panel math | `pyquaternion` |
| Craft generation | `jinja2` |
| Web UI | `streamlit` |
| Packaging | `pyinstaller` |

## Architecture

The pipeline is: mesh load → triangle processing → panel conversion → craft file write.

The key insight that took a while to figure out: BD Armory panels need to be in raw Unity coordinate space (Z = outward normal, XY plane = panel surface) with no additional transforms. Any coordinate remapping or symmetry mirroring after the fact breaks orientations. See `ORIENTATION_LOCK_CONFIG.md`.

## Stretch goals (not yet implemented)

- In-app 3D preview
- Smart part linking (root → children hierarchy)
- GUI material selector
- Project presets / save-load
