from app.routes.ingest import router as ingest_router
from app.routes.review import router as review_router
from app.routes.spectrogram import router as spectrogram_router
from app.routes.system import router as system_router
from app.routes.tracks import router as tracks_router

__all__ = [
    "ingest_router",
    "review_router",
    "spectrogram_router",
    "system_router",
    "tracks_router",
]
