"""Service-root conftest. Centralizes sys.path setup so every test directory
under services/api/ can import `app.*`, `db.*`, and `shared.*` without each
needing its own path-shim block.
"""
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = SERVICE_ROOT.parent.parent

for path in (str(SERVICE_ROOT), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)
