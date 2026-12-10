"""Shared test helpers.

Real models (MTLB, Leahy, the Hatsuyuki halves, the Jean Bart craft) are not
distributed with the repo. Tests that use them look for the file in
`models/`, the repo root, or `tests/fixtures/private/` and are skipped when
it isn't there, so they run on a machine that has the models and the rest of
the suite (tests/test_synthetic.py) covers the same behaviours without them.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SEARCH = [ROOT / "models", ROOT, ROOT / "tests" / "fixtures" / "private"]


def model(*names: str) -> str:
    """Path to the first of `names` found in the model folders, else skip."""
    for name in names:
        for d in SEARCH:
            p = d / name
            if p.exists():
                return str(p)
    pytest.skip(f"model not present: {names[0]} (put it in models/ to run this test)")
