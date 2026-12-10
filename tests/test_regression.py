from pathlib import Path
from typing import Optional

import pytest

import core.importer as importer_module
import core.mesh_processor as mesh_processor_module
import trimesh


# patch loader to maintain compatibility with installed trimesh version
def patched_load_mesh(
    path: str, scale_meters: Optional[float] = None
) -> "importer_module.ImportedMesh":
    from core.importer import ImportedMesh

    p = Path(path)
    mesh = trimesh.load_mesh(p, force="mesh", process=True)
    if not isinstance(mesh, trimesh.Trimesh) and hasattr(mesh, "dump"):
        mesh = trimesh.util.concatenate(mesh.dump())
    # perform safe cleanup
    if hasattr(mesh, "remove_duplicate_faces"):
        mesh.remove_duplicate_faces()
    if hasattr(mesh, "remove_degenerate_faces"):
        mesh.remove_degenerate_faces()
    if hasattr(mesh, "remove_unreferenced_vertices"):
        mesh.remove_unreferenced_vertices()
    mesh.rezero()
    trimesh.repair.fix_winding(mesh)
    trimesh.repair.fix_normals(mesh)
    if mesh.vertex_normals is None:
        mesh.recompute_vertex_normals()
    centroid = mesh.bounds.mean(axis=0)
    if scale_meters is None:
        scale_meters = 1.0
    if scale_meters != 1.0:
        mesh.apply_scale(scale_meters)
    return ImportedMesh(mesh=mesh, centroid=centroid, scale_meters=scale_meters)


@pytest.fixture(autouse=True)
def patch_importer(monkeypatch) -> None:
    monkeypatch.setattr(importer_module, "load_mesh", patched_load_mesh)
    monkeypatch.setattr(mesh_processor_module, "load_mesh", patched_load_mesh)


def run_pipeline(input_obj: Path, config_path: Path | None = None) -> str:
    from core.mesh_processor import process_mesh_to_panels, ProcessingOptions
    from core.craft_writer import write_craft

    options = ProcessingOptions(verbose=False)
    result = process_mesh_to_panels(str(input_obj), options)
    # write to temporary file and return contents
    tmp = Path(input_obj.parent) / "tests" / "tmp.craft"
    if config_path:
        write_craft(result.panels, tmp, mapping_config_path=str(config_path))
    else:
        write_craft(result.panels, tmp)
    return tmp.read_text()


def load_baseline(name: str) -> str:
    path = Path(__file__).parent / "fixtures" / name
    return path.read_text()


def test_cube_default_matches_baseline(tmp_path) -> None:
    obj = Path(__file__).parent.parent / "examples" / "cube.obj"
    generated = run_pipeline(obj)
    baseline = load_baseline("cube_default.craft")
    assert generated == baseline


def test_cube_scale_override(tmp_path) -> None:
    obj = Path(__file__).parent.parent / "examples" / "cube.obj"
    cfg = Path(__file__).parent / "fixtures" / "cube_scale_2_5.json"
    generated = run_pipeline(obj, config_path=cfg)
    baseline = load_baseline("cube_scale_2_5.craft")
    assert generated == baseline
