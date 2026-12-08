"""Pytest configuration for experiment tests."""

import sys
from pathlib import Path

_EXPERIMENTS_DIR = Path(__file__).resolve().parents[1]
# The backend folder makes `tests.audio_fixtures` importable, so experiment tests build their
# synthetic clips with the same helpers as the backend tests.
_BACKEND_DIR = _EXPERIMENTS_DIR.parent / "backend"
for _folder in (str(_BACKEND_DIR), str(_EXPERIMENTS_DIR)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)
