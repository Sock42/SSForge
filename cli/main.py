"""
Deprecated: Use slopforge.py instead.

This module is maintained for backward compatibility only.
All CLI logic has been consolidated into slopforge.py.

To use SlopForge, run:
    python slopforge.py -i input.obj -o output.craft

Or as a module:
    python -m cli.main --input input.obj --output output.craft
"""

from __future__ import annotations

import sys

# Import the main CLI from slopforge
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))
from slopforge import main


if __name__ == "__main__":
    main()
