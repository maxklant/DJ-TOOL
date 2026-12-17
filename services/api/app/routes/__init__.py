from app.routes.cover_art import router as cover_art_router
from app.routes.diagnostics import router as diagnostics_router
from app.routes.ingest import router as ingest_router
from app.routes.library import router as library_router
from app.routes.rekordbox_import import router as rekordbox_import_router
from app.routes.sets import router as sets_router
from app.routes.playlists import router as playlists_router
from app.routes.review import router as review_router
from app.routes.spectrogram import router as spectrogram_router
from app.routes.system import router as system_router
from app.routes.tracks import router as tracks_router
from app.routes.wanted import router as wanted_router

__all__ = [
    "cover_art_router",
    "diagnostics_router",
    "ingest_router",
    "library_router",
    "rekordbox_import_router",
    "sets_router",
    "playlists_router",
    "review_router",
    "spectrogram_router",
    "system_router",
    "tracks_router",
    "wanted_router",
]
