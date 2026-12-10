# SlopForge Pipeline: OBJ → Craft File

## 🚀 Entry Points

### Option 1: High-Level API
```python
from core import convert_mesh_to_craft

result = convert_mesh_to_craft(
    input_path="icosahedron.obj",
    output_path="ship.craft",
    target_parts=100
)
```

### Option 2: CLI
```bash
python slopforge.py -i icosahedron.obj -o ship.craft --scale 1.0
```

### Option 3: Detailed Control
```python
from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.craft_writer import write_craft

options = ProcessingOptions(target_parts=100, verbose=True)
result = process_mesh_to_panels("icosahedron.obj", options)
write_craft(result.panels, "ship.craft")
```

---

## 📊 Detailed Pipeline Flow

### STEP 1: Mesh Loading
**File:** `core/importer.py`
**Function:** `load_mesh(input_path) → ImportedMesh`

```python
# Loads OBJ/STL using trimesh
mesh = trimesh.load_mesh(input_path)
# Validates and normalizes
if mesh.vertex_normals is None:
    mesh.fix_normals()
# Returns structured data
return ImportedMesh(mesh=mesh, centroid=centroid, scale=scale)
```

**Input:** `.obj/.stl` file  
**Output:** `ImportedMesh` dataclass with validated `trimesh.Trimesh`

---

### STEP 2: Mesh Processing Orchestration
**File:** `core/mesh_processor.py`
**Function:** `process_mesh_to_panels(input_path, options) → ProcessingResult`

This is the main intelligence hub that coordinates all processing steps.

#### 2A: Principal Component Analysis
**File:** `core/orientation.py`
**Function:** `pca_axes(vertices) → np.ndarray`

```python
# Find ship's principal axes (length, beam, height)
centered = vertices - vertices.mean(axis=0)
covariance = np.cov(centered.T)
eigenvals, eigenvecs = np.linalg.eigh(covariance)
```

**Purpose:** Establish consistent ship orientation for feature detection

#### 2B: Intelligent Decimation
**Method:** `trimesh.simplify_quadric_decimation()`

```python
target_faces = options.target_parts // 2  # Account for symmetry doubling
decimated = mesh.simplify_quadric_decimation(target_faces)
```

**Purpose:** Reduce polygon count while preserving shape quality

#### 2C: Ship Feature Detection  
**File:** `core/features.py`
**Function:** `detect_ship_features(mesh, axes) → FeatureEdges`

```python
# Detect crease edges based on dihedral angles
edge_angles = mesh.face_adjacency_angles
crease_edges = edges[edge_angles > crease_threshold]

# Classify as keel, sheer, or chine edges based on orientation
```

**Purpose:** Identify important ship features for intelligent panelization

#### 2D: Symmetry Plane Detection
**Logic:** Find the best-fit plane that splits the mesh into port/starboard

```python
# Project vertices onto beam axis, find median plane
beam_coords = vertices @ axes[:, 1]  # Project onto beam (Y) axis
median_y = np.median(beam_coords)
# Classify faces: centerline, port, starboard
```

**Purpose:** Enable bilateral symmetry in final craft

---

### STEP 3: Triangle → Panel Conversion
**File:** `core/tri_to_panel.py`
**Function:** `panel_from_triangle(vertices, outward_hint) → Panel`

This is the **geometric core** that converts each 3D triangle into a `Panel` object:

```python
def panel_from_triangle(vertices, outward_hint):
    # 1. Find triangle center
    center = vertices.mean(axis=0)
    
    # 2. Calculate edge lengths and find longest edge (base)
    edges = np.array([v1 - v0 for v0, v1 in edge_pairs])
    lengths = [np.linalg.norm(edge) for edge in edges]
    base_idx = np.argmax(lengths)
    
    # 3. Build right-handed coordinate system
    base_vector = edges[base_idx]
    x_axis = base_vector / np.linalg.norm(base_vector)  # X = base direction
    
    # 4. Calculate perpendicular height
    height_vector = apex - base_midpoint
    y_axis = height_vector / np.linalg.norm(height_vector)  # Y = height
    
    # 5. Compute normal (outward-facing)
    z_axis = np.cross(x_axis, y_axis)
    # Ensure outward orientation
    to_outward = outward_hint - center
    if np.dot(z_axis, to_outward) < 0:
        y_axis = -y_axis
        z_axis = np.cross(x_axis, y_axis)
    
    # 6. Calculate BD panel dimensions
    base_length = lengths[base_idx]
    height = np.linalg.norm(height_vector)
    left_length = distance(apex, base_start)
    right_length = distance(apex, base_end)
    
    return Panel(
        kind='scalene',
        center=center,
        basis=np.column_stack([x_axis, y_axis, z_axis]),
        dims=(base_length, left_length, right_length),  # Length, Width, ScaleneWidth
        vertices=vertices
    )
```

**Critical Features:**
- **Longest edge = base** (deterministic)
- **Right-handed coordinate system** (X=base, Y=height, Z=normal)
- **Outward-facing normals** (corrected vector calculation)
- **Always scalene type** (maximum flexibility)

---

### STEP 4: Panel Classification & Optimization

#### 4A: Smart Classification
**Logic:** Determine if panels can be merged or simplified

```python
# Check if triangle is effectively isosceles or square
if abs(left_length - right_length) < tolerance:
    # Isosceles: Width = scaleneWidth for visual consistency
    panel.dims = (base_length, left_length, left_length)

# Check for quad merging opportunities  
if two_triangles_form_rectangle():
    merge_into_square_panel()
```

#### 4B: Symmetry-Aware Quad Merging
**Function:** `merge_adjacent_panels(panels) → merged_panels`

```python
# Find triangular pairs that form rectangles
# Only merge within same symmetry region (port/starboard/centerline)
# Preserve feature edges (don't merge across keel/sheer/chines)
```

#### 4C: Bilateral Mirroring
```python
# Mirror port panels to create starboard
for panel in port_panels:
    mirrored = mirror_panel_across_centerline(panel)
    starboard_panels.append(mirrored)
```

---

### STEP 5: KSP Craft Generation
**File:** `core/craft_writer.py`
**Function:** `write_craft(panels, output_path) → None`

#### 5A: Coordinate System Fix
**File:** `core/coordinate_fix.py`
**Function:** `apply_ksp_coordinate_fix(position, basis)`

```python
# Empirically determined fix for KSP/BD panel alignment
rotation_fix = np.array([
    [np.cos(π/4), -np.sin(π/4), 0],  # +45° counter-rotation
    [np.sin(π/4),  np.cos(π/4), 0],
    [0,            0,           1]
])
z_flip = np.diag([1, 1, -1])  # Z-axis inversion
transform = rotation_fix @ z_flip

corrected_position = transform @ position
corrected_basis = transform @ basis
```

**Purpose:** Correct observed 45° rotation and Z-inversion in KSP

#### 5B: KSP Part Generation
For each panel, generate:

```python
PART
{
    part = BD.PanelArmorIsoTri          # Triangle part
    partID = {sequential_id}            # Unique part ID
    persistentId = {sequential_id}      # KSP persistent ID
    pos = {x},{y},{z}                   # World position (scaled & centered)
    attPos = 0,0,0                      # Attachment position
    attPos0 = 0,0,0                     # Original attachment position  
    rot = {x},{y},{z},{w}               # Quaternion rotation (from basis)
    attRot = 0,0,0,1                    # Attachment rotation
    attRot0 = 0,0,0,1                   # Original attachment rotation
    
    MODULE
    {
        name = BDAdjustableArmor
        Width = {width}                 # Left base segment
        scaleneWidth = {scalene_width}  # Right base segment  
        Length = {length}               # Base length
        scaleneTri = True               # Always use scalene mode
        stagingEnabled = True           # Fixed typo!
    }
    # ... other modules (HitpointTracker, etc.)
}
```

#### 5C: Dynamic Scaling & Centering
```python
# Calculate mesh bounds from all panel positions
mesh_extents = np.ptp([panel.center for panel in panels], axis=0)
mesh_centroid = np.mean([panel.center for panel in panels], axis=0)

# Scale positions relative to root part
scale_factor = 5.0  # Empirically determined
pos_x = (panel_center[0] - mesh_centroid[0]) * scale_factor
pos_y = (panel_center[1] - mesh_centroid[1]) * scale_factor + root_y_offset  
pos_z = (panel_center[2] - mesh_centroid[2]) * scale_factor
```

---

## 📁 File Interactions Summary

| Stage | Input Files | Processing Files | Output Files |
|-------|-------------|------------------|--------------|
| **Loading** | `model.obj` | `core/importer.py` | `ImportedMesh` object |
| **Processing** | `ImportedMesh` | `core/mesh_processor.py`<br/>`core/orientation.py`<br/>`core/features.py` | `ProcessingResult` |
| **Conversion** | Triangle faces | `core/tri_to_panel.py` | `Panel` objects |
| **Generation** | `Panel` list | `core/craft_writer.py`<br/>`core/coordinate_fix.py` | `ship.craft` |

## 🎯 Key Architectural Decisions

1. **Single Source of Truth:** `core/tri_to_panel.py` handles ALL triangle→panel conversion
2. **Coordinate Fix Separation:** KSP-specific transforms isolated in `core/coordinate_fix.py`
3. **Always Scalene:** Use `scaleneTri = True` for maximum BD panel flexibility
4. **Empirical Calibration:** 45° rotation + Z-flip based on KSP testing
5. **Intelligent Pipeline:** Decimation → Features → Symmetry → Optimization
6. **Clean Architecture:** Core modules (production) vs Tools (testing/debugging)

## ✅ Quality Assurance

- **Triangle Orientation:** All triangles point outward (fixed vector calculation)
- **Deterministic Geometry:** Longest edge always becomes base  
- **Bilateral Symmetry:** Automatic port/starboard mirroring
- **Part Optimization:** Quad merging + smart classification
- **KSP Compatibility:** Proper file format + coordinate system alignment