FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

# System deps:
#   libsndfile1 → soundfile FLAC/WAV read+write
#   ffmpeg      → librosa MP3/AAC decode via audioread
#   libchromaprint-tools → fpcalc (re-used by fingerprint-worker; harmless here)
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libsndfile1 \
        libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/metadata-worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/api/db /app/db
COPY services/metadata-worker/app /app/app

CMD ["python", "-m", "app"]
