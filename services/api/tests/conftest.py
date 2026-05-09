import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_ROOT = Path(__file__).resolve().parents[1]

# Make `shared.*` (repo root) and `app.*` (services/api) importable when pytest
# is invoked from any cwd, e.g. `pytest services/api/tests` from the repo root.
for path in (str(REPO_ROOT), str(SERVICE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

# Provide dummy URLs so importing app.main -> shared.config doesn't require a
# real .env. Tests override the redis/pg dependencies before any /health call.
os.environ.setdefault("POSTGRES_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
