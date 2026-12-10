from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional, Tuple, Dict, Any
import numpy as np

from .panels import Panel, quaternion_from_basis
from .coordinate_fix import (
    apply_ksp_coordinate_fix,
    should_apply_ksp_fix as should_apply_coordinate_fix,
)
import json


class IDGenerator:
    """Sequential ID generator for KSP craft parts.

    This replaces any legacy random ID generation to ensure consistent,
    reproducible IDs across a craft file. IDs are incremented from a known
    good seed observed in a working reference craft.
    """

    def __init__(
        self, base_part_id: int = 4293024570, base_persistent_id: int = 661707564
    ):
        self.current_part_id = base_part_id
        self.current_persistent_id = base_persistent_id

    def next_part_id(self) -> int:
        self.current_part_id += 1
        return self.current_part_id

    def next_persistent_id(self) -> int:
        self.current_persistent_id += 1
        return self.current_persistent_id


def _load_panel_frame_config(path: Path) -> Dict[str, Any]:
    """Load axis-mapping and writer tuning from JSON config.

    Supported keys:
      - S: 3x3 signed-permutation matrix (preferred)
      - M: 3x3 general rotation matrix (fallback)
      - Q_post: [x,y,z,w] quaternion to post-multiply (optional)
      - attRot: [x,y,z,w] default panel attRot (optional)
      - attRot0: [x,y,z,w] default panel attRot0 (optional)
      - dim_scale: { scale_factor: float } (optional, default 1.0)
        Scale factor applied uniformly to both panel dimensions and positions.
      - root_offset: [x,y,z] applied to root and panel positions (optional)
    """
    cfg: Dict[str, Any] = {}
    try:
        if path.exists():
            cfg = json.loads(path.read_text())
    except Exception:
        cfg = {}

    # Defaults
    cfg.setdefault(
        "dim_scale",
        {
            "scale_factor": 1.0,  # No scaling by default
        },
    )
    cfg.setdefault("root_offset", [0.0, 10.0, 0.0])
    return cfg


def _wxyz_to_xyzw(
    q_wxyz: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    w, x, y, z = q_wxyz
    return (x, y, z, w)


def _xyzw_to_wxyz(
    q_xyzw: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    x, y, z, w = q_xyzw
    return (w, x, y, z)


def _quat_normalize_xyzw(
    q: Tuple[float, float, float, float],
) -> Tuple[float, float, float, float]:
    x, y, z, w = q
    m = np.sqrt(x * x + y * y + z * z + w * w)
    if m == 0:
        return (0.0, 0.0, 0.0, 1.0)
    return (x / m, y / m, z / m, w / m)


def _quat_multiply_xyzw(
    q1: Tuple[float, float, float, float], q2: Tuple[float, float, float, float]
) -> Tuple[float, float, float, float]:
    """Hamilton product q = q1 ⊗ q2 in xyzw order."""
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    x = w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2
    y = w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2
    z = w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2
    w = w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2
    return _quat_normalize_xyzw((x, y, z, w))


def _module_hitpoints_panel(armor_thickness_mm: float = 25.0) -> str:
    """HitpointTracker for panels. Armor/ArmorThickness drive BD's visual
    plate thickness, so this value must match the flush offset in
    _calculate_panel_position."""
    t = f"{armor_thickness_mm:.6g}"
    return f"""	MODULE
	{{
		name = HitpointTracker
		isEnabled = True
		Hitpoints = 100
		Armor = {t}
		ArmorRemaining = 100
		ArmorTypeNum = 1
		HullTypeNum = 2
		hullType = Aluminium
		SelectedArmorType = None
		maxHitPoints = -1
		ArmorThickness = {t}
		ArmorSet = True
		ExplodeMode = Never
		FireFX = True
		FireFXLifeTimeInSeconds = 5
		Density = 2700
		Diffusivity = 237
		Ductility = 0.600000024
		Hardness = 300
		Strength = 200
		SafeUseTemp = 993
		radarReflectivity = 1
		Cost = 0
		vFactor = 1.82712211E-06
		muParam1 = 1.37732458
		muParam2 = 2.04939008
		muParam3 = 4.5333333
		muParam1S = 1.92650819
		muParam2S = 2.65274119
		muParam3S = 7.37037039
		HEEquiv = 0.210114747
		HEATEquiv = 0.55794096
		maxForce = 0
		maxTorque = 0
		maxG = 0
		maxSupportedArmor = 500
		armorVolume = 0.5
		ignitionTemp = -1
		stagingEnabled = True
		EVENTS
		{{
		}}
		ACTIONS
		{{
		}}
		UPGRADESAPPLIED
		{{
		}}
	}}""".strip("\n")


def _module_adjustable_from_dims(
    kind: str, length: float, width: float, scalene_width: float
) -> str:

    if kind == "square":
        return f"""	MODULE
	{{
		name = BDAdjustableArmor
		isEnabled = True
		moveChildParts = True
		Width = {width:.6g}
		scaleneWidth = {width:.6g}
		Length = {length:.6g}
		clamped = True
		scaleneTri = False
		stagingEnabled = True
		EVENTS
		{{
		}}
		ACTIONS
		{{
		}}
		UPGRADESAPPLIED
		{{
		}}
	}}""".strip("\n")
    else:  # scalene (handles both isosceles and true scalene)
        # ALWAYS use scaleneTri = True for maximum flexibility
        # For isosceles: Width = scaleneWidth (visually identical)
        # For scalene: Width ≠ scaleneWidth
        return f"""	MODULE
	{{
		name = BDAdjustableArmor
		isEnabled = True
		moveChildParts = True
		Width = {width:.6g}
		scaleneWidth = {scalene_width:.6g}
		Length = {length:.6g}
		clamped = True
		scaleneTri = True
		stagingEnabled = True
		EVENTS
		{{
		}}
		ACTIONS
		{{
		}}
		UPGRADESAPPLIED
		{{
		}}
	}}""".strip("\n")


def _module_mirror() -> str:
    return """	MODULE
	{
		name = ModuleMirrorPlacement
		isEnabled = True
		stagingEnabled = True
		EVENTS
		{
		}
		ACTIONS
		{
		}
		UPGRADESAPPLIED
		{
		}
	}""".strip("\n")


def _module_variants() -> str:
    return """	MODULE
	{
		name = ModulePartVariants
		isEnabled = True
		useVariantMass = True
		stagingEnabled = True
		EVENTS
		{
		}
		ACTIONS
		{
		}
		UPGRADESAPPLIED
		{
		}
	}""".strip("\n")


def _module_tu_variant() -> str:
    return """	MODULE
	{
		name = TUPartVariant
		isEnabled = True
		textureSet = BDArmory_ProcPanels_Default
		modelShaderSet = 
		variantName = Gray
		persistentData = 0.9254902,0.9254902,0.9254902,0,0,1;0.9254902,0.9254902,0.9254902,0,0,1;0.9254902,0.9254902,0.9254902,0,0,1
		stagingEnabled = True
		EVENTS
		{
		}
		ACTIONS
		{
		}
		UPGRADESAPPLIED
		{
		}
	}""".strip("\n")


def _module_recolor() -> str:
    return """	MODULE
	{
		name = SSTURecolorGUI
		isEnabled = True
		stagingEnabled = True
		EVENTS
		{
		}
		ACTIONS
		{
		}
		UPGRADESAPPLIED
		{
		}
	}""".strip("\n")


def _actions_block_panel() -> list[str]:
    """Actions block for panel parts - same as root but some without 'active' field."""
    return [
        "\tACTIONS",
        "\t{",
        "\t\tToggleSameVesselInteraction",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tSetSameVesselInteraction",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tRemoveSameVesselInteraction",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tAutostrutOff",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tAutostrutRoot",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tAutostrutHeaviest",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tAutostrutGrandparent",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tResourcesEnableFlow",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\tactive = False",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t\tResourcesDisableFlow",
        "\t\t{",
        "\t\t\tactionGroup = None",
        "\t\t\tactive = False",
        "\t\t\twasActiveBeforePartWasAdjusted = False",
        "\t\t}",
        "\t}",
    ]


def _calculate_panel_position(
    panel: Panel,
    mesh_centroid: np.ndarray,
    cfg: Dict[str, Any],
    apply_centering: bool,
    apply_ksp_fix: bool,
    thickness_offset_m: float = 0.0,
    extra_local_offset=(0.0, 0.0, 0.0),
) -> Tuple[float, float, float, float, float, float]:
    """
    Calculate panel position in world space, accounting for centering and coordinate fixes.

    extra_local_offset: additional local-frame vector (metres, already scaled)
    subtracted from the position via the mapped basis. Used to move square
    panels from their geometric centre to BD's edge pivot.

    thickness_offset_m: distance (metres, KSP world units, NOT scaled by dim_scale)
    to push the panel inward along its outward normal. Pass half the plate
    thickness to make the panel's OUTER face flush with the mesh surface, so the
    mesh vertices become the panel's outer corners and adjacent panels meet
    cleanly at creases instead of leaving half-thickness wedges.

    Returns: (pos_x, pos_y, pos_z, pos_x_off, pos_y_off, pos_z_off)
    The first three are before origin offset, the last three are after.
    """
    # Apply KSP coordinate system fix first (empirically determined from testing)
    panel_center = panel.center
    panel_basis = panel.basis

    if apply_ksp_fix and should_apply_coordinate_fix():
        panel_center, panel_basis = apply_ksp_coordinate_fix(panel_center, panel_basis)

    # Convert panel center to KSP position relative to root (DYNAMIC CENTERING FIX!)
    x, y, z = panel_center

    if apply_centering:
        # Use the same scale factor as dimensions for true mathematical similarity
        ds = cfg.get("dim_scale", {"scale_factor": 1.0})
        position_scale = float(ds.get("scale_factor", 1.0))
        # Mesh is right-handed, KSP/Unity is left-handed. Negate X to convert.
        pos_x = -(x - mesh_centroid[0]) * position_scale
        pos_y = cfg["root_offset"][1] + (y - mesh_centroid[1]) * position_scale
        pos_z = (z - mesh_centroid[2]) * position_scale
    else:
        # Mesh is right-handed, KSP/Unity is left-handed. Negate X to convert.
        pos_x = -x + cfg["root_offset"][0]
        pos_y = y + cfg["root_offset"][1]
        pos_z = z + cfg["root_offset"][2]

    # Apply optional local-origin offset in world frame if provided.
    # Must use the mapped (mirror-corrected) basis so the offset ends up in
    # KSP-world coordinates. Using panel_basis directly would leave `off` in
    # the mesh-world frame and mix frames with the already-mirrored pos_x.
    #
    # In the mapped local frame: +Y is still the outward normal. A positive
    # origin_local[1] pushes the panel INWARD along the world outward normal
    # (since pos_off = pos - off), which is what you want for a half-thickness
    # offset: origin_local = [0, panel_thickness / 2, 0] puts the panel's outer
    # face flush with the mesh surface instead of its center, so creases
    # between adjacent panels meet on the outside of the ship rather than
    # poking through it.
    origin_local = cfg.get("origin_local")
    if not (isinstance(origin_local, list) and len(origin_local) == 3):
        origin_local = [0.0, 0.0, 0.0]
    # Flush-face offset is a pure local +Y (normal) component on top of any
    # configured origin_local.
    ex, ey, ez = extra_local_offset
    ox, oy, oz = (
        float(origin_local[0]) + float(ex),
        float(origin_local[1]) + float(thickness_offset_m) + float(ey),
        float(origin_local[2]) + float(ez),
    )
    if abs(ox) > 0 or abs(oy) > 0 or abs(oz) > 0:
        try:
            T = np.diag([-1.0, 1.0, 1.0])
            C = np.diag([-1.0, 1.0, 1.0])
            R = T @ panel_basis @ C
            off = R @ np.array([ox, oy, oz], dtype=float)
            pos_x_off = pos_x - off[0]
            pos_y_off = pos_y - off[1]
            pos_z_off = pos_z - off[2]
        except Exception:
            pos_x_off, pos_y_off, pos_z_off = pos_x, pos_y, pos_z
    else:
        pos_x_off, pos_y_off, pos_z_off = pos_x, pos_y, pos_z

    return pos_x, pos_y, pos_z, pos_x_off, pos_y_off, pos_z_off


def _calculate_panel_rotation(
    panel: Panel,
    cfg: Dict[str, Any],
    apply_mapping: bool,
) -> Tuple[float, float, float, float]:
    """
    Calculate panel rotation quaternion in xyzw format.

    Handedness correction: the input mesh is right-handed (OBJ/STL convention),
    but KSP/Unity is left-handed. Negating pos_x alone reflects positions but
    leaves orientations expressed in the un-mirrored frame, which shows up as
    panels pointing the wrong way.

    The correct basis-space transform is  B' = T @ B @ C  where
        T = diag(-1, 1, 1)  (world-space X reflection -- matches the pos_x negation)
        C = diag(-1, 1, 1)  (local-frame X flip -- base direction reversal)
    det(B') = det(T)*det(B)*det(C) = (-1)(+1)(-1) = +1, so the result is a
    proper rotation and quaternion_from_basis receives valid input.

    Flipping local X reverses which end of the base is "left" vs "right" in the
    panel's local frame; the matching swap of Width <-> scaleneWidth is applied
    at the _module_adjustable_from_dims call site in _generate_panel_part_lines
    so the triangle's visible shape is preserved.
    """
    T = np.diag([-1.0, 1.0, 1.0])
    C = np.diag([-1.0, 1.0, 1.0])
    mapped_basis = T @ panel.basis @ C

    qw, qx, qy, qz = quaternion_from_basis(mapped_basis)
    # Convert to xyzw
    q_xyzw = (qx, qy, qz, qw)

    # Optional post-rotation
    q_post = cfg.get("Q_post")
    if isinstance(q_post, list) and len(q_post) == 4:
        q_xyzw = _quat_multiply_xyzw(q_xyzw, tuple(float(v) for v in q_post))

    return q_xyzw


# Calibration for the rectangular BD.PanelArmor part. The triangle panel was
# calibrated in-game (pivot mid-height, Width = 2 x half-segment). The square
# panel is assumed to be pivot-at-centre with Width and Length equal to the
# full side lengths. If a cube converted with --merge-rects comes out with
# faces half/double size or rotated 90 degrees, adjust these rather than the
# geometry code.
SQUARE_CALIBRATION = {
    "width_factor": 1.0,   # multiply Width by this (2.0 if BD wants half-widths doubled)
    "length_factor": 1.0,  # multiply Length by this
    "swap_axes": False,    # True if BD's Width runs along our local Z instead of X
    # Where the panel's geometric centre sits relative to BD's pivot, in
    # METRES along (local X, local Z), independent of Width/Length and of
    # --scale. Calibrated in-game 2026-08 with 2x6, 1x3 and 0.5x1.5 panels:
    # the centre is always 1.0 m from the pivot along +Z. That's consistent
    # with a 2 m stock panel model whose origin is on one edge, scaled about
    # its own centre rather than its origin.
    "centre_from_pivot_m": (0.0, 1.0),
}


def _square_pivot_offset_local(
    dims: Tuple[float, float, float], scale_factor: float
) -> Tuple[float, float, float]:
    """Local-frame vector from BD's pivot to the panel centre, in metres.
    A fixed distance in BD's model space: it does not depend on the panel's
    size or on --scale."""
    ox, oz = SQUARE_CALIBRATION["centre_from_pivot_m"]
    return (float(ox), 0.0, float(oz))


def _calculate_scaled_panel_dimensions(
    panel_dims: Tuple[float, float, float],
    scale_factor: float,
    kind: str = "scalene",
) -> Tuple[float, float, float]:
    """
    Scale panel dimensions by the given scale factor.

    BD Armory expects dimensions to be 2x the half-widths.
    This function handles the scaling and BD conversion correctly.
    """
    in_length, in_width, in_scalene_width = panel_dims

    if kind == "square":
        cal = SQUARE_CALIBRATION
        L = float(in_length) * scale_factor * cal["length_factor"]
        W = float(in_width) * scale_factor * cal["width_factor"]
        if cal["swap_axes"]:
            L, W = W, L
        return L, W, W

    # Scale the length
    out_length = float(in_length) * scale_factor
    current_base_total = float(in_width) + float(in_scalene_width)

    if current_base_total > 0:
        # Calculate proportion of each segment
        left_proportion = float(in_width) / current_base_total

        # For BD Armory: handle symmetric vs asymmetric triangles
        if abs(left_proportion - 0.5) < 0.01:  # Nearly symmetric (within 1%)
            # Symmetric triangle: BD Armory expects 2x the half-width values
            out_width = float(in_width) * scale_factor * 2.0
            out_scalene_width = float(in_scalene_width) * scale_factor * 2.0
        else:
            # Asymmetric triangle: BD Armory expects 2x the half-width values
            out_width = float(in_width) * scale_factor * 2.0
            out_scalene_width = float(in_scalene_width) * scale_factor * 2.0
    else:
        out_width = scale_factor
        out_scalene_width = scale_factor

    return out_length, out_width, out_scalene_width


def _generate_craft_header(root_id: int, persistent_id: int) -> list[str]:
    """Generate the craft file header lines."""
    return [
        f"ship = SlopForge_{root_id}",
        "version = 1.12.5",
        "description =",
        "type = SPH",
        "size = 2,2,2",
        "steamPublishedFileId = 0",
        f"persistentId = {persistent_id}",
        "rot = 0,0,0,0",
        "missionFlag = Squad/Flags/default",
        "vesselType = Debris",
        "OverrideDefault = False,False,False,False",
        "OverrideActionControl = 0,0,0,0",
        "OverrideAxisControl = 0,0,0,0",
        "OverrideGroupNames = ,,,",
    ]


def _part_name(panel: Panel) -> str:
    return "BD.PanelArmor" if panel.kind == "square" else "BD.PanelArmorIsoTri"


def _pair_mirrored_panels(panels: list, mirror_plane, armor_thickness_mm: float = 25.0) -> Dict[int, int]:
    """Match each panel to its reflected twin across the mirror plane.

    A mirrored model is mirrored as a mesh before it is turned into plates,
    so the twins come out geometrically exact: reflecting a plate's centroid
    across the plane lands on its twin's. Twins must also be the same part
    with the same dimensions (a triangle's two base segments swap sides in
    the mirror) and the same thickness. Plates lying on the plane, and plates
    whose region was re-triangulated across the seam, get no twin, like a
    part placed without symmetry in the SPH. Returns {index: twin}, both ways.
    """
    from scipy.spatial import cKDTree

    n = len(panels)
    if n == 0 or mirror_plane is None:
        return {}
    ax, val = int(mirror_plane.axis), float(mirror_plane.value)
    cents = np.array([
        np.asarray(p.vertices, float).mean(axis=0) if p.vertices is not None and len(p.vertices)
        else np.asarray(p.center, float)
        for p in panels
    ])
    refl = cents.copy()
    refl[:, ax] = 2.0 * val - refl[:, ax]
    tree = cKDTree(cents)

    def thick(p):
        return float((p.meta or {}).get("thickness_mm") or armor_thickness_mm)

    pairs: Dict[int, int] = {}
    for i in range(n):
        if i in pairs:
            continue
        pi = panels[i]
        size = float(max(pi.dims))
        tol = 1e-3 + 1e-4 * size
        if abs(cents[i, ax] - val) < tol:
            continue  # on the plane: its own mirror image
        for j in tree.query_ball_point(refl[i], tol):
            if j == i or j in pairs:
                continue
            pj = panels[j]
            if _part_name(pj) != _part_name(pi) or abs(thick(pj) - thick(pi)) > 1e-9:
                continue
            di, dj = np.asarray(pi.dims, float), np.asarray(pj.dims, float)
            if not (np.allclose(di, dj, atol=1e-4) or np.allclose(di, dj[[0, 2, 1]], atol=1e-4)):
                continue
            pairs[i], pairs[j] = j, i
            break
    return pairs


# The craft's root part: a small, very thick BD square panel, so the root is
# the same part family as the hull (paints and behaves like any other plate)
# instead of a stock strutCube truss. The decompiler recognises it by this
# signature (first PART, this part, this size and thickness) and skips it.
ROOT_CUBE = {
    "part": "BD.PanelArmor",
    "size_m": 0.25,         # Width = Length
    "thickness_mm": 250.0,  # = size, so the plate is a cube
}

# Root rotation: 90 deg about X, xyzw. Part positions in a craft are relative
# to this, and the decompiler undoes it, so it must not change.
_ROOT_ROT = (0.707106829, 0.0, 0.0, 0.707106829)


def _quat_matrix_xyzw(x: float, y: float, z: float, w: float) -> np.ndarray:
    """Rotation matrix of a KSP rot quaternion (columns = local axes)."""
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _first_hit(origin: np.ndarray, direction: np.ndarray, tris: np.ndarray) -> Optional[float]:
    """Distance along a ray to the nearest triangle it crosses (Moller-Trumbore,
    vectorised over triangles). None if it hits nothing."""
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    e1, e2 = b - a, c - a
    pv = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, pv)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    tv = origin - a
    u = np.einsum("ij,ij->i", tv, pv) * inv
    qv = np.cross(tv, e1)
    v = (qv @ direction) * inv
    t = np.einsum("ij,ij->i", e2, qv) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
    return float(t[hit].min()) if hit.any() else None


def _root_cube_target(panels: list, start: np.ndarray) -> np.ndarray:
    """Where to put the root cube, in mesh coordinates.

    Starting from the craft centre, recentre along up, across and along
    between the nearest plates on either side (the floor and deck, the two
    sides, ...). On a ship whose centre happens to sit just under an internal
    deck this moves the cube to the middle of the space instead of leaving it
    poking through the deck. An axis whose ray escapes on either side (open
    model) is left alone, so the cube never leaves the hull that way."""
    tri_list = []
    for panel in panels:
        v = np.asarray(panel.vertices, float)
        for k in range(1, len(v) - 1):
            tri_list.append((v[0], v[k], v[k + 1]))
    if not tri_list:
        return np.asarray(start, float)
    tris = np.array(tri_list)
    p = np.asarray(start, float).copy()
    for axis in (2, 0, 1):  # up first: decks are the usual culprit
        d = np.zeros(3)
        d[axis] = 1.0
        up, down = _first_hit(p, d, tris), _first_hit(p, -d, tris)
        if up is not None and down is not None:
            p[axis] += (up - down) / 2.0
    return p


def _root_pivot(centre_ksp: np.ndarray) -> Tuple[float, float, float]:
    """Pivot position that puts the root cube's centre at centre_ksp. BD's
    square sits a fixed distance from its pivot along local +Z
    (SQUARE_CALIBRATION), so without this the cube would hang 1 m below the
    intended spot and could poke out of the floor of a small vehicle."""
    ox, oz = SQUARE_CALIBRATION["centre_from_pivot_m"]
    R = _quat_matrix_xyzw(*_ROOT_ROT)
    p = np.asarray(centre_ksp, float) - R @ np.array([ox, 0.0, oz])
    p[np.abs(p) < 1e-6] = 0.0
    return tuple(float(f"{v:.6g}") for v in p)


def _generate_root_part_lines(
    root_id: int,
    root_pid: int,
    cfg: Dict[str, Any],
    panel_data: list[Tuple[Panel, int, int]],
    root_centre_ksp: Optional[np.ndarray] = None,
) -> list[str]:
    """Generate all lines for the root part (ROOT_CUBE armour cube).
    root_centre_ksp: where the cube's centre goes; defaults to root_offset."""
    if root_centre_ksp is None:
        root_centre_ksp = np.asarray(cfg["root_offset"], float)
    px, py, pz = _root_pivot(root_centre_ksp)
    lines = [
        "PART",
        "{",
        f"\tpart = {ROOT_CUBE['part']}_{root_id}",
        "\tpartName = Part",
        f"\tpersistentId = {root_pid}",
        f"\tpos = {px},{py},{pz}",
        "\tattPos = 0,0,0",
        f"\tattPos0 = {px},{py},{pz}",
        "\trot = " + ",".join(f"{v:.9g}" for v in _ROOT_ROT),
        "\tattRot = 0,0,0,1",
        "\tattRot0 = " + ",".join(f"{v:.9g}" for v in _ROOT_ROT),
        "\tmir = 1,1,1",
        "\tsymMethod = Mirror",
        "\tautostrutMode = Off",
        "\trigidAttachment = False",
        "\tistg = -1",
        "\tresPri = 0",
        "\tdstg = 0",
        "\tsidx = -1",
        "\tsqor = -1",
        "\tsepI = -1",
        "\tattm = 0",
        "\tsameVesselCollision = False",
        "\tmodCost = 0",
        "\tmodMass = 0",
        "\tmodSize = 0,0,0",
    ]

    # Link all panels to root
    for panel, part_id, _ in panel_data:
        lines.append(f"\tlink = {_part_name(panel)}_{part_id}")

    size = ROOT_CUBE["size_m"]
    lines.extend(
        [
            # Same open nodes as every other panel this writer emits
            "\tattN = right,Null_0_0|0|0.5_0|0|1_0|0|0.5_0|0|1",
            "\tattN = top,Null_0_0.25|0|0_1|0|-0.5_0.25|0|0_1|0|-0.5",
            "\tattN = bottom,Null_0_-0.25|0|0_-1|0|-0.5_-0.25|0|0_-1|0|-0.5",
            "\tEVENTS",
            "\t{",
            "\t}",
        ]
    )

    # Panel ACTIONS (the root is a panel now)
    lines.extend(_actions_block_panel())

    lines.extend(
        [
            "\tPARTDATA",
            "\t{",
            "\t}",
            "\t" + _module_hitpoints_panel(ROOT_CUBE["thickness_mm"]),
            "\t" + _module_adjustable_from_dims("square", size, size, size),
            "\t" + _module_mirror(),
            "\t" + _module_variants(),
            "\t" + _module_tu_variant(),
            "\t" + _module_recolor(),
            "}",
        ]
    )

    return lines


def _generate_panel_part_lines(
    panel: Panel,
    part_id: int,
    persistent_id: int,
    root_id: int,
    pos_x: float,
    pos_y: float,
    pos_z: float,
    q_xyzw: Tuple[float, float, float, float],
    cfg: Dict[str, Any],
    scale_factor: float,
    armor_thickness_mm: float = 25.0,
    sym_ref: Optional[str] = None,
) -> list[str]:
    """Generate all lines for a single panel part. sym_ref: the part name of
    this plate's mirror twin, if it has one (KSP links the pair in the SPH)."""
    # Panel part name - isosceles and scalene both use BD.PanelArmorIsoTri
    part_name = _part_name(panel)

    # Calculate scaled dimensions
    out_length, out_width, out_scalene_width = _calculate_scaled_panel_dimensions(
        panel.dims, scale_factor, panel.kind
    )

    # Get attRot values, preferring overrides
    if (
        hasattr(panel, "override_attRot_xyzw")
        and panel.override_attRot_xyzw is not None
    ):
        attRot_xyzw = panel.override_attRot_xyzw
    else:
        attRot_xyzw = cfg.get("attRot", [0, 0, 0, 1])

    if (
        hasattr(panel, "override_attRot0_xyzw")
        and panel.override_attRot0_xyzw is not None
    ):
        attRot0_xyzw = panel.override_attRot0_xyzw
    else:
        attRot0_xyzw = cfg.get("attRot0", [0, 0, 0, 1])

    lines = [
        "PART",
        "{",
        f"\tpart = {part_name}_{part_id}",
        "\tpartName = Part",
        f"\tpersistentId = {persistent_id}",
        f"\tpos = {pos_x},{pos_y},{pos_z}",
        "\tattPos = 0,0,0",
        "\tattPos0 = 0,0,0",
        f"\trot = {q_xyzw[0]},{q_xyzw[1]},{q_xyzw[2]},{q_xyzw[3]}",
        f"\tattRot = {attRot_xyzw[0]},{attRot_xyzw[1]},{attRot_xyzw[2]},{attRot_xyzw[3]}",
        f"\tattRot0 = {attRot0_xyzw[0]},{attRot0_xyzw[1]},{attRot0_xyzw[2]},{attRot0_xyzw[3]}",
        "\tmir = 1,1,1",
        "\tsymMethod = Mirror",
        "\tautostrutMode = Off",
        "\trigidAttachment = False",
        "\tistg = -1",
        "\tresPri = 0",
        "\tdstg = 0",
        "\tsidx = -1",
        "\tsqor = -1",
        "\tsepI = -1",
        "\tattm = 1",
        "\tsameVesselCollision = False",
        "\tmodCost = 5",
        "\tmodMass = 0.0337500013",
        "\tmodSize = 0,0,0",
    ]
    # Mirror twin: same place a hand-built craft puts it (after modSize)
    if sym_ref is not None:
        lines.append(f"\tsym = {sym_ref}")
    lines += [
        f"\tsrfN = srfAttach,{ROOT_CUBE['part']}_{root_id},collider,0|0|0.5,0|0|-1,0|0|0.5",
        "\tattN = right,Null_0_0|0|0.5_0|0|1_0|0|0.5_0|0|1",
        "\tattN = top,Null_0_0.25|0|0_1|0|-0.5_0.25|0|0_1|0|-0.5",
        "\tattN = bottom,Null_0_-0.25|0|0_-1|0|-0.5_-0.25|0|0_-1|0|-0.5",
        "\tEVENTS",
        "\t{",
        "\t}",
    ]

    # Add panel ACTIONS
    lines.extend(_actions_block_panel())

    lines.extend(
        [
            "\tPARTDATA",
            "\t{",
            "\t}",
            "\t" + _module_hitpoints_panel(armor_thickness_mm),
            "\t"
            # Width/scaleneWidth are swapped relative to the non-mirrored convention
            # to compensate for the local-X flip in _calculate_panel_rotation.
            # Flipping local X reverses which base segment is "left" vs "right";
            # swapping these labels restores the triangle's visible shape.
            + _module_adjustable_from_dims(
                panel.kind, out_length, out_width, out_scalene_width
            ),
            "\t" + _module_mirror(),
            "\t" + _module_variants(),
            "\t" + _module_tu_variant(),
            "\t" + _module_recolor(),
            "}",
        ]
    )

    return lines


def write_craft(
    panels: Iterable[Panel],
    output_path: str | Path,
    armor_thickness_mm: float = 25.0,
    armor_type: str = "Hull Steel",
    *,
    apply_centering: bool = True,
    apply_mapping: bool = True,  # Enable to apply scaling from config
    apply_ksp_fix: bool = False,  # ⚠️ LOCKED: DO NOT CHANGE - BREAKS ORIENTATIONS!
    mapping_config_path: Optional[str] = "tools/panel_frame.json",
    flush_outer_face: bool = True,
    scale_factor: Optional[float] = None,
    mirror_plane=None,
) -> None:
    """Write panels to a KSP .craft file matching model exactly.

    scale_factor: if given, overrides dim_scale.scale_factor from the config.

    mirror_plane: the plane a mirrored model was mirrored across (the
    pipeline's result.mirror_plane). Each plate and its reflected twin are
    linked as a mirror-symmetry pair, so they move together in the SPH.

    flush_outer_face: when True (default), every panel is pushed inward by half
    of armor_thickness_mm so its outer face lies on the mesh surface. When
    False, the panel's mid-plane lies on the mesh surface (legacy behaviour),
    which leaves visible wedge gaps at convex creases.
    """

    panels = list(panels)
    if not panels:
        raise ValueError("No panels to write")

    # Load mapping/scaling config
    cfg = (
        _load_panel_frame_config(Path(mapping_config_path))
        if mapping_config_path
        else _load_panel_frame_config(Path("tools/panel_frame.json"))
    )
    if scale_factor is not None:
        cfg.setdefault("dim_scale", {})["scale_factor"] = float(scale_factor)

    # Calculate proper centering from actual panel positions (optional)
    all_centers = np.array([panel.center for panel in panels])
    mesh_centroid = all_centers.mean(axis=0) if apply_centering else np.zeros(3)

    # Use sequential ID generation (BREAKTHROUGH FIX!)
    id_gen = IDGenerator()
    root_id = id_gen.next_part_id()
    root_pid = id_gen.next_persistent_id()
    panel_data = [
        (panel, id_gen.next_part_id(), id_gen.next_persistent_id()) for panel in panels
    ]

    # Mirror symmetry: each plate names its twin (sym = <part>), both ways
    sym_refs: Dict[int, str] = {}
    if mirror_plane is not None:
        for i, j in _pair_mirrored_panels(panels, mirror_plane, armor_thickness_mm).items():
            twin, twin_id, _ = panel_data[j]
            sym_refs[i] = f"{_part_name(twin)}_{twin_id}"

    # Build the craft file
    lines = []

    # Header
    lines.extend(_generate_craft_header(root_id, id_gen.next_persistent_id()))

    # Root part
    # Root cube: in the middle of the open space around the craft centre,
    # mapped to KSP exactly as panel centres are
    target = _root_cube_target(panels, mesh_centroid)
    if apply_centering:
        s_pos = float(cfg.get("dim_scale", {}).get("scale_factor", 1.0))
        root_centre = np.array([
            -(target[0] - mesh_centroid[0]) * s_pos,
            cfg["root_offset"][1] + (target[1] - mesh_centroid[1]) * s_pos,
            (target[2] - mesh_centroid[2]) * s_pos,
        ])
    else:
        root_centre = np.array([-target[0], target[1], target[2]]) + np.asarray(cfg["root_offset"], float)
    lines.extend(_generate_root_part_lines(root_id, root_pid, cfg, panel_data, root_centre))

    # Get scaling configuration once for both positions and dimensions
    ds = cfg.get("dim_scale", {"scale_factor": 1.0})
    scale_factor = float(ds.get("scale_factor", 1.0))

    # Half plate thickness in metres. BD's visual plate thickness tracks
    # ArmorThickness (mm), and the plate is centred on the part origin, so
    # half of it sits proud of the mesh surface unless we push it inward.
    # Deliberately NOT multiplied by scale_factor: the mesh scales, the plate
    # does not.
    thickness_offset_m = (armor_thickness_mm / 2000.0) if flush_outer_face else 0.0

    # PANEL PARTS
    for idx, (panel, part_id, persistent_id) in enumerate(panel_data):
        # Allow explicit overrides for precision tests (e.g., tetrahedron 1:1)
        if panel.override_pos is not None:
            pos_x, pos_y, pos_z = panel.override_pos
            pos_x_off, pos_y_off, pos_z_off = pos_x, pos_y, pos_z
        else:
            # Square panels: BD's pivot is on an edge, not at the centre
            extra = (
                _square_pivot_offset_local(panel.dims, scale_factor)
                if panel.kind == "square"
                else (0.0, 0.0, 0.0)
            )
            # flip_side (editor): thickness goes to the other side of the
            # mesh surface. Flush places the outer face on the mesh by moving
            # inward t/2; flipped moves outward t/2 instead.
            own_mm = (panel.meta or {}).get("thickness_mm")
            t_here = (own_mm / 2000.0 if flush_outer_face else 0.0) if own_mm else thickness_offset_m
            t_off = -t_here if "flip_side" in (panel.tags or ()) else t_here
            pos_x, pos_y, pos_z, pos_x_off, pos_y_off, pos_z_off = (
                _calculate_panel_position(
                    panel,
                    mesh_centroid,
                    cfg,
                    apply_centering,
                    apply_ksp_fix,
                    t_off,
                    extra,
                )
            )

        # Calculate rotation
        if panel.override_rot_xyzw is not None:
            q_xyzw = panel.override_rot_xyzw
        else:
            q_xyzw = _calculate_panel_rotation(panel, cfg, apply_mapping)

        # Generate this panel's lines
        panel_lines = _generate_panel_part_lines(
            panel,
            part_id,
            persistent_id,
            root_id,
            pos_x_off,
            pos_y_off,
            pos_z_off,
            q_xyzw,
            cfg,
            scale_factor,
            (panel.meta or {}).get("thickness_mm") or armor_thickness_mm,
            sym_ref=sym_refs.get(idx),
        )
        lines.extend(panel_lines)

    # Write file with CRLF line endings (Windows format)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Join with \r\n for Windows line endings and add final newline
    content = "\r\n".join(lines) + "\r\n"

    # Write with explicit encoding (newline parameter not available in older Python)
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print(f"Generated craft file: {output_path} (with CRLF line endings)")
