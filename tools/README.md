# tools/

Runtime config and validation utilities.

## Files

**`panel_frame.json`** — Coordinate system mappings used by the craft writer at runtime. Don't modify this unless you're intentionally changing how panel orientations are calculated (see `ORIENTATION_LOCK_CONFIG.md` first).

**`verify_craft.py`** — Validates and compares KSP craft files. Useful for regression testing after changes.

```bash
# Validate a single file
python tools/verify_craft.py output/my_ship.craft

# Compare two files
python tools/verify_craft.py reference.craft generated.craft
```

## Archived tools

Old debug/analysis scripts have been moved to `archive/tools/` if you need them.
