"""Production FingerprintMatcher — wraps `acoustid.compare_fingerprints`.

Requires libchromaprint (the C library) at import time; the apt package
`libchromaprint1` provides it on Debian/Ubuntu images. The Python binding
(`pyacoustid` → `acoustid.py` + `chromaprint.py`) loads libchromaprint
via ctypes; if it's missing the import raises ImportError.

Tests use a stub from conftest.py; production calls `AcoustidMatcher()`.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("fingerprint-worker.matcher")


class AcoustidMatcher:
    """`FingerprintMatcher` implementation backed by acoustid.

    `acoustid.compare_fingerprints` accepts `(duration, fingerprint_str)`
    tuples but internally uses ONLY the fingerprint string — the duration
    arg is a historical relic of `acoustid.fingerprint_file`'s return type.
    We pass `(0, fp)` since we know it's ignored, and document the convention
    so future maintainers don't add the duration arg by mistake.
    """

    def similarity(self, fp_a: str, fp_b: str) -> float:
        if not fp_a or not fp_b:
            return 0.0
        # Lazy import — libchromaprint may not be on PATH in local-dev
        # environments. The Docker image installs it; unit tests use the
        # stub matcher and never call this method.
        import acoustid  # type: ignore[import-not-found]

        try:
            score = acoustid.compare_fingerprints((0, fp_a), (0, fp_b))
        except Exception as exc:
            logger.warning(
                "fingerprint_compare_failed",
                extra={"error": str(exc)},
            )
            return 0.0
        return max(0.0, min(1.0, float(score)))


__all__ = [
    "AcoustidMatcher",
]
