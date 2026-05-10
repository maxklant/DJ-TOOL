"""Service-root conftest. Centralizes sys.path so every test directory under
services/normalization-worker/ can import `app.*`, `db.*` (from services/api/db),
and `shared.*` without per-file path shims. The Dockerfile copies
services/api/db into /app/db so the same `from db.X import Y` imports work
both in tests and at runtime.
"""
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = SERVICE_ROOT.parent.parent
API_SERVICE_ROOT = REPO_ROOT / "services" / "api"

for path in (str(SERVICE_ROOT), str(API_SERVICE_ROOT), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)
