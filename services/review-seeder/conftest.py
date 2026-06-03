"""Service-root conftest. Mirrors scoring-worker's: ensures the test process
can import `app.*`, `db.*` (from services/api/db), and `shared.*` without
per-file path shims. The Dockerfile copies services/api/db into /app/db so
runtime imports match."""
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = SERVICE_ROOT.parent.parent
API_SERVICE_ROOT = REPO_ROOT / "services" / "api"

for path in (str(SERVICE_ROOT), str(API_SERVICE_ROOT), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)
