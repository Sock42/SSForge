"""
Core mesh processing functionality for SlopForge.
This module contains the main pipeline logic that was previously in CLI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List
import numpy as np

from .importer import load_mesh
from .orientation import pca_axes

from .panels import Panel
from .tri_to_panel import panel_from_triangle
from .crease_trim import trim_sharp_creases
from .rect_merge import find_rectangle_pairs, rectangle_panel, fit_rectangle_panel
from .rect_decompose import planar_regions, decompose_region, DecomposeOptions
from .quad_panel import apply_quad_edits
from .mirror import detect_mirror_plane, mirror_mesh, mirror_edits, slice_mesh, dissolve_seam, MirrorPlane, AXES
from .edits import (
    EditSet, apply_mesh_edits, crease_overrides, apply_delete_edits, forced_pairs,
    apply_flip_side_edits, apply_panel_merges, apply_thickness_edits,
)


@dataclass
class ProcessingOptions:
    """Options for mesh processing pipeline."""

    target_parts: int = 100
    symmetry_tolerance: float = 0.1
    merge_adjacent: bool = True
    apply_symmetry: bool = False  # ⚠️ LOCKED: DO NOT ENABLE - BREAKS ORIENTATIONS!
    verbose: bool = True
    area_threshold: float = 0.1  # Minimum triangle area for inclusion
    # Sharp-crease trimming: set plates back from convex creases sharper than
    # 90 deg so their square ends don't poke through neighbours. Assumes flush
    # placement (outer face on the mesh). plate_thickness_m is the full plate
    # thickness in metres (armor_thickness_mm / 1000).
    trim_sharp: bool = True
    plate_thickness_m: float = 0.025
    # Merge pairs of triangles that form an exact rectangle into one square
    # BD.PanelArmor. Off by default: triangular panels can be painted
    # individually and merging loses that.
    merge_rectangles: bool = False
    # Rectangle mode: "off", "pairs" (exact pairs only), or "auto" (decompose
    # every flat region into rectangles + slivers). merge_rectangles=True is
    # the same as "pairs".
    rect_mode: str = "off"
    rect_min_fraction: float = 0.5
    # Mirroring for half-models: "off", "auto" (detect the cut plane), or an
    # axis "x"/"y"/"z" with optional explicit plane position.
    mirror: str = "off"
    mirror_at: float = None
    # Slice & mirror: cut a full model at the plane first and keep one side
    # ("+" or "-" along the axis), then mirror that side. None = no slicing.
    mirror_keep: str = None
    # After mirroring, re-triangulate flat regions that straddle the plane so
    # no seam runs down the middle of a deck or bottom plate.
    mirror_dissolve: bool = True
    # Orientation of the input model: which of its axes is up and which is
    # forward ("+x".."-z"). SlopForge's frame is Z up, Y forward; the model
    # is rotated to match before anything else happens.
    orient_up: str = "+z"
    orient_forward: str = "+y"
    # Railings / slat armour: loose edges ("l" lines) in an OBJ become runs of
    # square plates (core/railing.py). OBJ only. rail_thickness_mm None = same
    # as the hull. rail_anchor "inside": the line is the plate's outer edge;
    # "center": the plate straddles the line.
    rails: bool = False
    rail_plate_length_m: float = 0.5
    rail_gap_fraction: float = 0.0
    rail_width_m: float = 0.25
    rail_thickness_mm: Optional[float] = None
    rail_roll_deg: float = 0.0
    rail_anchor: str = "inside"


@dataclass
class ProcessingResult:
    """Result of mesh processing pipeline."""

    panels: List[Panel]
    stats: dict
    original_faces: int
    final_panels: int
    creases: list = None  # CreaseInfo list from the trim pass (editor)
    mesh: object = None  # the (edited) trimesh actually converted
    mirror_plane: object = None  # MirrorPlane used, if any


def merge_adjacent_panels(panels: List[Panel]) -> List[Panel]:
    """Simple quad merging: combine pairs of similar triangular panels into larger ones."""

    if len(panels) < 2:
        return panels

    merged = []
    used = set()

    for i, panel1 in enumerate(panels):
        if i in used:
            continue

        # Try to find a compatible adjacent panel
        best_match = None
        best_distance = float("inf")

        for j, panel2 in enumerate(panels[i + 1 :], i + 1):
            if j in used:
                continue

            # Check if panels are close enough to be adjacent
            distance = np.linalg.norm(panel1.center - panel2.center)
            if distance > 5.0:  # Too far apart
                continue

            # Check if they have similar orientations (normals)
            normal1 = panel1.basis[:, 1]  # Y-axis is normal for BD Armory
            normal2 = panel2.basis[:, 1]
            normal_similarity = np.dot(normal1, normal2)

            if normal_similarity < 0.8:  # Not coplanar enough
                continue

            # Check if they're similar types and sizes
            if (
                panel1.kind == panel2.kind
                and abs(panel1.dims[0] - panel2.dims[0]) < 0.5  # Similar length
                and abs(panel1.dims[1] - panel2.dims[1]) < 0.5
            ):  # Similar width
                if distance < best_distance:
                    best_distance = distance
                    best_match = j

        if best_match is not None:
            # Merge these two panels into a larger one
            panel2 = panels[best_match]

            # Create merged panel centered between the two
            merged_center = (panel1.center + panel2.center) / 2
            merged_basis = panel1.basis  # Use first panel's orientation

            # Increase dimensions to encompass both panels
            merged_length = max(panel1.dims[0], panel2.dims[0]) * 1.2
            merged_width = max(panel1.dims[1], panel2.dims[1]) * 1.2
            merged_scalene_width = max(panel1.dims[2], panel2.dims[2]) * 1.2

            merged_panel = Panel(
                kind="square",  # Merged panels become squares
                center=merged_center,
                basis=merged_basis,
                dims=(merged_length, merged_width, merged_scalene_width),
            )

            merged.append(merged_panel)
            used.add(i)
            used.add(best_match)
        else:
            # No merge candidate, keep original panel
            merged.append(panel1)
            used.add(i)

    return merged


_AXIS = {"+x": np.array([1.0, 0, 0]), "-x": np.array([-1.0, 0, 0]), "+y": np.array([0, 1.0, 0]),
         "-y": np.array([0, -1.0, 0]), "+z": np.array([0, 0, 1.0]), "-z": np.array([0, 0, -1.0])}


def orientation_matrix(up: str, forward: str):
    """Rotation taking the model's `up` axis to +z and `forward` to +y
    (right-handed), or None when that's already the case / the pair is
    invalid."""
    up = (up or "+z").lower(); forward = (forward or "+y").lower()
    if up == "+z" and forward == "+y":
        return None
    if up not in _AXIS or forward not in _AXIS or up[1] == forward[1]:
        return None
    u, f = _AXIS[up], _AXIS[forward]
    r = np.cross(f, u)  # model's "right" so that (r, f, u) is right-handed
    R = np.vstack([r, f, u])  # rows: maps r->x, f->y, u->z
    return R


def process_mesh_to_panels(
    input_path: str, options: ProcessingOptions = None, edits: EditSet = None
) -> ProcessingResult:
    """
    Main mesh processing pipeline - converts OBJ/STL to optimized BD panels.

    This is the core functionality that was previously in CLI main().
    """
    if options is None:
        options = ProcessingOptions()

    def log(msg: str):
        if options.verbose:
            print(msg)

    # STEP 1: Load mesh
    log(f"Loading mesh from: {input_path}")
    imp = load_mesh(input_path)
    # Things read from the file apart from the mesh (rail lines, decompiled
    # thickness markers) follow the mesh through the same shifts and rotation
    from .railing import parse_obj_rail_segments, parse_obj_face_thickness
    loose_edges = parse_obj_rail_segments(input_path)
    face_thickness = parse_obj_face_thickness(input_path)
    if loose_edges and not options.rails:
        log(f"Rails: {len(loose_edges)} loose edge(s) in the OBJ are ignored (rails are off; use --rails)")
    frame_shift = np.asarray(imp.offset if imp.offset is not None else np.zeros(3), float)
    frame_R, frame_post = None, np.zeros(3)

    def to_frame(pts):
        q = (np.asarray(pts, float) - frame_shift) * imp.scale_meters
        if frame_R is not None:
            q = q @ frame_R.T
        return q - frame_post

    R = orientation_matrix(options.orient_up, options.orient_forward)
    if R is not None:
        import trimesh as _tm
        v = np.asarray(imp.mesh.vertices, float) @ R.T
        m2 = _tm.Trimesh(v, np.asarray(imp.mesh.faces), process=False)
        frame_R, frame_post = R, v.min(axis=0)
        m2.rezero()
        imp.mesh = m2
        log(f"Orientation: model up {options.orient_up} -> +z, forward {options.orient_forward} -> +y")
    if edits is not None and edits.edits:
        edited, skipped = apply_mesh_edits(imp.mesh, edits)
        imp.mesh = edited
        if skipped:
            log(f"Edits: {len(skipped)} mesh edit(s) no longer match the model and were skipped")

    # Mirroring (half-models): reflect the mesh and the positional edits
    mirror_plane = None
    sliced_keep = None
    if options.mirror and options.mirror != "off":
        if options.mirror == "auto":
            mirror_plane = detect_mirror_plane(imp.mesh)
            if mirror_plane is None or mirror_plane.on_plane < 3:
                log("Mirror: no cut plane detected; mirroring skipped")
                mirror_plane = None
            elif options.mirror_at is not None:
                mirror_plane.value = float(options.mirror_at)
        elif options.mirror in AXES:
            ax = AXES[options.mirror]
            if options.mirror_at is not None:
                val = float(options.mirror_at)
            elif options.mirror_keep in ("+", "-"):
                val = float(imp.mesh.bounds[:, ax].mean())  # slicing: default to the middle
            else:
                det = detect_mirror_plane(imp.mesh)
                val = det.value if (det is not None and det.axis == ax) else float(imp.mesh.bounds[0][ax])
            mirror_plane = MirrorPlane(axis=ax, value=val)
        if mirror_plane is not None and options.mirror_keep in ("+", "-"):
            before = len(imp.mesh.faces)
            sliced_keep = options.mirror_keep
            imp.mesh = slice_mesh(imp.mesh, mirror_plane, options.mirror_keep)
            log(f"Slice: kept the {options.mirror_keep} side of {mirror_plane.name} = {mirror_plane.value:.3f} ({before} -> {len(imp.mesh.faces)} faces)")
        if mirror_plane is not None:
            mirrored, dropped = mirror_mesh(imp.mesh, mirror_plane)
            log(
                f"Mirror: across {mirror_plane.name} = {mirror_plane.value:.3f} "
                f"({len(imp.mesh.faces)} -> {len(mirrored.faces)} faces"
                + (f", {dropped} cap face(s) in the plane dropped" if dropped else "")
                + (f", {mirror_plane.confidence * 100:.0f}% of boundary vertices on the plane" if mirror_plane.boundary else "")
                + ")"
            )
            imp.mesh = mirrored
            if options.mirror_dissolve:
                imp.mesh, nd = dissolve_seam(imp.mesh, mirror_plane)
                if nd:
                    log(f"Mirror: dissolved the seam through {nd} flat region(s)")
            if edits is not None and edits.edits:
                edits = mirror_edits(edits, mirror_plane)
    axes = pca_axes(imp.mesh.vertices)

    log(f"Loaded mesh: {len(imp.mesh.vertices)} vertices, {len(imp.mesh.faces)} faces")
    original_faces = len(imp.mesh.faces)

    # STEP 2: Skip decimation, use original mesh with area filtering
    # We'll filter out extremely small triangles (area < 0.05) during panel conversion
    decimated = imp.mesh
    log(f"Using original mesh: {len(decimated.faces)} faces (no decimation)")
    log(f"Will filter triangles with area ≤ {options.area_threshold} during conversion")

    # STEP 3: Ship axes (for reference only)
    log(
        f"Ship axes - Length: {axes.length_axis}, Beam: {axes.beam_axis}, Height: {axes.height_axis}"
    )

    # STEP 3b: Trim sharp convex creases (lap joints) so thick plates don't
    # poke through each other at knife edges. Pure per-face vertex adjustment.
    trimmed_faces = {}
    trim_stats = None
    if options.trim_sharp and options.plate_thickness_m > 0:
        # Only trim between faces that will survive the area filter
        survives = np.asarray(decimated.area_faces) > options.area_threshold
        trimmed_faces, trim_stats = trim_sharp_creases(
            decimated, options.plate_thickness_m, face_mask=survives,
            overrides=crease_overrides(edits) if edits is not None else None,
        )
        log(
            f"Sharp creases: {trim_stats.sharp_creases} trimmed "
            f"({trim_stats.faces_trimmed} faces incl. "
            f"{trim_stats.corner_faces_trimmed} corner-touching, "
            f"+{trim_stats.extra_panels} panels from clipped corners, "
            f"max setback {trim_stats.max_setback_m * 1000:.1f}mm, "
            f"{trim_stats.insets_clamped} clamped on tiny triangles)"
        )

    rect_mode = options.rect_mode if options.rect_mode != "off" else ("pairs" if options.merge_rectangles else "off")

    # STEP 3c: Rectangle decomposition of flat regions. Runs on the trimmed
    # outlines so rectangles never poke through neighbours. In "auto" mode
    # every flat region is tried; otherwise only regions the editor marked.
    square_panels = []
    merged_faces = set()
    sliver_tris = []  # (face_index, (3,3) triangle) to emit as triangle panels
    region_keys = {}  # face index -> region key (centroid) for the editor
    rect_stats = None
    decomp = {"regions": 0, "decomposed": 0, "rects": 0, "slivers": 0}
    survives_r = np.asarray(decimated.area_faces) > options.area_threshold
    forced_faces = set()
    if edits is not None:
        for fa, fb in forced_pairs(decimated, edits):
            forced_faces.update((fa, fb))
    eligible_r = survives_r.copy()
    for fi in forced_faces:
        eligible_r[fi] = False

    # User-placed panels (editor: pick 3 or 4 vertices) take precedence over
    # everything else on the plates they cover.
    if edits is not None and edits.of("quad_panel"):
        all_regions = planar_regions(decimated, eligible_r, min_faces=1)
        qres = apply_quad_edits(decimated, trimmed_faces, eligible_r, edits, all_regions, mesh_axes=axes)
        for note in qres.notes:
            log(f"Edits: {note}")
        square_panels.extend([p for p in qres.panels if p.kind == "square"])
        user_tris = [p for p in qres.panels if p.kind != "square"]
        sliver_tris.extend(qres.slivers)
        merged_faces.update(qres.consumed)
        for fi in qres.consumed:
            eligible_r[fi] = False
        if qres.panels:
            log(f"Edits: {len(qres.panels)} user panel(s) placed, {len(qres.slivers)} slivers, {len(qres.consumed)} faces replaced")
    else:
        user_tris = []
    regions = planar_regions(decimated, eligible_r)
    decomp["regions"] = len(regions)
    marks = []
    if edits is not None:
        marks = [(np.asarray(e.data["region"], float), e.data) for e in edits.of("rectangulate")]
    dopts = DecomposeOptions(min_fraction=options.rect_min_fraction)
    # What exact pairing would achieve, per face: a decomposition must beat
    # (or tie) the pairs already inside its region, or the region is left to
    # the pair-merger. Auto never comes out worse than Pairs.
    pair_of = {}
    if rect_mode in ("pairs", "auto"):
        _elig = eligible_r.copy()
        for fi in trimmed_faces:
            _elig[fi] = False
        _pairs, _ = find_rectangle_pairs(decimated, _elig)
        for fa, fb, _va, _vb in _pairs:
            pair_of[fa] = fb
            pair_of[fb] = fa
    # An explicit editor mark means "I want this one": be lenient
    marked_opts = DecomposeOptions(min_fraction=0.2, next_fraction=0.1, max_extra_parts=6)
    fc = np.asarray(decimated.triangles_center)
    for region in regions:
        key = fc[region].mean(axis=0)
        for fi in region:
            region_keys[fi] = key
        hit = next((d for k, d in marks if np.linalg.norm(k - key) <= 0.05), None)
        do = (rect_mode == "auto") != (hit is not None)  # marks toggle the default
        if not do:
            continue
        tris = []
        for fi in region:
            tris.extend(trimmed_faces.get(fi, [decimated.vertices[decimated.faces[fi]].astype(float)]))
        normal = np.asarray(decimated.face_normals)[region].mean(axis=0)
        align = np.asarray(hit["align"], float) if hit and hit.get("align") else None
        try:
            res = decompose_region(
                tris, normal, marked_opts if (hit is not None and rect_mode != "auto") else dopts,
                mesh_axes=axes, align_dir=align,
            )
        except Exception as e:
            log(f"Warning: region decomposition failed: {e}")
            res = None
        if res is None:
            continue
        rect_panels, leftovers = res
        if hit is None:
            rs = set(region)
            paired = sum(1 for f in region if f in pair_of and pair_of[f] in rs) // 2
            # untrimmed faces of the region as pairs would emit them, plus any
            # trim pieces, which pairing can't touch
            baseline = len(region) - paired + sum(len(trimmed_faces[f]) - 1 for f in region if f in trimmed_faces)
            # Only where the region already holds exact pairs: a region with
            # none keeps the usual allowance of extra parts for a clean square.
            if paired and len(rect_panels) + len(leftovers) > baseline:
                continue
        for rp in rect_panels:
            rp.meta["region"] = key.tolist()
        square_panels.extend(rect_panels)
        for t in leftovers:
            sliver_tris.append((region[0], t, key))
        merged_faces.update(region)
        decomp["decomposed"] += 1
        decomp["rects"] += len(rect_panels)
        decomp["slivers"] += len(leftovers)
    if regions:
        log(
            f"Flat regions: {decomp['regions']} found, {decomp['decomposed']} decomposed into "
            f"{decomp['rects']} rectangles + {decomp['slivers']} slivers"
        )

    # Editor force-merges apply regardless of the merge toggle
    if edits is not None:
        for fa, fb in forced_pairs(decimated, edits):
            if fa in merged_faces or fb in merged_faces or fa in trimmed_faces or fb in trimmed_faces:
                continue
            try:
                square_panels.append(fit_rectangle_panel(decimated, fa, fb, mesh_axes=axes))
                merged_faces.update((fa, fb))
            except Exception as e:
                log(f"Warning: forced merge {fa},{fb} skipped: {e}")
    if rect_mode in ("pairs", "auto"):
        survives = np.asarray(decimated.area_faces) > options.area_threshold
        eligible = survives.copy()
        for fi in trimmed_faces:
            eligible[fi] = False
        for fi in merged_faces:
            eligible[fi] = False
        pairs, rect_stats = find_rectangle_pairs(decimated, eligible)
        for fa, fb, va, vb in pairs:
            try:
                square_panels.append(
                    rectangle_panel(decimated, fa, fb, va, vb, mesh_axes=axes)
                )
                merged_faces.update((fa, fb))
            except Exception as e:
                log(f"Warning: rectangle {fa},{fb} skipped: {e}")
        log(
            f"Rectangles: {rect_stats.rectangles} found from "
            f"{rect_stats.candidates} candidate pairs "
            f"({len(merged_faces)} triangles merged into {len(square_panels)} square panels)"
        )

    # STEP 4: Symmetry plane detection and face splitting
    # For ships, we want bilateral symmetry across the beam axis (Y=0 typically)
    # Split faces by which side of the symmetry plane they're on
    centerline_faces = []
    port_faces = []
    starboard_faces = []

    if options.apply_symmetry:
        symmetry_normal = axes.beam_axis  # beam axis is our symmetry normal
        symmetry_point = axes.centroid

        for i, face in enumerate(decimated.faces):
            verts = decimated.vertices[face]
            face_center = verts.mean(axis=0)

            # Distance from symmetry plane (negative = port, positive = starboard)
            distance_to_plane = np.dot(face_center - symmetry_point, symmetry_normal)

            if abs(distance_to_plane) < options.symmetry_tolerance:  # Near centerline
                centerline_faces.append((i, face))
            elif distance_to_plane < 0:  # Port side
                port_faces.append((i, face))
            else:  # Starboard side
                starboard_faces.append((i, face))

        log(
            f"Faces: {len(centerline_faces)} centerline, {len(port_faces)} port, {len(starboard_faces)} starboard"
        )
        face_lists = [("centerline", centerline_faces), ("port", port_faces)]
    else:
        # Process all faces without symmetry
        all_faces = [(i, face) for i, face in enumerate(decimated.faces)]
        face_lists = [("all", all_faces)]
        log(f"Processing {len(all_faces)} faces without symmetry")

    # STEP 5: Convert faces to panels using our improved tri_to_panel logic
    panels = []
    filtered_count = 0

    for side_name, face_list in face_lists:
        for i, face in face_list:
            # Get triangle vertices
            verts = decimated.vertices[face]
            v1, v2, v3 = verts

            # Calculate triangle area to filter out extremely small triangles.
            # Use the untrimmed triangle so trimming never changes which faces
            # survive the -s filter.
            edge1 = v2 - v1
            edge2 = v3 - v1
            triangle_area = 0.5 * np.linalg.norm(np.cross(edge1, edge2))

            # Filter out extremely small triangles using user-specified threshold
            if triangle_area <= options.area_threshold:
                filtered_count += 1
                continue

            # Already emitted as half of a square panel
            if i in merged_faces:
                continue

            # A face on a sharp crease may have been clipped into several
            # triangles; otherwise it's the original single triangle.
            tri_list = trimmed_faces.get(i, [np.vstack([v1, v2, v3])])

            for tri in tri_list:
                v1, v2, v3 = tri
                try:
                    # Use mesh's corrected normals instead of geometric guessing
                    # The mesh has already been processed with fix_normals() during import
                    # Pass the mesh and face index for robust normal determination
                    panel = panel_from_triangle(v1, v2, v3, decimated, i, mesh_axes=axes)

                    # Override the kind based on CLI's smart classification
                    edges = [
                        np.linalg.norm(v2 - v1),
                        np.linalg.norm(v3 - v2),
                        np.linalg.norm(v1 - v3),
                    ]

                    # Smart panel classification from CLI
                    edges_sorted = sorted(edges)
                    max_edge = max(edges)

                    # Classify triangle panels (squares disabled - always use triangular panels)
                    if (
                        abs(edges_sorted[0] - edges_sorted[1]) < 0.1 * max_edge
                        or abs(edges_sorted[1] - edges_sorted[2]) < 0.1 * max_edge
                    ):
                        kind = "isosceles"
                    else:
                        kind = "scalene"

                    panel.kind = kind
                    if i in trimmed_faces:
                        panel.tags = ("trimmed",)
                    if i in region_keys:
                        panel.meta["region"] = region_keys[i].tolist()
                    panels.append(panel)

                except Exception as e:
                    log(f"Warning: Failed to convert face {i}: {e}")
                    continue

    for fi, tri, key in sliver_tris:
        try:
            v1, v2, v3 = tri
            # Build from the sliver's own plane (it lies in the region's mean
            # plane, which can differ from the source face by a fraction of a
            # degree), so the panel frame matches its corners exactly.
            import trimesh as _tm
            _tmp = _tm.Trimesh(np.vstack([v1, v2, v3]), np.array([[0, 1, 2]]), process=False)
            if np.dot(_tmp.face_normals[0], decimated.face_normals[fi]) < 0:
                _tmp = _tm.Trimesh(np.vstack([v1, v3, v2]), np.array([[0, 1, 2]]), process=False)
                v2, v3 = v3, v2
            sp = panel_from_triangle(v1, v2, v3, _tmp, 0, mesh_axes=axes)
            sp.kind = "scalene"
            sp.tags = ("sliver",)
            sp.meta["region"] = list(np.asarray(key, float).tolist())
            panels.append(sp)
        except Exception as e:
            log(f"Warning: sliver skipped: {e}")
    panels.extend(user_tris)
    panels.extend(square_panels)

    # A decompiled craft (Import .craft) names each plate's OBJ object with its
    # thickness; give each panel the thickness of the plate it came from.
    # Editor thickness edits are applied after this, so they still win.
    imported_thick = 0
    if face_thickness:
        fc = to_frame(np.array([c for c, _ in face_thickness]))
        ft = np.array([t for _, t in face_thickness])
        from scipy.spatial import cKDTree
        tree = cKDTree(fc)
        for p in panels:
            c = np.asarray(p.vertices, float).mean(axis=0) if p.vertices is not None else np.asarray(p.center, float)
            tol = 0.5 * max(max(p.dims[0], p.dims[1]), 0.02)
            dist, j = tree.query(c)
            if mirror_plane is not None:
                c2 = c.copy()
                c2[mirror_plane.axis] = 2 * mirror_plane.value - c2[mirror_plane.axis]
                d2, j2 = tree.query(c2)
                if d2 < dist:
                    dist, j = d2, j2
            if dist <= tol:
                if p.meta is None:
                    p.meta = {}
                p.meta["thickness_mm"] = float(ft[j])
                imported_thick += 1
        log(f"Import thickness: {imported_thick}/{len(panels)} plate(s) take their thickness from the source craft")

    # Railings / slat armour from loose OBJ edges
    rail_count = 0
    if options.rails:
        if not loose_edges:
            log("Rails: on, but the model has no loose edges ('l' lines); OBJ only")
        else:
            from .railing import rails_to_panels, mirror_segments, slice_segments
            segs = [(to_frame(a), to_frame(b)) for a, b in loose_edges]
            if mirror_plane is not None:
                if sliced_keep:
                    segs = slice_segments(segs, mirror_plane, sliced_keep)
                segs = mirror_segments(segs, mirror_plane)
            inside = (np.asarray(decimated.bounds, float).mean(axis=0) if len(decimated.faces)
                      else np.mean([(sa + sb) / 2 for sa, sb in segs], axis=0))
            rail_panels = rails_to_panels(
                segs,
                plate_length_m=options.rail_plate_length_m,
                gap_fraction=options.rail_gap_fraction,
                width_m=options.rail_width_m,
                thickness_mm=(options.rail_thickness_mm if options.rail_thickness_mm
                              else options.plate_thickness_m * 1000.0),
                roll_deg=options.rail_roll_deg,
                anchor=options.rail_anchor if options.rail_anchor in ("inside", "center") else "inside",
                inside_point=inside,
            )
            rail_count = len(rail_panels)
            panels.extend(rail_panels)
            log(f"Rails: {rail_count} plate(s) from {len(segs)} loose edge(s)")

    if edits is not None:
        panels, removed = apply_delete_edits(panels, edits)
        if removed:
            log(f"Edits: {removed} plate(s) deleted")
        panels, flipped = apply_flip_side_edits(panels, edits)
        if flipped:
            log(f"Edits: {flipped} plate(s) with thickness flipped to the other side")
        panels, merged, notes = apply_panel_merges(panels, edits)
        for note in notes:
            log(f"Edits: {note}")
        if merged:
            log(f"Edits: {merged} panel merge(s) applied")
        panels, thick = apply_thickness_edits(panels, edits)
        if thick:
            log(f"Edits: {thick} plate(s) with their own thickness")
    log(f"Converted {len(panels)} faces to panels")

    # STEP 6: Quad merging disabled per request — emit raw triangles only
    # if options.merge_adjacent:
    #     log(f"Before quad merging: {len(panels)} base panels")
    #     merged_panels = merge_adjacent_panels(panels)
    #     log(f"After quad merging: {len(merged_panels)} base panels ({len(panels) - len(merged_panels)} panels merged)")
    #     panels = merged_panels

    # STEP 7: Mirror port panels to create starboard side (maintaining symmetry)
    if options.apply_symmetry:
        mirrored_panels = []
        centerline_panels = []
        port_panels = []

        symmetry_normal = axes.beam_axis
        symmetry_point = axes.centroid

        for panel in panels:
            distance_to_symmetry = np.dot(
                panel.center - symmetry_point, symmetry_normal
            )
            if (
                abs(distance_to_symmetry) < options.symmetry_tolerance
            ):  # centerline panel
                centerline_panels.append(panel)
            else:  # port panel (since we only processed port + centerline)
                port_panels.append(panel)

                # Mirror this port panel to create starboard
                mirrored_center = (
                    panel.center - 2 * distance_to_symmetry * symmetry_normal
                )

                # Mirror the basis (flip the symmetry axis component)
                mirrored_basis = panel.basis.copy()
                # Find which basis vector is most aligned with symmetry normal and flip it
                for j in range(3):
                    if abs(np.dot(mirrored_basis[:, j], symmetry_normal)) > 0.5:
                        mirrored_basis[:, j] *= -1
                        break

                mirrored_panel = Panel(
                    kind=panel.kind,
                    center=mirrored_center,
                    basis=mirrored_basis,
                    dims=panel.dims,
                )
                mirrored_panels.append(mirrored_panel)

        # Combine: centerline + port + mirrored starboard
        all_panels = centerline_panels + port_panels + mirrored_panels

        log(
            f"Final symmetry: {len(centerline_panels)} centerline + {len(port_panels)} port + {len(mirrored_panels)} starboard = {len(all_panels)} total"
        )
        panels = all_panels

    # Generate statistics (square panels disabled - only triangular panels)
    isosceles_count = sum(1 for p in panels if p.kind == "isosceles")
    scalene_count = sum(1 for p in panels if p.kind == "scalene")
    square_count = sum(1 for p in panels if p.kind == "square")

    log(f"Panel types: {isosceles_count} isosceles, {scalene_count} scalene, {square_count} square")
    log(f"Filtered {filtered_count} small triangles (area ≤ {options.area_threshold})")

    stats = {
        "isosceles_count": isosceles_count,
        "scalene_count": scalene_count,
        "square_count": square_count,
        "total_panels": len(panels),
        "filtered_triangles": filtered_count,
        "decimation_ratio": 1.0,  # No decimation performed
        "sharp_creases": trim_stats.sharp_creases if trim_stats else 0,
        "trimmed_faces": trim_stats.faces_trimmed if trim_stats else 0,
        "trim_extra_panels": trim_stats.extra_panels if trim_stats else 0,
        "rectangles": (rect_stats.rectangles if rect_stats else 0) + decomp["rects"],
        "flat_regions": decomp["regions"],
        "regions_decomposed": decomp["decomposed"],
        "slivers": decomp["slivers"],
        "loose_edges": len(loose_edges),
        "rail_panels": rail_count,
        "imported_thickness": imported_thick,
    }

    return ProcessingResult(
        panels=panels,
        stats=stats,
        original_faces=original_faces,
        final_panels=len(panels),
        creases=trim_stats.creases if trim_stats else [],
        mesh=decimated,
        mirror_plane=mirror_plane,
    )
