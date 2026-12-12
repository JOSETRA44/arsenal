"""Make the package importable from a bare checkout, without installing it."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
# `from fixtures import fake_workspace` in the end-to-end tests.
sys.path.insert(0, str(ROOT / "tests"))
