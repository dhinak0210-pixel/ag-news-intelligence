# Standalone background batch prediction worker container
FROM python:3.11-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_DIR=/app/models \
    PYTHONPATH=/app \
    WORKER_HEARTBEAT_FILE=/tmp/worker.healthy

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system appuser \
    && useradd --system --gid appuser --no-create-home --shell /sbin/nologin appuser \
    && mkdir -p /data/batch \
    && chown -R appuser:appuser /app /data/batch

COPY worker/requirements.txt ./
RUN pip install --no-cache-dir --no-compile --upgrade pip "wheel>=0.46.2" "setuptools>=82.0.0" \
    && pip install --no-cache-dir --no-compile -r requirements.txt \
    && find /usr/local/lib/python3.11/site-packages -type d \( -name '__pycache__' -o -name 'tests' -o -name 'test' \) -prune -exec rm -rf {} + \
    && rm -rf /root/.cache

COPY --chown=appuser:appuser worker/app ./app
COPY --chown=appuser:appuser backend/models ./models

USER appuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, time; p = os.getenv('WORKER_HEARTBEAT_FILE', '/tmp/worker.healthy'); assert time.time() - os.path.getmtime(p) < 90"

CMD ["python", "-m", "app.main"]
