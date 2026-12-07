# Standalone FastAPI inference & batch orchestration container
FROM python:3.11-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_DIR=/app/models \
    PYTHONPATH=/app \
    ENABLE_EMBEDDED_WORKER=false \
    PORT=8000

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system appuser \
    && useradd --system --gid appuser --no-create-home --shell /sbin/nologin appuser \
    && mkdir -p /data/batch \
    && chown -R appuser:appuser /app /data/batch

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --no-compile --upgrade pip "wheel>=0.46.2" "setuptools>=82.0.0" \
    && pip install --no-cache-dir --no-compile -r requirements.txt \
    && pip uninstall -y pandas pytest httpx pygments pluggy iniconfig httpcore \
    && find /usr/local/lib/python3.11/site-packages -type d \( -name '__pycache__' -o -name 'tests' -o -name 'test' \) -prune -exec rm -rf {} + \
    && rm -rf /root/.cache

COPY --chown=appuser:appuser backend/app ./app
COPY --chown=appuser:appuser backend/models ./models

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/api/health', timeout=3)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
