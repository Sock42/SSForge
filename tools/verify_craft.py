from __future__ import annotations

import argparse
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional, Tuple


NODE_KEYWORDS = {"PART", "MODULE", "EVENTS", "ACTIONS", "PARTDATA", "UPGRADESAPPLIED"}


@dataclass
class Node:
    name: str
    kv: Dict[str, List[str]] = field(default_factory=dict)
    children: List["Node"] = field(default_factory=list)

    def add_kv(self, key: str, value: str) -> None:
        self.kv.setdefault(key, []).append(value)

    def find_children(self, name: str) -> List["Node"]:
        return [c for c in self.children if c.name == name]


@dataclass
class ParseResult:
    root: Node
    balanced: bool
    open_count: int
    close_count: int


def parse_craft(path: Path) -> ParseResult:
    text = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    root = Node("ROOT")
    stack: List[Node] = [root]
    pending_name: Optional[str] = None
    open_count = close_count = 0

    for raw in text:
        line = raw.strip()
        if not line:
            continue

        if line in NODE_KEYWORDS:
            pending_name = line
            continue

        if line == "{":
            open_count += 1
            node = Node(pending_name or "UNKNOWN")
            stack[-1].children.append(node)
            stack.append(node)
            pending_name = None
            continue

        if line == "}":
            close_count += 1
            if len(stack) > 1:
                stack.pop()
            continue

        # key = value lines
        if "=" in line:
            # keep original spacing after '=' for value
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            stack[-1].add_kv(key, value)
            continue

        # sym without '='? (rare)
        # otherwise ignore

    return ParseResult(
        root=root,
        balanced=(open_count == close_count),
        open_count=open_count,
        close_count=close_count,
    )


def normalize_part_id(part_value: str) -> str:
    # BD.PanelArmorIsoTri_4293024362 -> BD.PanelArmorIsoTri_*
    return re.sub(r"_[0-9]+$", "_*", part_value)


def _parse_vector(value: Optional[str]) -> Optional[Tuple[float, ...]]:
    """Parse comma-separated numeric lists into a tuple of floats.

    Returns None if the value is missing or malformed.
    """
    if value is None:
        return None
    try:
        parts = [p.strip() for p in value.split(",")]
        return tuple(float(p) for p in parts if p != "")
    except Exception:
        return None


def _quat_angle_deg(
    q1: Tuple[float, float, float, float], q2: Tuple[float, float, float, float]
) -> float:
    """Return the smallest angular difference in degrees between two quaternions.

    KSP stores quaternions as x,y,z,w.
    The angle between unit quaternions is: 2 * acos(|dot(q1, q2)|).
    """

    # Normalize and ensure same handedness via absolute dot product
    def norm(q):
        x, y, z, w = q
        m = math.sqrt(x * x + y * y + z * z + w * w)
        if m == 0:
            return (0.0, 0.0, 0.0, 1.0)
        return (x / m, y / m, z / m, w / m)

    a = norm(q1)
    b = norm(q2)
    dot = abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3])
    dot = max(-1.0, min(1.0, dot))
    angle_rad = 2.0 * math.acos(dot)
    return math.degrees(angle_rad)


def compare_nodes(
    expected: Node,
    actual: Node,
    ignore_ids: bool,
    float_tol: float,
    pos_tol: float,
    rot_deg_tol: float,
    size_tol: float,
    align_by_type: bool,
    match_by_pos: bool,
    ignore_sym_count: bool,
    ignore_attrots: bool,
) -> List[str]:
    issues: List[str] = []

    # Compare top-level keys presence
    exp_keys = set(expected.kv.keys())
    act_keys = set(actual.kv.keys())
    for missing in sorted(exp_keys - act_keys):
        issues.append(f"Missing key in actual root: {missing}")
    for extra in sorted(act_keys - exp_keys):
        issues.append(f"Extra key in actual root: {extra}")

    # Compare PART counts
    exp_parts = expected.find_children("PART")
    act_parts = actual.find_children("PART")
    if len(exp_parts) != len(act_parts):
        issues.append(
            f"PART count differs (expected {len(exp_parts)}, actual {len(act_parts)})"
        )

    # Optionally align parts by normalized type (e.g., BD.PanelArmorIsoTri_*), then by index.
    # The root (first PART) always stays first.
    def key_for_alignment(n: Node, root_part=None) -> Tuple[int, str, str]:
        part = n.kv.get("part", [""])[0]
        # Root-first ordering helper
        root_rank = 0 if n is root_part else 1
        return (root_rank, normalize_part_id(part), part)

    if align_by_type:
        exp_parts_sorted = sorted(exp_parts, key=lambda n: key_for_alignment(n, exp_parts[0] if exp_parts else None))
        act_parts_sorted = sorted(act_parts, key=lambda n: key_for_alignment(n, act_parts[0] if act_parts else None))
    else:
        exp_parts_sorted = exp_parts
        act_parts_sorted = act_parts

    # Optional: remap by nearest position to account for ordering differences
    if match_by_pos:

        def get_pos(n: Node) -> Optional[Tuple[float, float, float]]:
            v = n.kv.get("pos", [None])[0]
            return _parse_vector(v) if v else None

        exp_pos = [get_pos(n) for n in exp_parts_sorted]
        act_pos = [get_pos(n) for n in act_parts_sorted]
        # Build greedy mapping from expected to actual by nearest pos (skip None)
        used = set()
        remapped: List[Node] = []
        for ep in exp_pos:
            best_j = None
            best_d = float("inf")
            if ep is None:
                # Keep original order if missing
                for j in range(len(act_parts_sorted)):
                    if j not in used:
                        best_j = j
                        break
            else:
                for j, ap in enumerate(act_pos):
                    if j in used or ap is None:
                        continue
                    d = math.dist(ep, ap)
                    if d < best_d:
                        best_d = d
                        best_j = j
            if best_j is None:
                # Fallback
                for j in range(len(act_parts_sorted)):
                    if j not in used:
                        best_j = j
                        break
            used.add(best_j)
            remapped.append(act_parts_sorted[best_j])
        act_parts_sorted = remapped

    # Compare each PART
    count = min(len(exp_parts_sorted), len(act_parts_sorted))
    for i in range(count):
        e = exp_parts_sorted[i]
        a = act_parts_sorted[i]
        issues.extend(
            compare_part(
                e,
                a,
                ignore_ids,
                float_tol,
                pos_tol,
                rot_deg_tol,
                size_tol,
                index=i,
                ignore_sym_count=ignore_sym_count,
                ignore_attrots=ignore_attrots,
            )
        )

    return issues


def compare_part(
    e: Node,
    a: Node,
    ignore_ids: bool,
    float_tol: float,
    pos_tol: float,
    rot_deg_tol: float,
    size_tol: float,
    index: int,
    ignore_sym_count: bool = False,
    ignore_attrots: bool = False,
) -> List[str]:
    issues: List[str] = []

    def val(node: Node, key: str) -> Optional[str]:
        vals = node.kv.get(key)
        return vals[0] if vals else None

    ep = val(e, "part")
    ap = val(a, "part")
    if ep and ap:
        if ignore_ids:
            if normalize_part_id(ep) != normalize_part_id(ap):
                issues.append(f"PART[{index}] type mismatch: {ep} vs {ap}")
        else:
            if ep != ap:
                issues.append(f"PART[{index}] part field differs: {ep} vs {ap}")
    elif ep != ap:
        issues.append(f"PART[{index}] part field missing/mismatch: {ep} vs {ap}")

    # Required keys seen in working files
    required_keys = [
        "pos",
        "attPos",
        "attPos0",
        "rot",
        "attRot",
        "attRot0",
        "mir",
        "symMethod",
        "autostrutMode",
        "rigidAttachment",
        "istg",
        "resPri",
        "dstg",
        "sidx",
        "sqor",
        "sepI",
        "attm",
        "sameVesselCollision",
        "modCost",
        "modMass",
        "modSize",
    ]
    for k in required_keys:
        if k not in a.kv:
            issues.append(f"PART[{index}] missing key: {k}")

    # Numeric vector comparisons for placement/orientation
    # pos (x,y,z)
    e_pos = _parse_vector(val(e, "pos"))
    a_pos = _parse_vector(val(a, "pos"))
    if e_pos and a_pos and len(e_pos) == 3 and len(a_pos) == 3:
        diffs = [abs(e_pos[i] - a_pos[i]) for i in range(3)]
        if max(diffs) > pos_tol:
            issues.append(
                f"PART[{index}] pos differs beyond tol (max |Δ|={max(diffs):.6g}): expected {e_pos}, actual {a_pos}"
            )

    # rot, attRot, attRot0 as quaternions (x,y,z,w)
    for rk in ("rot", "attRot", "attRot0"):
        ev = _parse_vector(val(e, rk))
        av = _parse_vector(val(a, rk))
        if ev and av and len(ev) == 4 and len(av) == 4:
            if ignore_attrots and rk in ("attRot", "attRot0"):
                continue
            ang = _quat_angle_deg(ev, av)
            if ang > rot_deg_tol:
                issues.append(
                    f"PART[{index}] {rk} differs by {ang:.3f}° (> {rot_deg_tol}°): expected {ev}, actual {av}"
                )

    # srfN/attN/link/sym presence counts
    for k in ["srfN", "attN", "link", "sym"]:
        exp = len(e.kv.get(k, []))
        act = len(a.kv.get(k, []))
        if exp != act:
            if k == "sym" and ignore_sym_count:
                continue
            issues.append(
                f"PART[{index}] count mismatch for {k}: expected {exp}, actual {act}"
            )

    # Module names present
    e_mods = [m for m in e.children if m.name == "MODULE"]
    a_mods = [m for m in a.children if m.name == "MODULE"]

    def mod_names(nodes: List[Node]) -> List[str]:
        return [(n.kv.get("name", ["UNKNOWN"])[0]) for n in nodes]

    en = mod_names(e_mods)
    an = mod_names(a_mods)
    missing_mods = set(en) - set(an)
    extra_mods = set(an) - set(en)
    for m in sorted(missing_mods):
        issues.append(f"PART[{index}] missing MODULE: {m}")
    for m in sorted(extra_mods):
        issues.append(f"PART[{index}] extra MODULE: {m}")

    # Compare BDAdjustableArmor dimensions if present (Width/Length/scaleneWidth)
    def find_module(node: Node, name: str) -> Optional[Node]:
        for m in node.children:
            if m.name == "MODULE" and m.kv.get("name", [None])[0] == name:
                return m
        return None

    e_adj = find_module(e, "BDAdjustableArmor")
    a_adj = find_module(a, "BDAdjustableArmor")
    if e_adj and a_adj:
        for dim_key in ("Width", "Length", "scaleneWidth"):
            ev = e_adj.kv.get(dim_key, [None])[0]
            av = a_adj.kv.get(dim_key, [None])[0]
            try:
                if ev is not None and av is not None:
                    if abs(float(ev) - float(av)) > size_tol:
                        issues.append(
                            f"PART[{index}] BDAdjustableArmor {dim_key} differs (> {size_tol}): expected {ev}, actual {av}"
                        )
            except Exception:
                # Non-float or missing; ignore
                pass

    return issues


def main() -> None:
    p = argparse.ArgumentParser(description="Verify KSP .craft structure differences")
    p.add_argument("--expected", required=True, help="Path to reference .craft")
    p.add_argument("--actual", required=True, help="Path to generated .craft")
    p.add_argument(
        "--ignore-ids", action="store_true", help="Ignore numeric suffixes in part IDs"
    )
    p.add_argument(
        "--float-tol", type=float, default=1e-6, help="Float tolerance (reserved)"
    )
    p.add_argument(
        "--pos-tol",
        type=float,
        default=1e-2,
        help="Absolute tolerance for pos (per component)",
    )
    p.add_argument(
        "--rot-deg-tol",
        type=float,
        default=2.0,
        help="Angular tolerance in degrees for quaternion comparison",
    )
    p.add_argument(
        "--size-tol",
        type=float,
        default=1e-2,
        help="Tolerance for BDAdjustableArmor dimensions",
    )
    p.add_argument(
        "--align-by-type",
        action="store_true",
        help="Align PARTs by normalized type before comparing",
    )
    p.add_argument(
        "--match-by-pos",
        action="store_true",
        help="Greedily match expected to actual parts by nearest pos to ignore ordering differences",
    )
    p.add_argument(
        "--ignore-sym-count",
        action="store_true",
        help="Ignore mismatches in sym count during comparison",
    )
    p.add_argument(
        "--ignore-attrots",
        action="store_true",
        help="Ignore attRot/attRot0 quaternion comparisons",
    )
    args = p.parse_args()

    exp = parse_craft(Path(args.expected))
    act = parse_craft(Path(args.actual))

    if not exp.balanced:
        print(
            f"ERROR: expected file braces unbalanced ({exp.open_count} '{{' vs {exp.close_count} '}}')"
        )
    if not act.balanced:
        print(
            f"ERROR: actual file braces unbalanced ({act.open_count} '{{' vs {act.close_count} '}}')"
        )

    issues = compare_nodes(
        exp.root,
        act.root,
        ignore_ids=args.ignore_ids,
        float_tol=args.float_tol,
        pos_tol=args.pos_tol,
        rot_deg_tol=args.rot_deg_tol,
        size_tol=args.size_tol,
        align_by_type=args.align_by_type,
        match_by_pos=args.match_by_pos,
        ignore_sym_count=args.ignore_sym_count,
        ignore_attrots=args.ignore_attrots,
    )
    if issues:
        print("DIFFS FOUND:")
        for line in issues:
            print(" -", line)
    else:
        print("No structural differences detected (within chosen options)")


if __name__ == "__main__":
    main()
