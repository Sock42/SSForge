# SlopForge

Converts 3D mesh files (.obj/.stl) into KSP craft files using BD Armory armor panels. Point it at a mesh, pick a detail level, get a `.craft` file you can drop straight into KSP.

Tested on destroyer hulls, tanks, APCs, and simple test geometry. Panels load with correct positions, orientations, and dimensions.

## Quick Start

### Option 1: Standalone executable

Download the latest release for your platform from the [Releases page](../../releases), unzip, and run:

```bash
./slopforge -i your_model.obj -s 0.1 -o output.craft
```

### Option 2: From source

```bash
pip install -r requirements.txt
python slopforge.py -i your_model.obj -s 0.1 -o output.craft
```

## Usage

```bash
python slopforge.py -i <input> -s <min_area> -o <output> [--scale <factor>]
```

| Parameter | Description |
|-----------|-------------|
| `-i` | Input OBJ or STL file |
| `-s` | Minimum triangle area — smaller = more detail, more parts |
| `-o` | Output craft filename |
| `--scale` | Scale multiplier (default: 1.0) |
| `--armor-thickness` | Plate thickness in mm (default: 25). Drives BD's visual thickness and the flush offset |
| `--no-flush` | Legacy placement (panel mid-plane on the mesh surface). See below |
| `--no-trim-sharp` | Disable sharp-crease trimming. See below |
| `--rects {off,pairs,auto}` | Square panels: `pairs` merges exact-rectangle triangle pairs; `auto` re-tessellates every flat region as the largest rectangle plus slivers. See below |
| `--mirror {off,auto,x,y,z}` | Mirror a half-model across its cut plane before converting (`auto` detects the plane from the open boundary). `--mirror-at` sets the plane position explicitly |
| `--up`, `--forward` | Which model axes are up and forward (default `+z`, `+y`); the model is rotated to SlopForge's frame first. Blender's default OBJ export is `--up +y --forward -z` |
| `--mirror-keep {+,-}` | Slice a full model at the mirror plane first and keep that side, then mirror it: a symmetric hull from one side of an asymmetric model. Plane defaults to the middle |
| `--rect-min-fraction` | `auto`: only decompose a region if its largest rectangle covers at least this share of it (default 0.5) |
| `--rails` | Turn loose edges (lines) in an OBJ into runs of square plates: railings, slat armour. See below |
| `--rail-length`, `--rail-gap`, `--rail-width` | Rail plate length along the line (m, default 0.5), gap fraction between plates (0 = continuous, 0.5 = slats), plate width (m, default 0.25) |
| `--rail-thickness`, `--rail-roll`, `--rail-anchor` | Rail plate thickness in mm (default: the hull's), roll about the rail in degrees, and `inside` (default: the line is the plate's outer edge) or `center` |

### Detail level reference

| `-s` value | Parts | Good for |
|------------|-------|----------|
| `0.01` | Very many | Small, intricate models |
| `0.05` | Many | Standard detailed models |
| `0.1` | Moderate | Most models, start here |
| `0.2` | Few | Large models where part count matters |

### Scale reference

| `--scale` | Result |
|-----------|--------|
| `0.5` | Half size |
| `1.0` | Original (default) |
| `2.0` | Double |
| `5.0` | 5x — capital ships, big structures |

### Flush panel placement

A mesh has zero thickness but a BD armor plate does not, and BD centres the plate on the part origin. If the part origin sits on the mesh surface, half the plate sticks out past it, and where two panels meet at a crease their outer faces pull apart into a visible wedge.

By default SlopForge pushes every panel inward by half the plate thickness so the panel's **outer** face lies on the mesh surface and the mesh vertices are the panel's outer corners. Adjacent panels then meet cleanly at creases. The offset is derived from `--armor-thickness`, so changing the thickness keeps things flush automatically, and it is not affected by `--scale` (the mesh scales, the plate doesn't).

Pass `--no-flush` to get the old centred placement.

### Sharp creases

Flush placement is exact for creases of 90° and gentler. Sharper than that, a plate's square-cut inner corner would poke through its neighbour's outer face by `t·cos(φ)`, where φ is the crease's interior angle. So by default SlopForge trims plates that meet at a convex crease sharper than 90°: the larger plate is set back `t/tan(φ)` so its inner corner lands on the neighbour's outer face, and the smaller plate is set back `t/sin(φ)` so its end tucks underneath. The result is a lap joint: nothing pokes through, and the knife-edge becomes a flat exactly one plate thick. For 25 mm plate at a 30° tip that's a 43 mm and 50 mm set-back, so hull triangles barely change.

The set-back also applies to any coplanar face that only touches the crease at a corner (the other half of a quad, say); otherwise that corner would still run out to the mesh vertex and poke through. Clipping a corner off a triangle leaves a quad, which becomes two panels, so expect a handful of extra parts on models with sharp creases. The conversion log reports how many.

Trimming is a vertex adjustment before panel conversion; the area filter is applied to the untrimmed triangle, and creases are only trimmed when both neighbouring faces survive the filter. Set-backs are capped at 40% of a triangle's altitude so tiny triangles can't invert. `--no-trim-sharp` turns it off; it is also off automatically with `--no-flush`, since the geometry assumes flush placement.

### Mirroring (`--mirror`)

For a model that is one half of a symmetric hull (a ship modelled port side only, say), `--mirror auto` reflects the mesh across its cut plane and welds the seam before anything else runs. That matters more than just doubling the parts: the crease trim then sees the keel as a proper crease across the centreline, rectangles can span it, and every positional edit from the editor (delete, flip, panel, merge...) is reflected so a fix on one side applies to both. The plane is detected as the bounding-box face that the most open-boundary vertices lie on; vertices within 2 cm of it are snapped onto it so the halves meet exactly, and any faces lying in the plane (a closing cap) are dropped rather than ending up back-to-back inside the hull. Name the axis (`--mirror y`) and optionally `--mirror-at 0` if detection picks the wrong plane. In the editor it's the *Mirror half-model* dropdown, which reports the plane it used.

A full model can be sliced first: `--mirror x --mirror-keep +` (or the *Slice: keep the + side* option under the dropdown) cuts the mesh at the plane (default: the middle of the model along that axis, or `--mirror-at`), keeps that side, and mirrors it. Faces crossing the plane are clipped exactly, so the cut edge lies in the plane and welds cleanly. After the weld, every flat region that straddles the plane is re-triangulated from its outer boundary, so the cut leaves no seam down the middle of a deck or bottom plate (Blender's mirror-and-merge, applied to faces as well as vertices). Creases that genuinely meet at the plane, like a V-bottom at the keel, are separate regions and keep their edge. `mirror_dissolve=False` in `ProcessingOptions` turns it off.

**Symmetry in KSP.** A mirrored model's plates are written as KSP mirror-symmetry pairs: each plate and its reflection name each other (`sym =`, `symMethod = Mirror`, exactly what the SPH writes), so they move and edit together there. Plates that span the plane are their own mirror image and stand alone, as do the pieces of a flat region re-triangulated across the seam where the triangulation didn't come out symmetric. The SPH's mirror symmetry works across its left-right axis, which is the model's X; a model mirrored across Y or Z still gets its pairs linked, but dragging one in the SPH may not mirror the other the way you expect, so orient the model with the dropdowns so its beam runs along X.

### Railings and slat armour (`--rails`)

Loose edges in an OBJ (in Blender, an extruded vertex or any edge with no face; they export as `l` lines) each become a run of equal square plates. The run is split into slots of about `--rail-length`; `--rail-gap` leaves part of each slot empty, so 0 gives a continuous railing and 0.5 spaced slats. By default (`--rail-anchor inside`) the line you draw is the plate's **outer edge**: the plate reaches `--rail-width` from it toward the model and its thickness goes inward, so nothing sticks out past the line and runs meeting at a corner sit flush. Draw a deck railing's line along its top, not at the deck edge. `--rail-anchor center` puts the plate across the line instead. At roll 0 the plates stand as upright as the rail allows; `--rail-roll 90` lays them flat (a rail off a level deck then continues the deck). Rail thickness defaults to the hull's. Rails follow the model's orientation and mirroring, and mirrored rails are linked pairs like any other plate. STL can't store lines, so this is OBJ only; the editor tells you when a model has lines and Railings is off.

### Square panels (`--rects`)

Off by default, because triangular panels can be painted individually and merging loses that.

`--rects auto` re-tessellates flat regions. Connected faces that are truly coplanar (within about 1° and 1 mm, so every crease splits a region) are grouped, and each region is replaced by its largest inscribed rectangle, aligned to the region's longest edge, plus triangles for the leftovers. A hull front modelled as three triangles becomes one square panel and two edge slivers; an L-shaped deck becomes two squares and nothing else. Rectangles are square to the hull by default: aligned with the mesh's principal axes or the plate's own longest edge. Any other direction is only used if its rectangle is at least 25% bigger (`TILT_ADVANTAGE` in `core/rect_decompose.py`), so a plate never comes out on a diagonal for a marginal gain. Where a region already contains triangle pairs that form exact rectangles, the decomposition is only used if it needs no more parts than those pairs would, so Auto doesn't throw away squares that Pairs would have found. Up to three rectangles are carved per region, a region is left alone unless the first rectangle covers `--rect-min-fraction` of it (default 50%), and the result may not add more than two parts. It runs after sharp-crease trimming on the clipped outlines, so rectangles never poke through neighbours. The slivers put extra vertices on shared edges (T-junctions), which BD doesn't care about.

`--rects pairs` (or `--merge-rects`) is the conservative version: any two adjacent coplanar triangles whose union is an exact rectangle (equal diagonals with the same midpoint) become one rectangular `BD.PanelArmor` part instead of two triangles. Parallelograms, trapezoids and neighbouring triangles across a grid line are rejected, so only true rectangles qualify; on a curved hull that's few, on decks, tank hulls and buildings it's most of the model. Faces on sharp creases are excluded (they're being clipped).

The square panel's in-game frame was calibrated against BD in KSP 1.12.5: Width and Length are the full side lengths, and the plate's centre sits a constant 1.0 m from the part's pivot along its local Z regardless of size (a 2 m stock model with its origin on one edge, scaled about its centre). The writer compensates. If a future BD version changes this, `tools/square_calibration.py` generates probe crafts (`--tiles` is the quickest) and the numbers live in `SQUARE_CALIBRATION` at the top of `core/craft_writer.py`.

Two things to know: features in the model thinner than one plate thickness (fins, thin wings) will have plates from both sides overlapping, and if a model has a visible interior the wedges show up there instead. Neither is avoidable with a fixed-thickness plate.

### Examples

```bash
# Basic conversion
python slopforge.py -i ship.obj -s 0.1 -o ship.craft

# High detail tank
python slopforge.py -i tank.obj -s 0.05 --scale 2.0 -o tank.craft

# Large carrier, fewer parts
python slopforge.py -i carrier.obj -s 0.3 --scale 5.0 -o carrier.craft

# Thicker plating (offset adjusts itself)
python slopforge.py -i tank.obj -s 0.05 --armor-thickness 60 -o heavy_tank.craft
```

## Your models

No models are distributed with the repo. Put yours in a `models/` folder at the top of the repo (it's ignored by git, as are `.obj`/`.stl`/`.craft` files in the repo root): the editor and previewer list everything in it, and the command line takes a path as usual (`-i models/tank.obj`).

## Configuration

Settings can be set in `slopforge_config.json`. CLI arguments take precedence over the config file.

```json
{
  "min_triangle_area": 0.1,
  "scale_factor": 1.0,
  "armor_type": "Hull Steel",
  "armor_thickness_mm": 25.0,
  "root_offset": [0.0, 15.0, 0.0],
  "apply_centering": true,
  "apply_mapping": true,
  "apply_ksp_fix": false
}
```

`tools/panel_frame.json` controls coordinate system mappings — leave this alone unless you know what you're doing.

### Root part

Every craft's root is a small armour cube: a `BD.PanelArmor` 0.25 × 0.25 m at 250 mm thick, so it paints and behaves like the rest of the hull. Every plate surface-attaches to it. It's placed inside the hull, in the middle of the open space around the craft's centre (between the nearest plates above and below, then side to side, then fore and aft), so it doesn't poke through an internal deck or the floor of a small vehicle. The decompiler recognises it and leaves it out.

## Editor

```bash
python -m pip install -r requirements.txt
python slopforge_editor.py
```

Opens in your browser. The left panel has every CLI setting, including the model's orientation (which of its axes are up and forward) and the Railings section; scale and thickness are typed boxes (any positive value, past the slider's range too) with a slider underneath for quick drags; the view shows each plate as the thick prism BD will render, with the source mesh as a translucent ghost so anything showing through is a gap. Hover a plate for its dimensions. Rotate with drag, zoom with scroll, pan with right-drag.

Under the edits list, **Recompute** (Space) runs the pipeline with the current edits; leave **Auto** on and it happens after every edit, or turn it off to batch edits on a big hull and the view shows a *stale* badge until you recompute.

Tools (number keys switch, **C** for Crease, **Z** undoes, **Space** recomputes). The box under the grid shows the active tool's description and its options.

| Group | Tool | What it does |
|-------|------|--------------|
| Plates | Select | Hover a plate for its dimensions |
| | Delete | Click a plate to remove it from the craft |
| | Flip side | Put a plate's thickness on the other side of the surface (mudguards, skirts). Click again to revert |
| | Thickness | Type a thickness in mm, click plates to give them their own (`ArmorThickness` and flush offset follow). Empty box + click returns a plate to the global value |
| Creases | Crease | Click a sharp crease to cycle it: normal (yellow) → flipped cap (teal) → untrimmed (grey) → normal |
| Vertices | Move | Click a vertex for a three-axis gizmo; drag an arrow or plane square; release commits. Drop near another vertex to merge |
| | Merge | Click two or more vertices in order, then **At first / At last / At centre** (Blender-style) |
| Panels | From verts | Click 4 vertices (first two set the orientation) or 3, then **Make panel**. Modes: *Panel, close leftovers* (clip to the surface, triangles fill the rest), *Panel only* (bounding rectangle of your verts, nothing else), *Mesh faces* (add faces to the mesh and let the pipeline plate them). **Rect from 3** (R) makes the middle click the corner of a rectangle and always closes the gap |
| | Rectangulate | Toggle a flat region: one rectangle plus slivers, or in Auto rects mode leave it as triangles |
| | Quad merge | Click a square, then neighbours to absorb, then **Enter**: one rectangle in the first panel's frame covering all of them |

Edits are saved as `<model>.edits.json` next to the model and replayed on every conversion, including from the command line (`slopforge.py` picks the file up automatically if it exists). They're keyed by position, not face index, so they survive re-exporting the model from Blender as long as the geometry near each edit didn't change; edits that no longer match are skipped with a note. **Write craft** exports with the edits applied.

## Craft to Blender (`craft_to_obj.py`)

```bash
python craft_to_obj.py output/tank.craft                 # -> output/tank.obj
python craft_to_obj.py MyShip.craft -o ship.obj --solid  # plates as thin boxes with real thickness
```

Decompiles any KSP craft's BD armour plates (`BD.PanelArmorIsoTri`, the right-triangle `BD.PanelArmorTri`, and `BD.PanelArmor`; SlopForge output or hand-built in the SPH) into an OBJ, one named object per plate, using the exact inverse of the writer's calibrated conventions. It's verified to reproduce SlopForge's own panels to within a few microns, including per-plate thickness. `--surface outer|mid|inner` picks which face of the plate becomes the mesh (outer is where SlopForge put the source surface); `--solid` writes closed boxes instead. Non-armour parts, and SlopForge's own root cube, are listed and skipped. Every craft decompiles into the same frame regardless of how its root part is rotated (SlopForge's root is rotated 90° about X, a hand-built craft's root is whatever was placed first): beam along X, length along Y, height along Z, which is what the converter expects back.

`BD.PanelArmor`'s mesh origin differs between BD Armory builds: in some the plate is centred on its pivot, in others (the one SlopForge's writer is calibrated for) its centre sits 1 m along local +Z. The reader detects which per craft by checking where the squares' corners meet neighbouring plates and reports it; `--square-pivot centre|edge` overrides. If your own crafts ever decompile with every square shifted, that's the sign your BD build changed and the writer's `SQUARE_CALIBRATION` needs re-probing with `tools/square_calibration.py`.

Each plate's object is named `<part>__t<thickness>mm`. Converting a decompiled OBJ reads those markers back and gives every plate the thickness of the plate it came from, so a craft with mixed armour comes back with the same thicknesses (editor thickness edits still override them). The markers survive a trip through Blender as long as the objects aren't renamed.

The editor has the same two directions: **Import .craft** (next to Upload) decompiles a craft and loads it as a model, and **Save OBJ** (next to Write craft) writes the current plates for Blender. An imported craft's plates are already placed, so turn off *Trim sharp creases* and use *Pairs* for square panels if you re-export it.

## Previewer (lightweight)

Iterating through KSP loads is slow. The previewer shows the plates exactly as BD will place them (thickness, flush offset, lap joints, square panels) so you can tune settings in seconds and only load the craft once.

```bash
python -m pip install -r requirements.txt
python -m streamlit run ui/app.py
```

It opens in your browser. Pick a model from the project folder or upload one, adjust the sliders (each maps to a CLI flag; the equivalent command is shown at the bottom), rotate the view, and hit **Write craft** to save to `output/` and download. Colours: grey plates are triangles, brass are square panels, orange plates were trimmed at a sharp crease, and the translucent teal ghost is the source mesh, so anything showing through is a gap.

## Setting up in KSP

1. Install BD Armory (required for the armor panels)
2. Copy the generated `.craft` file to your KSP save's SPH folder:
   - **Windows**: `C:\...\KSP\saves\<SaveName>\Ships\SPH\`
   - **Mac/Linux**: `~/Library/Application Support/Steam/steamapps/common/Kerbal Space Program/saves/<SaveName>/Ships/SPH/`
3. Open KSP → SPH → load the craft

## Preparing your mesh (Blender)

OBJ exports split vertices along UV and normal seams; SlopForge welds everything by position on import, so faces that touch are treated as touching regardless of seams. (Before this, seams could hide sharp creases and split flat plates.)


See [docs/BLENDER_WORKFLOW.md](docs/BLENDER_WORKFLOW.md) for a full guide. The short version:

- Apply all transforms before exporting
- Recalculate normals (outside)
- Export as OBJ with normals enabled
- Avoid voxel remesh — it destroys surface flow

## Project structure

```
slopforge.py          # CLI entry point
core/                 # Conversion pipeline
  importer.py         # OBJ/STL loading
  mesh_processor.py   # Main processing
  tri_to_panel.py     # Triangle → BD panel conversion
  craft_writer.py     # Writes the .craft file
  railing.py          # Rails from OBJ lines; decompiled thickness markers
  craft_reader.py     # Craft decompiler (craft_to_obj.py)
ui/                   # Streamlit previewer: streamlit run ui/app.py
tools/                # Runtime config and validation
  panel_frame.json    # Coordinate system config (don't touch)
  verify_craft.py     # Craft file validation
models/               # Your models (not in git)
docs/                 # Technical documentation
```

## Troubleshooting

**"No module named 'PIL'" warning** — harmless, scipy falls back gracefully

**Panels facing the wrong way** — make sure your OBJ was exported with normals from Blender. See the Blender workflow doc.

**Too many parts / game lag** — increase `-s` (e.g. `0.2` instead of `0.1`)

**Too few parts / low detail** — decrease `-s`

## Building from source / packaging

```bash
# Dev setup
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Build standalone executable
pip install pyinstaller
python build_package.py
```

See [PACKAGING.md](PACKAGING.md) for cross-platform build details.

## Contributing

Fork, make your changes, test against a few different OBJ files, and open a PR. The regression tests in `tests/` are a good sanity check:

```bash
pytest tests/
```

`tests/test_synthetic.py` runs everything on a tank hull generated in code (`tests/synth.py`), so the suite needs no model files. Tests against real models are skipped unless the model is in `models/` (or the repo root, or `tests/fixtures/private/`).

## License

MIT — see [LICENSE](LICENSE).

## Thanks

- BD Armory team for the armor panels that make this possible
- trimesh for solid 3D mesh handling
- The KSP modding community
