FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

# System deps:
#   libsndfile1 → soundfile FLAC/WAV read+write
#   ffmpeg      → fallback decoder for MP3/AAC + future BPM/key (Chain 9)
#   libchromaprint-tools → fpcalc binary for Chromaprint generation (Stage 2)
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libsndfile1 \
        libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/validation-worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/api/db /app/db
COPY services/validation-worker/app /app/app

# VALIDATION_STAGE selects which BaseWorker subclass the entry point boots.
# Default = 1 (hot lane); deploy a second instance with VALIDATION_STAGE=2
# for the cold-lane Stage 2 process. See docker-compose.yml for the wiring
# (deferred — see current-state.md).
ENV VALIDATION_STAGE=1

CMD ["python", "-m", "app"]
