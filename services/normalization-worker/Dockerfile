FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY services/normalization-worker/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/api/db /app/db
COPY services/normalization-worker/app /app/app

# Long-running consumer-group reader. BaseWorker handles the gear-bracketed
# tick loop, retries, and DLQ; the entry point just wires it up.
CMD ["python", "-m", "app"]
