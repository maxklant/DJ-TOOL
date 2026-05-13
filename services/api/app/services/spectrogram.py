"""Generate a mel-spectrogram PNG from an audio file.

Used on-demand by `GET /tracks/{id}/spectrogram`: the route checks the cache
path first and only invokes this helper on a miss. Render uses matplotlib's
Agg backend so it works in a headless container.
"""
from __future__ import annotations

import logging
from pathlib import Path

import librosa
import matplotlib

matplotlib.use("Agg")  # Headless — must be set before pyplot import.
import matplotlib.pyplot as plt
import numpy as np

logger = logging.getLogger("app.services.spectrogram")

_N_MELS = 128
_FMAX_HZ = 16_000


def generate_spectrogram(audio_path: Path, out_path: Path) -> None:
    """Render a mel spectrogram of `audio_path` to `out_path` as PNG.

    The output is a single dark-themed image with no axes/labels — pure
    visualization. ~600x200 px. Synchronous (CPU-bound). Caller is responsible
    for caching: re-rendering is safe but ~1-2 seconds.
    """
    y, sr = librosa.load(str(audio_path), sr=None, mono=True)
    if y.size == 0:
        raise ValueError(f"empty audio at {audio_path}")

    mel = librosa.feature.melspectrogram(
        y=y, sr=sr, n_mels=_N_MELS, fmax=min(_FMAX_HZ, sr // 2)
    )
    mel_db = librosa.power_to_db(mel, ref=np.max)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 2), dpi=100)
    try:
        ax.imshow(mel_db, aspect="auto", origin="lower", cmap="magma")
        ax.set_axis_off()
        fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
        fig.savefig(out_path, format="png", facecolor="black")
    finally:
        plt.close(fig)

    logger.info(
        "spectrogram_generated",
        extra={"audio": str(audio_path), "png": str(out_path)},
    )
