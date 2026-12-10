# Orientation Protection

Panel orientation is controlled by a specific combination of settings. Breaking any one of them produces panels that face the wrong way. The full details are in `ORIENTATION_LOCK_CONFIG.md`.

## Safe to change

- Panel dimension scaling (length/width multipliers in `craft_writer.py`)
- Position scaling and root offsets
- Armor thickness and material

## Don't touch without reading the config doc first

- Triangle normal calculation (`core/tri_to_panel.py`)
- Basis construction (X/Y/Z axis assignments)
- Coordinate transforms (S matrix, KSP fix flag)
- Symmetry/mirroring system

## Before making changes in those areas

Run the regression tests to get a baseline:

```bash
pytest tests/
```

If orientations break after a change, `ORIENTATION_LOCK_CONFIG.md` has the exact working settings to restore.
