#!/usr/bin/env python3
"""Decompile a KSP .craft into an OBJ of its BD armour plates, for Blender.

    python craft_to_obj.py output/tank.craft
    python craft_to_obj.py "C:/KSP/saves/x/Ships/SPH/MyShip.craft" -o myship.obj --solid

Any craft works, SlopForge output or hand-built. Non-armour parts are skipped.
Each plate becomes its own OBJ object, named after the part.
"""
import argparse
from pathlib import Path

from core.craft_reader import craft_to_obj


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("craft")
    ap.add_argument("-o", "--output", help="OBJ path (default: output/<craft name>.obj)")
    ap.add_argument("--surface", choices=["outer", "mid", "inner"], default="outer",
                    help="Which face of each plate becomes the mesh (default outer = the surface SlopForge placed it on)")
    ap.add_argument("--solid", action="store_true", help="Write each plate as a closed thin box with its real thickness")
    ap.add_argument("--no-recentre", action="store_true", help="Keep KSP vessel coordinates (default recentres on the plates)")
    ap.add_argument("--square-pivot", choices=["auto", "centre", "edge"], default="auto",
                    help="Where BD.PanelArmor's plate sits relative to its pivot: 'centre' (some BD builds) or 'edge' "
                    "(centre 1 m along +Z; the build SlopForge writes for). Default: detect from the craft")
    a = ap.parse_args()
    out = Path(a.output) if a.output else Path("output") / (Path(a.craft).stem + ".obj")
    out.parent.mkdir(parents=True, exist_ok=True)
    sq = {"auto": None, "centre": 0.0, "edge": 1.0}[a.square_pivot]
    c = craft_to_obj(a.craft, out, surface=a.surface, solid=a.solid, recentre=not a.no_recentre, square_centre=sq)
    print(f"{c['plates']} plates ({c['triangles'] - c['right_triangles']} iso/scalene, {c['right_triangles']} right triangles, {c['squares']} squares) -> {out}")
    if c["squares"]:
        fit = c.get("square_fit") or {}
        how = "given" if a.square_pivot != "auto" else ("detected" if fit else "default")
        print(f"square pivot: plate centre {c['square_centre_m']:g} m from pivot ({how}"
              + (f"; corner fit " + ", ".join(f"{z:g}m={n}" for z, n in fit.items()) if fit else "") + ")")
    if c["thicknesses"]:
        print("thicknesses: " + ", ".join(f"{k:g} mm x{v}" for k, v in sorted(c["thicknesses"].items())))
    if c["skipped_parts"]:
        print(f"skipped {len(c['skipped_parts'])} non-armour part(s): " + ", ".join(c["skipped_parts"][:6]) + (" ..." if len(c["skipped_parts"]) > 6 else ""))


if __name__ == "__main__":
    main()
