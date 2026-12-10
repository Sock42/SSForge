#!/usr/bin/env python3
"""
SlopForge - Simple OBJ to KSP Craft Converter

Usage:
    python slopforge.py -i input.obj -s 0.1 -o output.craft

    -i  --input     Input OBJ file path
    -s  --size      Minimum triangle area (smaller triangles are culled)
    -o  --output    Output craft file name

Examples:
    python slopforge.py -i gorshkov.obj -s 0.1 -o my_gorshkov.craft
    python slopforge.py -i tank.obj -s 0.05 -o armored_tank.craft
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
from core.craft_writer import write_craft
from core.config import SlopForgeConfig
from core.edits import EditSet


def _join_axis_args(argv):
    """argparse treats a value like '-z' as a new flag; join axis flags with
    their value so '--forward -z' works as typed."""
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("--up", "--forward") and i + 1 < len(argv) and argv[i + 1] in ("-x", "-y", "-z"):
            out.append(f"{a}={argv[i + 1]}")
            i += 2
            continue
        out.append(a)
        i += 1
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SlopForge - Convert OBJ meshes to KSP craft files using BD Armory panels",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python slopforge.py -i gorshkov.obj -s 0.1 -o my_gorshkov.craft
  python slopforge.py -i tank.obj -s 0.05 --scale 2.0 -o big_tank.craft
  python slopforge.py -i ship.obj -s 0.01 --scale 0.5 -o small_ship.craft
        """,
    )

    parser.add_argument("-i", "--input", required=True, help="Input OBJ file path")

    parser.add_argument(
        "-s",
        "--size",
        type=float,
        default=0.1,
        help="Minimum triangle area (default: 0.1). Smaller triangles are culled to reduce part count.",
    )

    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output craft file name (will be saved in output/ directory)",
    )

    parser.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="Scale factor for the entire model (default: 1.0). Higher values = larger craft.",
    )

    parser.add_argument(
        "--armor-thickness",
        type=float,
        default=25.0,
        help="Armor plate thickness in mm (default: 25). Sets BD's visual plate "
        "thickness and, with flush mode, the inward offset that keeps panel "
        "outer faces on the mesh surface.",
    )

    parser.add_argument(
        "--no-flush",
        action="store_true",
        help="Legacy placement: put the panel mid-plane on the mesh surface "
        "instead of its outer face. Leaves half-thickness wedges at creases.",
    )

    parser.add_argument(
        "--no-trim-sharp",
        action="store_true",
        help="Disable sharp-crease trimming. By default plates meeting at a "
        "convex crease sharper than 90 degrees are set back so their square "
        "ends don't poke through each other (the crease becomes a flat one "
        "plate thick). Automatically off with --no-flush.",
    )

    parser.add_argument(
        "--rects",
        choices=["off", "pairs", "auto"],
        default=None,
        help="Square panels: 'pairs' merges triangle pairs that already form an "
        "exact rectangle; 'auto' re-tessellates every flat region as the largest "
        "inscribed rectangle(s) plus triangles for the leftovers. Off by default "
        "because triangular panels can be painted individually.",
    )
    parser.add_argument("--merge-rects", action="store_true", help="Same as --rects pairs")
    parser.add_argument(
        "--mirror", choices=["off", "auto", "x", "y", "z"], default=None,
        help="Mirror a half-model across its cut plane before converting. 'auto' "
        "detects the plane from the open boundary; or name the axis.",
    )
    parser.add_argument("--mirror-at", type=float, default=None,
                        help="Explicit plane position for --mirror (default: detected, or the middle when slicing)")
    parser.add_argument("--up", choices=["+x", "-x", "+y", "-y", "+z", "-z"], default=None,
                        help="Which model axis is up (default +z)")
    parser.add_argument("--forward", choices=["+x", "-x", "+y", "-y", "+z", "-z"], default=None,
                        help="Which model axis is forward (default +y)")
    parser.add_argument("--mirror-keep", choices=["+", "-"], default=None,
                        help="Slice a full model at the mirror plane first and keep this side, then mirror it "
                        "(makes a symmetric hull from one side of an asymmetric model)")
    parser.add_argument("--rails", action="store_true",
                        help="Turn loose edges ('l' lines) in an OBJ into runs of armour plates (railings, slat armour)")
    parser.add_argument("--rail-length", type=float, default=0.5,
                        help="Target plate length along each rail, metres (default 0.5)")
    parser.add_argument("--rail-gap", type=float, default=0.0,
                        help="Gap fraction between rail plates: 0 = continuous railing, 0.5 = slat armour (default 0)")
    parser.add_argument("--rail-width", type=float, default=0.25,
                        help="Rail plate width, metres (default 0.25)")
    parser.add_argument("--rail-thickness", type=float, default=None,
                        help="Rail plate thickness, mm (default: same as --armor-thickness)")
    parser.add_argument("--rail-roll", type=float, default=0.0,
                        help="Rotate rail plates about the rail, degrees (0 = as upright as the rail allows)")
    parser.add_argument("--rail-anchor", choices=["inside", "center"], default="inside",
                        help="inside (default): the line is the plate's outer edge and the plate reaches toward the model; "
                             "center: the plate straddles the line")
    parser.add_argument(
        "--rect-min-fraction", type=float, default=0.5,
        help="auto mode: a region is only decomposed if its largest rectangle "
        "covers at least this fraction of it (default 0.5)",
    )

    # Optional advanced parameters (hidden from main help but available)
    parser.add_argument("--armor-type", default="Hull Steel", help=argparse.SUPPRESS)

    return parser.parse_args(_join_axis_args(sys.argv[1:]))


def main() -> None:
    args = parse_args()

    # Load configuration
    config = SlopForgeConfig.from_file("tools/panel_frame.json")
    config.merge_from_args(args)

    # Validate input file exists
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Error: Input file '{args.input}' not found")
        sys.exit(1)

    if input_path.suffix.lower() not in [".obj", ".stl"]:
        print(f"Warning: '{args.input}' doesn't appear to be an OBJ or STL file")

    # Ensure output directory exists
    output_path = Path("output") / args.output
    output_path.parent.mkdir(exist_ok=True)

    print(f"SlopForge - Converting '{args.input}' to KSP craft...")
    print(f"Minimum triangle area: {config.min_triangle_area}")
    print(f"Scale factor: {config.scale_factor}")
    print(f"Armor: {config.armor_type} ({config.armor_thickness_mm}mm)")
    if config.flush_panels:
        print(
            f"Flush mode: panels offset inward {config.armor_thickness_mm / 2:.3g}mm "
            f"so outer faces sit on the mesh surface"
        )
    else:
        print("Flush mode: OFF (panel mid-plane on mesh surface)")
    trim_sharp = config.trim_sharp and config.flush_panels
    print(f"Sharp-crease trim: {'ON' if trim_sharp else 'OFF'}")
    print(f"Rectangles: {config.rect_mode}")
    if config.mirror != "off":
        print(f"Mirror: {config.mirror}" + (f" at {config.mirror_at}" if config.mirror_at is not None else ""))
    print(f"Output: {output_path}")
    print()

    # Configure processing options with the user-specified area threshold
    options = ProcessingOptions(
        target_parts=10000,  # High limit, let area filtering control detail
        verbose=True,
        area_threshold=config.min_triangle_area,
        trim_sharp=trim_sharp,
        plate_thickness_m=config.armor_thickness_mm / 1000.0,
        merge_rectangles=config.merge_rectangles,
        rect_mode=config.rect_mode,
        rect_min_fraction=config.rect_min_fraction,
        mirror=config.mirror,
        mirror_at=config.mirror_at,
        mirror_keep=config.mirror_keep,
        orient_up=config.orient_up,
        orient_forward=config.orient_forward,
        rails=args.rails,
        rail_plate_length_m=args.rail_length,
        rail_gap_fraction=args.rail_gap,
        rail_width_m=args.rail_width,
        rail_thickness_mm=args.rail_thickness,
        rail_roll_deg=args.rail_roll,
        rail_anchor=args.rail_anchor,
    )

    try:
        # Process the mesh (editor edits next to the model are applied if present)
        edits = EditSet.load(input_path)
        if edits.edits:
            print(f"Applying {len(edits.edits)} edit(s) from {EditSet.path_for(input_path).name}")
        result = process_mesh_to_panels(str(input_path), options, edits)

        # Display results
        print()
        print(f"Generated {result.stats['total_panels']} total panels")
        print(
            f"Panel types: "
            f"{result.stats['isosceles_count']} isosceles, "
            f"{result.stats['scalene_count']} scalene, "
            f"{result.stats.get('square_count', 0)} square"
        )
        print(f"Filtered {result.stats['filtered_triangles']} small triangles")

        # Create temporary config with user's scale factor if different from default
        if config.scale_factor != 1.0:
            # Load base config
            base_config_path = Path("tools/panel_frame.json")
            if base_config_path.exists():
                with open(base_config_path, "r") as f:
                    base_config = json.load(f)
            else:
                base_config = {}

            # Update scale factor
            if "dim_scale" not in base_config:
                base_config["dim_scale"] = {}
            base_config["dim_scale"]["scale_factor"] = config.scale_factor

            # Write temporary config
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", delete=False
            ) as temp_config:
                json.dump(base_config, temp_config, indent=2)
                temp_config_path = temp_config.name

            try:
                write_craft(
                    result.panels,
                    str(output_path),
                    armor_thickness_mm=config.armor_thickness_mm,
                    armor_type=config.armor_type,
                    apply_centering=config.apply_centering,
                    apply_mapping=config.apply_mapping,
                    apply_ksp_fix=config.apply_ksp_fix,
                    mapping_config_path=temp_config_path,
                    flush_outer_face=config.flush_panels,
                    mirror_plane=result.mirror_plane,
                )
            finally:
                # Clean up temporary file
                Path(temp_config_path).unlink(missing_ok=True)
        else:
            # Use default config
            write_craft(
                result.panels,
                str(output_path),
                armor_thickness_mm=config.armor_thickness_mm,
                armor_type=config.armor_type,
                apply_centering=config.apply_centering,
                apply_mapping=config.apply_mapping,
                apply_ksp_fix=config.apply_ksp_fix,
                flush_outer_face=config.flush_panels,
                mirror_plane=result.mirror_plane,
            )

        print(f"\nCraft saved: {output_path}")
        print("Made by BritishAmerican and with lots of love and lots of slop. <3")

    except Exception as e:
        print(f"Error during conversion: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
