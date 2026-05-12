FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

# System deps:
#   libchromaprint-tools → fpcalc binary + libchromaprint.so for the
#                          acoustid Python binding (similarity computation)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libchromaprint-tools \
        libchromaprint1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/fingerprint-worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/api/db /app/db
COPY services/fingerprint-worker/app /app/app

CMD ["python", "-m", "app"]
