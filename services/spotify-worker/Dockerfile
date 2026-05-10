FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY services/spotify-worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/api/db /app/db
COPY services/spotify-worker/app /app/app

# CLI entry. spotify-worker is REST-triggered; no daemon. Common invocations:
#   docker compose run --rm spotify-worker python -m app.cli auth-url
#   docker compose run --rm spotify-worker python -m app.cli import <playlist_id>
CMD ["python", "-m", "app.cli", "--help"]
