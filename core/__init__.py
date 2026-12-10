"""
SlopForge Core - Main API for converting 3D models to KSP BD Armory panels.
"""

from __future__ import annotations

from .mesh_processor import process_mesh_to_panels, ProcessingOptions, ProcessingResult
from .craft_writer import write_craft
from .panels import Panel


# Main public API
def convert_mesh_to_craft(
    input_path: str,
    output_path: str,
    target_parts: int = 100,
    armor_thickness_mm: float = 25.0,
    armor_type: str = "Hull Steel",
    verbose: bool = True,
) -> ProcessingResult:
    """
    Convert a 3D mesh (OBJ/STL) to a KSP craft file with BD Armory panels.

    This is the main high-level API that combines mesh processing and craft generation.

    Args:
        input_path: Path to OBJ or STL file
        output_path: Path for output .craft file
        target_parts: Target number of parts (will be optimized with symmetry)
        armor_thickness_mm: Armor thickness in millimeters
        armor_type: Armor material type
        verbose: Print progress information

    Returns:
        ProcessingResult with panels and statistics
    """
    options = ProcessingOptions(target_parts=target_parts, verbose=verbose)

    result = process_mesh_to_panels(input_path, options)

    write_craft(
        result.panels,
        output_path,
        armor_thickness_mm=armor_thickness_mm,
        armor_type=armor_type,
    )

    return result


__all__ = [
    "convert_mesh_to_craft",
    "process_mesh_to_panels",
    "ProcessingOptions",
    "ProcessingResult",
    "write_craft",
    "Panel",
]
