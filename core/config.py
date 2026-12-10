"""
Configuration management for SlopForge.

Consolidates all configuration options into a single, unified system.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, Any, Optional


@dataclass
class SlopForgeConfig:
    """Unified configuration for SlopForge operations."""

    # Processing options
    min_triangle_area: float = 0.1
    scale_factor: float = 1.0

    # Armor options
    armor_type: str = "Hull Steel"
    armor_thickness_mm: float = 25.0
    # Push panels inward by half the plate thickness so the outer face is flush
    # with the mesh surface (mesh vertices become the outer corners).
    flush_panels: bool = True
    # Set plates back from sharp convex creases so they don't poke through each
    # other. Only meaningful with flush_panels.
    trim_sharp: bool = True
    # Merge exact-rectangle triangle pairs into square BD panels (off: keeps
    # triangles paintable individually).
    merge_rectangles: bool = False
    rect_mode: str = "off"  # off | pairs | auto
    rect_min_fraction: float = 0.5
    mirror: str = "off"  # off | auto | x | y | z
    mirror_at: float = None
    mirror_keep: str = None  # "+" | "-" : slice & keep that side before mirroring
    orient_up: str = "+z"
    orient_forward: str = "+y"

    # Craft generation options
    root_offset: tuple[float, float, float] = (0.0, 15.0, 0.0)

    # Coordinate system options (advanced)
    apply_centering: bool = True
    apply_mapping: bool = True
    apply_ksp_fix: bool = False

    # File paths
    config_path: Optional[str] = "tools/panel_frame.json"

    @classmethod
    def from_file(cls, path: str | Path) -> SlopForgeConfig:
        """Load configuration from JSON file."""
        config_path = Path(path)
        if not config_path.exists():
            return cls()

        try:
            data = json.loads(config_path.read_text())
        except Exception:
            return cls()

        # Extract values from the loaded data
        config = cls()

        # Scale factor
        if "dim_scale" in data and "scale_factor" in data["dim_scale"]:
            config.scale_factor = float(data["dim_scale"]["scale_factor"])

        # Root offset
        if "root_offset" in data:
            offset = data["root_offset"]
            if len(offset) == 3:
                config.root_offset = tuple(float(x) for x in offset)

        return config

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)

    def save_to_file(self, path: str | Path) -> None:
        """Save configuration to JSON file."""
        Path(path).write_text(json.dumps(self.to_dict(), indent=2))

    def merge_from_args(self, args: argparse.Namespace) -> None:
        """Merge CLI arguments into configuration."""
        if hasattr(args, "size") and args.size is not None:
            self.min_triangle_area = args.size
        if hasattr(args, "scale") and args.scale is not None:
            self.scale_factor = args.scale
        if hasattr(args, "armor_type") and args.armor_type is not None:
            self.armor_type = args.armor_type
        if hasattr(args, "armor_thickness") and args.armor_thickness is not None:
            self.armor_thickness_mm = args.armor_thickness
        if getattr(args, "no_flush", False):
            self.flush_panels = False
        if getattr(args, "no_trim_sharp", False):
            self.trim_sharp = False
        if getattr(args, "merge_rects", False):
            self.merge_rectangles = True
            self.rect_mode = "pairs"
        if getattr(args, "rects", None):
            self.rect_mode = args.rects
            self.merge_rectangles = args.rects != "off"
        if getattr(args, "rect_min_fraction", None) is not None:
            self.rect_min_fraction = args.rect_min_fraction
        if getattr(args, "mirror", None):
            self.mirror = args.mirror
        if getattr(args, "mirror_at", None) is not None:
            self.mirror_at = args.mirror_at
        if getattr(args, "mirror_keep", None):
            self.mirror_keep = args.mirror_keep
        if getattr(args, "up", None):
            self.orient_up = args.up
        if getattr(args, "forward", None):
            self.orient_forward = args.forward

    def create_panel_frame_config(self) -> Dict[str, Any]:
        """Create the panel_frame.json structure needed by craft_writer."""
        return {
            "dim_scale": {"scale_factor": self.scale_factor},
            "root_offset": list(self.root_offset),
            # Include other defaults that craft_writer expects
            "S": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "Q_post": [0.0, 0.0, 0.0, 1.0],
            "attRot": [0.0, 0.0, 0.0, 1.0],
            "attRot0": [0.0, 0.0, 0.0, 1.0],
        }
