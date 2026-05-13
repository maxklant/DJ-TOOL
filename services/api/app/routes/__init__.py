from app.routes.review import router as review_router
from app.routes.spectrogram import router as spectrogram_router
from app.routes.system import router as system_router
from app.routes.tracks import router as tracks_router

__all__ = ["review_router", "spectrogram_router", "system_router", "tracks_router"]
