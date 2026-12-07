# Stage 1: Build the React + Vite frontend bundle
FROM node:22-slim AS frontend-builder

WORKDIR /frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# Stage 2: Slim Python runtime serving FastAPI, ML artifacts, and built SPA
FROM python:3.11-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BATCH_BACKEND=local \
    ENABLE_EMBEDDED_WORKER=true

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system appuser \
    && useradd --system --gid appuser --no-create-home --shell /sbin/nologin appuser \
    && chown appuser:appuser /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --no-compile --upgrade pip "wheel>=0.46.2" "setuptools>=82.0.0" \
    && pip install --no-cache-dir --no-compile -r requirements.txt \
    && pip uninstall -y pandas pytest httpx pygments pluggy iniconfig httpcore tzdata \
    && find /usr/local/lib/python3.11/site-packages -type d \( -name '__pycache__' -o -name 'tests' -o -name 'test' \) -prune -exec rm -rf {} + \
    && rm -rf /root/.cache

COPY --chown=appuser:appuser backend/app ./app
COPY --chown=appuser:appuser backend/models ./models
COPY --from=frontend-builder --chown=appuser:appuser /frontend/dist ./frontend/dist

USER appuser

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
