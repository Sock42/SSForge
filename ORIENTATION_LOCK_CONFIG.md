# Orientation Configuration

This documents the exact settings that produce correct panel orientations. If you're changing anything related to normals, coordinate transforms, or panel basis construction, read this first.

## Settings that must not change

### Triangle normal calculation (`core/tri_to_panel.py`)

```python
edge1 = v2 - v1
edge2 = v3 - v1
triangle_normal = np.cross(edge1, edge2)  # right-hand rule

if np.dot(triangle_normal, to_outward) < 0:
    triangle_normal = -triangle_normal

x_axis = longest_edge_direction  # projected perpendicular to normal
y_axis = np.cross(triangle_normal, x_axis)
z_axis = triangle_normal  # outward normal
```

### Coordinate transforms (`core/coordinate_fix.py`)

```python
def should_apply_ksp_fix() -> bool:
    return False  # must stay False
```

### Craft writer (`core/craft_writer.py`)

```python
apply_mapping: bool = False   # must stay False
apply_ksp_fix: bool = False   # must stay False
```

### Panel frame config (`tools/panel_frame.json`)

```json
{
  "S": [[1,0,0], [0,1,0], [0,0,1]],  // identity matrix — no transforms
  "Q_post": [0,0,0,1]                // no post-rotation
}
```

### Mesh processing (`core/mesh_processor.py`)

```python
apply_symmetry: bool = False  # symmetry mirroring corrupts basis orientation
```

## Why these matter

The coordinate system is raw Unity space: Z-axis is the outward normal, panels lie in the XY plane. Any transforms on top of this (S matrix, KSP fix, symmetry mirroring) break that relationship and produce wrong orientations.

This was figured out empirically — it's not obvious from the BD Armory docs.

## What's safe to change

Panel and position scaling won't affect orientations:

```python
# In craft_writer.py — fine to adjust
out_length = float(in_length) * 3.8
out_width = float(in_width) * 4.4
out_scalene_width = float(in_scalene_width) * 4.4
```

Armor thickness, material type, root offsets — all safe.

## Verifying orientations

Generate an icosahedron and check that all panels face outward from the center:

```bash
python slopforge.py -i examples/cube.obj -s 0.1 -o test.craft
```

Compare against a known-good reference file if you have one from a previous working build.
